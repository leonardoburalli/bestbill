"""Gas and dual-fuel API: catalogue wiring, /api/compare/gas, /api/compare/dual."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bestbill.api.catalog_source import load_snapshot
from bestbill.api.main import create_app
from bestbill.api.settings import Settings

from .api_helpers import compare_body
from .conftest import GAS_FIXTURE_TODAY
from .test_api import make_client

GAS_UNAVAILABLE = "offerte gas non disponibili nel catalogo"


@pytest.fixture()
def gas_client(gas_catalog_dir, monkeypatch):
    monkeypatch.setattr("bestbill.clock.today", lambda: GAS_FIXTURE_TODAY)
    with make_client(gas_catalog_dir) as c:
        yield c


@pytest.fixture()
def elec_client(catalog_dir):
    """Electricity-only catalogue (no gas)."""
    with make_client(catalog_dir) as c:
        yield c


def gas_months() -> list[dict[str, Any]]:
    smc = [20, 50, 130, 220, 260, 230, 170, 90, 45, 25, 20, 40]
    months = [f"2024-{m:02d}" for m in range(9, 13)] + [
        f"2025-{m:02d}" for m in range(1, 9)
    ]
    return [{"month": m, "smc": float(v)} for m, v in zip(months, smc, strict=True)]


def gas_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"consumption": gas_months()}
    body.update(overrides)
    return body


def dual_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "electricity": {"consumption": compare_body()["consumption"]},
        "gas": {"consumption": gas_months()},
    }
    body.update(overrides)
    return body


# -- snapshot / health / meta ----------------------------------------------
def test_snapshot_loads_gas(gas_catalog_dir):
    snap = load_snapshot(gas_catalog_dir / "catalog.sqlite")
    assert snap.gas_loaded and snap.gas_offers
    assert set(snap.gas_indices) == {"psv", "psbil"}
    assert snap.gas_params.ccr_eur_smc is not None
    assert snap.gas_manual and snap.gas_manual["as_of"]
    assert snap.dual_pairs == 3


def test_snapshot_without_gas(catalog_dir):
    snap = load_snapshot(catalog_dir / "catalog.sqlite")
    assert not snap.gas_loaded and snap.dual_pairs == 0 and snap.gas_manual is None


def test_health_gas_loaded(gas_client, elec_client, empty_client):
    assert gas_client.get("/api/health").json()["gas_loaded"] is True
    assert elec_client.get("/api/health").json()["gas_loaded"] is False


@pytest.fixture()
def empty_client(tmp_path):
    from bestbill.api.catalog_source import CatalogSettings

    settings = Settings(
        catalog=CatalogSettings(catalog_path=tmp_path / "missing.sqlite")
    )
    with TestClient(create_app(settings)) as c:
        yield c


def test_meta_counts_by_commodity(gas_client):
    meta = gas_client.get("/api/catalog/meta").json()
    by = meta["counts_by_commodity"]
    assert by["electricity"] == meta["counts"]
    assert by["gas"]["included"] > 0 and by["gas"]["excluded_by_reason"]
    assert sum(by["gas"]["included_by_source"].values()) == by["gas"]["included"]
    assert meta["dual_pairs"] == 3
    manual = meta["gas_manual_parameters"]
    assert manual["ccr_eur_smc"] > 0 and manual["as_of"] == "2026-12-12"
    assert manual["stale"] is False


def test_meta_manual_parameters_go_stale(gas_catalog_dir, monkeypatch):
    from datetime import date

    with make_client(gas_catalog_dir) as c:
        monkeypatch.setattr("bestbill.clock.today", lambda: date(2027, 6, 1))
        assert c.get("/api/catalog/meta").json()["gas_manual_parameters"]["stale"]


def test_meta_without_gas(elec_client):
    meta = elec_client.get("/api/catalog/meta").json()
    assert meta["counts_by_commodity"]["gas"]["included"] == 0
    assert meta["counts_by_commodity"]["electricity"] == meta["counts"]
    assert meta["dual_pairs"] == 0 and meta["gas_manual_parameters"] is None


# -- offers / sample ---------------------------------------------------------
def test_offers_commodity_filter(gas_client):
    gas = gas_client.get(
        "/api/offers", params={"commodity": "gas", "limit": 200}
    ).json()
    assert gas["total"] > 0
    assert all(i["commodity"] == "gas" for i in gas["items"])
    assert {"single_fuel", "dual_partner_ids"} <= set(gas["items"][0])
    assert any(not i["single_fuel"] and i["dual_partner_ids"] for i in gas["items"])
    elec = gas_client.get(
        "/api/offers", params={"commodity": "electricity", "limit": 200}
    ).json()
    assert all(i["commodity"] == "electricity" for i in elec["items"])
    ids = {i["id"] for i in gas["items"]}
    assert not ids & {i["id"] for i in elec["items"]}
    # Without the parameter: the pre-gas shape, electricity only.
    plain = gas_client.get("/api/offers", params={"limit": 200}).json()
    assert "commodity" not in plain["items"][0]
    assert plain["total"] == elec["total"]


def test_offers_gas_unavailable(elec_client):
    r = elec_client.get("/api/offers", params={"commodity": "gas"})
    assert r.status_code == 503 and GAS_UNAVAILABLE in r.json()["detail"].lower()
    assert elec_client.get("/api/offers", params={"commodity": "x"}).status_code == 422


def test_sample_gas_shape(elec_client):
    gas = elec_client.get("/api/sample", params={"commodity": "gas"}).json()
    elec = elec_client.get("/api/sample").json()
    assert all(set(m) == {"month", "smc"} for m in gas["months"])
    assert [m["month"] for m in gas["months"]] == [m["month"] for m in elec["months"]]
    assert 1200 <= sum(m["smc"] for m in gas["months"]) <= 1400
    winter = gas["months"][4]["smc"]
    assert winter > 8 * min(m["smc"] for m in gas["months"])
    assert all("kwh" in m for m in elec["months"])


def test_sample_gas_round_trips_into_compare(gas_client):
    months = gas_client.get("/api/sample", params={"commodity": "gas"}).json()["months"]
    r = gas_client.post("/api/compare/gas", json={"consumption": months, "top_n": 3})
    assert r.status_code == 200 and r.json()["results"]


# -- compare/gas -------------------------------------------------------------
def test_compare_gas_happy_path(gas_client):
    r = gas_client.post("/api/compare/gas", json=gas_body())
    assert r.status_code == 200, r.text
    data = r.json()
    results = data["results"]
    assert results and data["total_eligible"] >= len(results)
    assert [x["rank"] for x in results] == list(range(1, len(results) + 1))
    costs = [x["cost_eur"] for x in results]
    assert costs == sorted(costs) and results[0]["delta_vs_best_eur"] == 0
    first = results[0]
    assert first["commodity"] == "gas"
    for key in (
        "energy_price_eur_smc",
        "energy_price_after_discounts_eur_smc",
        "eur_per_smc_effective",
        "energy_price_kind",
        "regulated_components_eur",
        "estimated_components",
        "applied_discounts",
        "breakdown",
        "duration_open_ended",
        "supplier_vat",
        "url",
        "source",
        "valid_from",
        "valid_to",
    ):
        assert key in first
    assert data["assumptions"]["cost_label"] == "costo vendita gas (IVA esclusa)"
    assert data["assumptions"]["statement"]
    assert data["assumptions"]["estimated_components"] == ["ccr"]
    assert set(data["assumptions"]["index_months_used"]) == {"psv", "psbil"}
    variable = [x for x in results if x["price_type"] == "variable"]
    assert variable and all(x["index"] in {"psv", "psbil"} for x in variable)
    assert all(x["energy_price_kind"] == "index_spread" for x in variable)


def test_compare_gas_scenario_changes_variable_offers(gas_client):
    base = gas_client.post("/api/compare/gas", json=gas_body()).json()
    flat = gas_client.post(
        "/api/compare/gas",
        json=gas_body(scenario={"kind": "flat", "value": 1.0}),
    ).json()
    cost = {x["offer_id"]: x["cost_eur"] for x in base["results"]}
    for x in flat["results"]:
        if x["price_type"] == "fixed":
            assert x["cost_eur"] == pytest.approx(cost[x["offer_id"]])
        elif x["offer_id"] in cost:
            assert x["cost_eur"] > cost[x["offer_id"]]


def test_compare_gas_filters_rerank(gas_client):
    r = gas_client.post(
        "/api/compare/gas", json=gas_body(filters={"price_type": "fixed"})
    ).json()
    assert r["results"] and all(x["price_type"] == "fixed" for x in r["results"])
    assert [x["rank"] for x in r["results"]] == list(range(1, len(r["results"]) + 1))
    assert r["results"][0]["delta_vs_best_eur"] == 0
    assert r["total_matching"] < r["total_eligible"]
    ml = gas_client.post(
        "/api/compare/gas", json=gas_body(filters={"source": "placet"})
    ).json()
    assert all(x["source"] == "placet" for x in ml["results"])
    bad = gas_client.post(
        "/api/compare/gas",
        json=gas_body(filters={"min_duration_months": 24, "max_duration_months": 12}),
    )
    assert bad.status_code == 422


def test_compare_gas_search_keeps_ranks_and_pagination(gas_client):
    full = gas_client.post("/api/compare/gas", json=gas_body(top_n=200)).json()
    target = full["results"][5]
    needle = target["supplier"].upper()[:5]
    found = gas_client.post(
        "/api/compare/gas", json=gas_body(top_n=200, search=needle)
    ).json()
    assert found["search_matching"] == len(found["results"]) > 0
    assert found["total_matching"] == full["total_matching"]
    ranks = {x["offer_id"]: x["rank"] for x in full["results"]}
    assert all(ranks[x["offer_id"]] == x["rank"] for x in found["results"])
    p1 = gas_client.post("/api/compare/gas", json=gas_body(top_n=4)).json()
    p2 = gas_client.post("/api/compare/gas", json=gas_body(top_n=4, offset=4)).json()
    assert [x["rank"] for x in p1["results"]] == [1, 2, 3, 4]
    assert [x["rank"] for x in p2["results"]] == [5, 6, 7, 8] and p2["offset"] == 4
    nothing = gas_client.post("/api/compare/gas", json=gas_body(search="zzzzqq")).json()
    assert nothing["results"] == [] and nothing["search_matching"] == 0


def test_compare_gas_unknown_comune(gas_client):
    r = gas_client.post("/api/compare/gas", json=gas_body(istat_comune="999999"))
    assert r.status_code == 422 and r.json()["detail"][0]["field"] == "istat_comune"


@pytest.mark.parametrize(
    ("consumption", "field", "text"),
    [
        (gas_months()[:11], "consumption", "12 mesi"),
        (
            gas_months()[:11] + [gas_months()[0]],
            "consumption",
            "diversi",
        ),
        (
            gas_months()[:6] + gas_months()[7:] + [{"month": "2026-01", "smc": 1}],
            "consumption",
            "consecutivi",
        ),
        (
            [{"month": "2024-09", "smc": -1}] + gas_months()[1:],
            "consumption[0].smc",
            "maggiore o uguale a 0",
        ),
        (
            [{"month": "2024-09", "smc": 100_001}] + gas_months()[1:],
            "consumption[0].smc",
            "minore o uguale a 100000",
        ),
        (
            [{"month": "2024-09", "smc": "x"}] + gas_months()[1:],
            "consumption[0].smc",
            "numero",
        ),
        (
            [{"month": "2024-9", "smc": 1}] + gas_months()[1:],
            "consumption[0].month",
            "AAAA-MM",
        ),
    ],
)
def test_compare_gas_validation_errors(gas_client, consumption, field, text):
    r = gas_client.post("/api/compare/gas", json={"consumption": consumption})
    assert r.status_code == 422
    errors = r.json()["detail"]
    assert any(e["field"] == field and text in e["message"] for e in errors), errors


def test_compare_gas_rejects_kwh_field(gas_client):
    months = [{"month": m["month"], "kwh": m["smc"]} for m in gas_months()]
    assert (
        gas_client.post("/api/compare/gas", json={"consumption": months}).status_code
        == 422
    )


def test_compare_gas_503_without_gas(elec_client):
    r = elec_client.post("/api/compare/gas", json=gas_body())
    assert r.status_code == 503 and GAS_UNAVAILABLE in r.json()["detail"].lower()
    r = elec_client.post("/api/compare/dual", json=dual_body())
    assert r.status_code == 503 and GAS_UNAVAILABLE in r.json()["detail"].lower()


def test_compare_gas_503_without_catalog(empty_client):
    assert empty_client.post("/api/compare/gas", json=gas_body()).status_code == 503


# -- compare/dual ------------------------------------------------------------
def test_compare_dual_happy_path(gas_client):
    r = gas_client.post("/api/compare/dual", json=dual_body())
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["assumptions_electricity"]["cost_label"].startswith("costo materia")
    assert data["assumptions_gas"]["cost_label"].startswith("costo vendita gas")
    best = data["best_combination"]
    assert best["total_eur"] == pytest.approx(
        best["electricity"]["cost_eur"] + best["gas"]["cost_eur"]
    )
    assert best["gas"]["commodity"] == "gas" and "offer_id" in best["electricity"]
    single = data["single_supplier"]
    assert single["total"] >= len(single["results"]) > 0
    totals = [x["total_eur"] for x in single["results"]]
    assert totals == sorted(totals)
    assert [x["rank"] for x in single["results"]] == list(range(1, len(totals) + 1))
    for x in single["results"]:
        assert x["total_eur"] == pytest.approx(
            x["electricity"]["cost_eur"] + x["gas"]["cost_eur"]
        )
        assert x["delta_vs_best_combination_eur"] == pytest.approx(
            x["total_eur"] - best["total_eur"]
        )
        assert x["supplier"] and "supplier_vat" in x
    # best combination (any suppliers) can't be dearer than any one supplier.
    assert best["total_eur"] <= totals[0] + 1e-9
    linked = data["linked_dual"]
    assert linked, "the dual fixtures define linked pairs"
    for x in linked:
        assert x["total_eur"] == pytest.approx(
            x["electricity"]["cost_eur"] + x["gas"]["cost_eur"]
        )
        assert set(x) == {
            "rank",
            "electricity",
            "gas",
            "total_eur",
            "delta_vs_best_combination_eur",
        }
    assert [x["rank"] for x in linked] == list(range(1, len(linked) + 1))


def test_compare_dual_pagination_and_search(gas_client):
    full = gas_client.post("/api/compare/dual", json=dual_body(top_n=200)).json()
    rows = full["single_supplier"]["results"]
    assert len(rows) >= 2
    p2 = gas_client.post("/api/compare/dual", json=dual_body(top_n=1, offset=1)).json()[
        "single_supplier"
    ]
    assert p2["offset"] == 1 and p2["results"][0]["rank"] == 2
    assert p2["total"] == full["single_supplier"]["total"]
    hit = gas_client.post(
        "/api/compare/dual", json=dual_body(top_n=200, search=rows[-1]["supplier"])
    ).json()["single_supplier"]
    assert hit["search_matching"] >= 1
    assert rows[-1]["rank"] in [x["rank"] for x in hit["results"]]
    miss = gas_client.post("/api/compare/dual", json=dual_body(search="zzzzqq")).json()[
        "single_supplier"
    ]
    assert miss["results"] == [] and miss["search_matching"] == 0


def test_compare_dual_shared_comune_and_scenarios(gas_client):
    r = gas_client.post(
        "/api/compare/dual",
        json=dual_body(
            istat_comune="015146",
            residency="non_resident",
            scenario_gas={"kind": "scaled", "factor": 1.2},
            scenario_electricity={"kind": "flat", "value": 0.12},
        ),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["assumptions_gas"]["istat_comune"] == "015146"
    assert data["assumptions_electricity"]["istat_comune"] == "015146"
    assert data["assumptions_gas"]["scenario"]["kind"] == "scaled"
    assert data["assumptions_electricity"]["scenario"]["kind"] == "flat"


def test_compare_dual_unknown_comune(gas_client):
    r = gas_client.post("/api/compare/dual", json=dual_body(istat_comune="999999"))
    assert r.status_code == 422 and r.json()["detail"][0]["field"] == "istat_comune"


@pytest.mark.parametrize(
    ("body", "field", "text"),
    [
        (
            dual_body(gas={"consumption": gas_months()[:11]}),
            "gas.consumption",
            "12 mesi",
        ),
        (
            dual_body(
                gas={
                    "consumption": [{"month": "2024-09", "smc": -1}] + gas_months()[1:]
                }
            ),
            "gas.consumption[0].smc",
            "maggiore o uguale a 0",
        ),
        (
            dual_body(
                gas={
                    "consumption": gas_months()[:6]
                    + gas_months()[7:]
                    + [{"month": "2026-01", "smc": 1}]
                }
            ),
            "gas.consumption",
            "consecutivi",
        ),
        (
            dual_body(
                electricity={"consumption": [{"month": "2025-01", "kwh": -1}] * 12}
            ),
            "electricity.consumption[0].kwh",
            "maggiore o uguale a 0",
        ),
        (
            dual_body(electricity={"consumption": compare_body()["consumption"][:11]}),
            "electricity.consumption",
            "12 mesi",
        ),
        ({"gas": {"consumption": gas_months()}}, "electricity", "obbligatorio"),
        (dual_body(istat_comune="12"), "istat_comune", "6 cifre"),
        (dual_body(top_n=0), "top_n", "maggiore o uguale a 1"),
    ],
)
def test_compare_dual_validation_errors(gas_client, body, field, text):
    r = gas_client.post("/api/compare/dual", json=body)
    assert r.status_code == 422
    errors = r.json()["detail"]
    assert any(e["field"] == field and text in e["message"] for e in errors), errors


# -- hardening ---------------------------------------------------------------
@pytest.mark.parametrize("path", ["/api/compare/gas", "/api/compare/dual"])
def test_new_compare_paths_body_limit(gas_client, path):
    r = gas_client.post(
        path,
        content=b"x" * (64 * 1024 + 1),
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 413


def test_compare_endpoints_share_one_rate_limit(gas_catalog_dir):
    with make_client(gas_catalog_dir, compare_rate_limit_per_minute=3) as c:
        codes = [
            c.post("/api/compare", json=compare_body()).status_code,
            c.post("/api/compare/gas", json=gas_body()).status_code,
            c.post("/api/compare/dual", json=dual_body()).status_code,
            c.post("/api/compare/gas", json=gas_body()).status_code,
        ]
        assert codes[:3] == [200, 200, 200] and codes[3] == 429
        assert c.get("/api/sample").status_code == 200


def test_gas_and_dual_do_not_log_consumption(gas_client, caplog, capsys):
    gas = [
        {"month": m["month"], "smc": 7777.31 + i * 0.137}
        for i, m in enumerate(gas_months())
    ]
    elec = [
        {"month": f"2025-{m:02d}", "kwh": 4242.31 + m * 0.137} for m in range(1, 13)
    ]
    with caplog.at_level(logging.DEBUG):
        assert (
            gas_client.post("/api/compare/gas", json={"consumption": gas}).status_code
            == 200
        )
        assert (
            gas_client.post(
                "/api/compare/dual",
                json={
                    "electricity": {"consumption": elec},
                    "gas": {"consumption": gas},
                },
            ).status_code
            == 200
        )
        gas_client.post("/api/compare/gas", json={"consumption": gas, "top_n": 0})
        gas_client.post(
            "/api/compare/dual",
            json={
                "electricity": {"consumption": elec},
                "gas": {"consumption": gas},
                "top_n": 0,
            },
        )
    out = capsys.readouterr()
    text = caplog.text + out.out + out.err
    assert "7777" not in text and "4242" not in text
    for item in gas:
        assert str(item["smc"]) not in text
