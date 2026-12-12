#!/usr/bin/env bash
# End-to-end smoke test: build a small catalogue from the trimmed ARERA
# fixtures, boot the API on it and rank real offers for the sample household.
# shellcheck source-path=SCRIPTDIR
source "$(dirname "$0")/lib.sh"

OUT_DIR="${1:-build/smoke}"

# Fixtures are dated snapshots: pin "today" so offer validity is stable. The
# electricity fixtures were captured on 2026-09-28 and the gas ones on
# 2026-12-12 (gas offers are not all valid on the earlier date), so the
# electricity checks run on the first date and the gas/dual ones on the second
# (the API is restarted with the second date). Override with BESTBILL_TODAY /
# BESTBILL_GAS_TODAY.
ELECTRICITY_TODAY="${BESTBILL_TODAY:-2026-09-28}"
GAS_TODAY="${BESTBILL_GAS_TODAY:-2026-12-12}"
export BESTBILL_TODAY="${ELECTRICITY_TODAY}"

step "Smoke: build a catalogue from the ARERA fixtures" \
  uv run bestbill catalog build \
    --placet tests/fixtures/arera/placet.csv \
    --mlibero tests/fixtures/arera/mlibero.xml \
    --indices tests/fixtures/arera/indices.csv \
    --params-ml tests/fixtures/arera/params_ml.csv \
    --params-e tests/fixtures/arera/params_e.csv \
    --operators tests/fixtures/arera/operators.xlsx \
    --placet-gas tests/fixtures/arera/gas_placet.csv \
    --mlibero-gas tests/fixtures/arera/gas_mlibero.xml \
    --params-gas tests/fixtures/arera/gas_params.csv \
    --extra-mlibero tests/fixtures/arera/dual_e_mlibero.xml \
    --out "${OUT_DIR}/catalog"

# --- API: boot uvicorn on the fixture catalogue ---------
API_PORT="${SMOKE_API_PORT:-8765}"
API_LOG="${OUT_DIR}/uvicorn.log"
API_PID=""
stop_api() {
  if [[ -n "${API_PID}" ]]; then
    kill "${API_PID}" 2>/dev/null || true
    wait "${API_PID}" 2>/dev/null || true
  fi
}
trap stop_api EXIT

start_api() {
  BESTBILL_TODAY="${1:-${ELECTRICITY_TODAY}}" BESTBILL_CATALOG_PATH="${OUT_DIR}/catalog/catalog.sqlite" \
    uv run uvicorn bestbill.api.main:app --host 127.0.0.1 --port "${API_PORT}" \
    >"${API_LOG}" 2>&1 &
  API_PID=$!

  for _ in $(seq 1 60); do
    if curl -fsS "http://127.0.0.1:${API_PORT}/api/health" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.5
  done
  echo "API did not become healthy; log:" >&2
  cat "${API_LOG}" >&2
  return 1
}

api_basic() {
  local base="http://127.0.0.1:${API_PORT}/api"
  curl -fsS "${base}/health" -o "${OUT_DIR}/api_health.json" -w 'health HTTP %{http_code}\n'
  curl -fsS "${base}/sample" -o "${OUT_DIR}/api_sample.json" -w 'sample HTTP %{http_code}\n'
  python3 - "${OUT_DIR}/api_sample.json" <<'PY'
import json, sys
sample = json.load(open(sys.argv[1]))
assert len(sample["months"]) == 12, "sample must have 12 months"
assert all(m["kwh"] > 0 for m in sample["months"])
print("API sample ok")
PY
}

api_compare() {
  local base="http://127.0.0.1:${API_PORT}/api" sample body
  sample=$(curl -fsS "${base}/sample")
  body=$(python3 - "${sample}" <<'PY'
import json, sys
months = json.loads(sys.argv[1])["months"]
print(json.dumps({"consumption": [{"month": m["month"], "kwh": m["kwh"]} for m in months]}))
PY
  )
  curl -fsS -X POST "${base}/compare" -H 'content-type: application/json' \
    -d "${body}" -o "${OUT_DIR}/api_compare.json" -w 'HTTP %{http_code}\n'
  python3 - "${OUT_DIR}/api_compare.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
assert data["results"], "empty ranking"
assert data["results"][0]["rank"] == 1
assert data["assumptions"]["cost_label"].startswith("costo materia energia")
print(f"API smoke ok: {len(data['results'])} ranked offers, "
      f"best {data['results'][0]['supplier']} {data['results'][0]['cost_eur']:.2f} EUR")
PY
}

step "Smoke: start the API on the fixture catalogue" start_api
step "Smoke: GET /api/health and /api/sample" api_basic
step "Smoke: POST /api/compare with the sample household" api_compare

api_gas() {
  local base="http://127.0.0.1:${API_PORT}/api" gas elec body
  gas=$(curl -fsS "${base}/sample?commodity=gas")
  elec=$(curl -fsS "${base}/sample")
  body=$(python3 - "${gas}" <<'PY'
import json, sys
months = json.loads(sys.argv[1])["months"]
print(json.dumps({"consumption": [{"month": m["month"], "smc": m["smc"]} for m in months]}))
PY
  )
  curl -fsS -X POST "${base}/compare/gas" -H 'content-type: application/json' \
    -d "${body}" -o "${OUT_DIR}/api_compare_gas.json" -w 'gas HTTP %{http_code}\n'
  python3 - "${OUT_DIR}/api_compare_gas.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
assert data["results"], "empty gas ranking"
assert data["results"][0]["rank"] == 1 and data["results"][0]["commodity"] == "gas"
assert data["assumptions"]["cost_label"].startswith("costo vendita gas")
print(f"API gas smoke ok: {len(data['results'])} ranked offers, "
      f"best {data['results'][0]['supplier']} {data['results'][0]['cost_eur']:.2f} EUR")
PY
  body=$(python3 - "${elec}" "${gas}" <<'PY'
import json, sys
e = json.loads(sys.argv[1])["months"]
g = json.loads(sys.argv[2])["months"]
print(json.dumps({
    "electricity": {"consumption": [{"month": m["month"], "kwh": m["kwh"]} for m in e]},
    "gas": {"consumption": [{"month": m["month"], "smc": m["smc"]} for m in g]},
}))
PY
  )
  curl -fsS -X POST "${base}/compare/dual" -H 'content-type: application/json' \
    -d "${body}" -o "${OUT_DIR}/api_compare_dual.json" -w 'dual HTTP %{http_code}\n'
  python3 - "${OUT_DIR}/api_compare_dual.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
best = data["best_combination"]
assert best, "no best combination"
assert abs(best["total_eur"] - best["electricity"]["cost_eur"] - best["gas"]["cost_eur"]) < 0.01
assert data["single_supplier"]["results"], "no single-supplier pairs"
assert data["linked_dual"], "no linked dual pairs"
print(f"API dual smoke ok: best combination {best['total_eur']:.2f} EUR, "
      f"{data['single_supplier']['total']} suppliers with both, "
      f"{len(data['linked_dual'])} linked pairs")
PY
}

restart_api_for_gas() {
  stop_api
  API_PID=""
  start_api "${GAS_TODAY}"
}

step "Smoke: restart the API pinned to the gas fixtures date (${GAS_TODAY})" restart_api_for_gas
step "Smoke: POST /api/compare/gas and /api/compare/dual with the sample households" api_gas
