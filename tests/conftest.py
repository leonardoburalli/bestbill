import pathlib
import sys
from datetime import date

PROJECT_ROOT = pathlib.Path(__file__).parent
sys.path.insert(0, str(PROJECT_ROOT))


import pytest  # noqa: E402

# Date the ARERA fixtures were captured; all fixture offers are valid on it.
FIXTURE_TODAY = date(2026, 9, 28)

FIXTURES_ARERA = PROJECT_ROOT / "fixtures" / "arera"


@pytest.fixture(scope="session")
def catalog_dir(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    """A real catalogue built once from the trimmed ARERA fixtures."""
    from bestbill.catalog.build import build_catalog

    out = tmp_path_factory.mktemp("catalog")
    build_catalog(
        placet_path=FIXTURES_ARERA / "placet.csv",
        mlibero_path=FIXTURES_ARERA / "mlibero.xml",
        indices_path=FIXTURES_ARERA / "indices.csv",
        params_ml_path=FIXTURES_ARERA / "params_ml.csv",
        params_e_path=FIXTURES_ARERA / "params_e.csv",
        operators_path=FIXTURES_ARERA / "operators.xlsx",
        out_dir=out,
        snapshot_date=FIXTURE_TODAY,
    )
    return out


@pytest.fixture(autouse=True)
def _frozen_today(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin bestbill.clock.today so tests never depend on the wall clock."""
    monkeypatch.setattr("bestbill.clock.today", lambda: FIXTURE_TODAY)
