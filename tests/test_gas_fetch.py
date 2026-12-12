from datetime import date

from bestbill.arera.fetch import (
    mlibero_gas_url,
    parametri_g_url,
    parametri_ml_g_url,
    placet_gas_url,
)

BASE = "https://www.ilportaleofferte.it/portaleOfferte/resources/opendata/csv"


def test_gas_url_builders():
    d = date(2026, 12, 11)
    assert (
        placet_gas_url(d) == f"{BASE}/offerte/2026_12/PO_Offerte_G_PLACET_20261211.csv"
    )
    assert (
        mlibero_gas_url(d)
        == f"{BASE}/offerteML/2026_12/PO_Offerte_G_MLIBERO_20261211.xml"
    )
    assert parametri_g_url(d) == f"{BASE}/parametri/2026_12/PO_Parametri_G_20261211.csv"
    assert (
        parametri_ml_g_url(d)
        == f"{BASE}/parametriML/2026_12/PO_Parametri_Mercato_Libero_G_20261211.csv"
    )


def test_gas_url_month_folder_has_no_leading_zero():
    assert "/2026_3/" in placet_gas_url(date(2026, 3, 5))
    assert placet_gas_url(date(2026, 3, 5)).endswith("PO_Offerte_G_PLACET_20260305.csv")
