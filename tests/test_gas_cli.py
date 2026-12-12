import json
import pathlib

from bestbill import cli
from bestbill.arera.fetch import FetchResult

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "arera"

_BASE_ARGS = [
    "catalog",
    "build",
    "--placet",
    str(FIXTURES / "placet.csv"),
    "--mlibero",
    str(FIXTURES / "mlibero.xml"),
    "--indices",
    str(FIXTURES / "indices.csv"),
    "--params-ml",
    str(FIXTURES / "params_ml.csv"),
    "--params-e",
    str(FIXTURES / "params_e.csv"),
    "--snapshot-date",
    "2026-12-12",
]
_GAS_ARGS = [
    "--placet-gas",
    str(FIXTURES / "gas_placet.csv"),
    "--mlibero-gas",
    str(FIXTURES / "gas_mlibero.xml"),
    "--params-gas",
    str(FIXTURES / "gas_params.csv"),
]


def test_build_with_gas_args(tmp_path):
    out = tmp_path / "c"
    assert cli.main([*_BASE_ARGS, *_GAS_ARGS, "--out", str(out)]) == 0
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["counts"]["by_commodity"]["gas"]["included"] > 0
    assert manifest["gas_manual_parameters"]["ccr_eur_smc"] == 0.025157


def test_build_without_gas_args_is_electricity_only(tmp_path):
    out = tmp_path / "c"
    assert cli.main([*_BASE_ARGS, "--out", str(out)]) == 0
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["counts"]["by_commodity"]) == {"electricity"}


def test_build_with_partial_gas_args_fails(tmp_path):
    out = tmp_path / "c"
    assert cli.main([*_BASE_ARGS, "--placet-gas", _GAS_ARGS[1], "--out", str(out)]) == 2


def test_fetch_downloads_gas_files(tmp_path, monkeypatch):
    fetched: list[str] = []

    def fake(name):
        def _fetch(target, dest, **_kwargs):
            fetched.append(dest.name)
            return FetchResult(path=dest, effective_date=target)

        return _fetch

    for name in (
        "fetch_placet",
        "fetch_mlibero",
        "fetch_parametri_ml",
        "fetch_parametri_e",
        "fetch_placet_gas",
        "fetch_mlibero_gas",
        "fetch_parametri_g",
        "fetch_parametri_ml_g",
    ):
        monkeypatch.setattr(cli, name, fake(name))
    monkeypatch.setattr(cli, "fetch_indices", lambda dest: fetched.append(dest.name))
    monkeypatch.setattr(cli, "fetch_operators", lambda dest: fetched.append(dest.name))
    args = cli.parse_args(
        ["catalog", "fetch", "--date", "2026-12-11", "--out", str(tmp_path)]
    )
    assert cli._run_catalog_fetch(args) == 0  # noqa: SLF001
    assert {
        "PO_Offerte_G_PLACET.csv",
        "PO_Offerte_G_MLIBERO.xml",
        "PO_Parametri_G.csv",
        "PO_Parametri_Mercato_Libero_G.csv",
    } <= set(fetched)
