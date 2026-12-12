"""Gas importer: mercato libero XML, PLACET CSV, parameters, indices."""

from __future__ import annotations

import pathlib

import pytest

from bestbill.arera import policy
from bestbill.arera.indices import parse_gas_indices_file
from bestbill.arera.mlibero import Excluded, parse_mlibero_file
from bestbill.arera.parameters import (
    Parameters,
    gas_regulated_parameters,
    parse_parameters_file,
)
from bestbill.arera.placet import Excluded as PlacetExcluded
from bestbill.arera.placet import parse_placet_gas_file
from bestbill.core.models import (
    BandStructure,
    Commodity,
    DiscountUnit,
    LossesMode,
    Offer,
    OfferSource,
    PriceType,
)

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "arera"

# Portale Offerte reference values, tests/fixtures/golden/gas_portale.yaml
# (Milano, 1,400 Smc): "vendita gas naturale", before VAT.
PSV_PART_EUR = 1237.76
CCR_EUR_SMC = 0.025157
GOLDEN = {
    "023827GSFML01XX2611W4GDD24831200": (1313.00, 0.01),
    "000294GSVML01XXA2AEasyG261134705": (1387.76, 0.01),
    "000190GSVML13XXLGSPGX001X14XXXX5": (1449.18, 3.50),
    "044848GSVML02XX0000ONLINEPLUSGAS": (1528.98, 0.01),
    "014629GSVML01XXGNSPUDVAR2610SAGN": (1500.98, 0.01),
    "000328GSVML01XX00000000000OP2030": (1506.36, 0.01),
}


@pytest.fixture(scope="module")
def parsed() -> dict[str, Offer | Excluded]:
    rows = parse_mlibero_file(
        str(FIXTURES / "gas_mlibero.xml"),
        Parameters(),
        commodity=Commodity.GAS,
        accept_dual=True,
    )
    return {(r.row_id if isinstance(r, Excluded) else r.id): r for r in rows}


def _offer(parsed: dict[str, Offer | Excluded], code: str) -> Offer:
    row = parsed[code]
    assert isinstance(row, Offer), row
    return row


def _excluded_reason(parsed: dict[str, Offer | Excluded], code: str) -> str:
    row = parsed[code]
    assert isinstance(row, Excluded), row
    return row.reason


def _vendita(offer: Offer, smc: float = 1400.0) -> float:
    """Annual vendita estimate for the golden check: same formula as
    docs/pricing-policy.md ("Gas"), CCR from the manual parameter, QT adds
    nothing."""
    index = PSV_PART_EUR / smc if offer.price_type is PriceType.VARIABLE else 0.0
    cost = policy.gas_estimated_cost_eur(
        price_type=offer.price_type,
        energy_price=offer.energy_price_eur_kwh.get("mono", 0.0),
        spread=offer.spread_eur_kwh["mono"],
        energy_tiers=offer.energy_price_tiers_eur_kwh.get("mono", []),
        spread_tiers=offer.spread_tiers_eur_kwh.get("mono", []),
        extras_eur_smc=offer.per_kwh_extras_eur,
        fixed_fee_eur_year=offer.fixed_fee_eur_year,
        one_off_eur=offer.one_off_fee_eur,
        index_eur_smc=index,
        smc=smc,
    )
    if "03" in offer.regulated_components:
        cost += CCR_EUR_SMC * smc
    return cost


@pytest.mark.parametrize("code", sorted(GOLDEN))
def test_golden_portale_offers_parse_and_price(parsed, code):
    offer = _offer(parsed, code)
    expected, tolerance = GOLDEN[code]
    assert offer.commodity is Commodity.GAS
    assert offer.source is OfferSource.MLIBERO
    assert offer.band_structure is BandStructure.MONO
    assert offer.losses_mode is LossesMode.NONE
    assert _vendita(offer) == pytest.approx(expected, abs=tolerance)


def test_fixed_offer_fields(parsed):
    offer = _offer(parsed, "023827GSFML01XX2611W4GDD24831200")
    assert offer.price_type is PriceType.FIXED
    assert offer.energy_price_eur_kwh == {"mono": pytest.approx(0.835)}
    assert offer.fixed_fee_eur_year == pytest.approx(144.0)
    assert offer.regulated_components == []


def test_variable_offer_index_and_regulated_components(parsed):
    offer = _offer(parsed, "044848GSVML02XX0000ONLINEPLUSGAS")
    assert offer.price_type is PriceType.VARIABLE
    assert offer.index == "psv"
    assert offer.spread_eur_kwh == {"mono": pytest.approx(0.11)}
    assert offer.energy_price_eur_kwh == {}
    assert offer.fixed_fee_eur_year == pytest.approx(102.0)
    assert offer.regulated_components == ["03", "06", "07"]


def test_tiered_marginal_spread(parsed):
    offer = _offer(parsed, "000190GSVML13XXLGSPGX001X14XXXX5")
    tiers = offer.spread_tiers_eur_kwh["mono"]
    assert [(t.from_kwh, t.to_kwh, t.price_eur_kwh) for t in tiers] == [
        (0.0, 700.0, pytest.approx(0.055)),
        (700.0, None, pytest.approx(0.11)),
    ]


def test_tiered_fixed_energy_price(parsed):
    offer = _offer(parsed, "000208GSFML05XX000IGDOSTSN261221")
    assert offer.price_type is PriceType.FIXED
    assert offer.energy_price_tiers_eur_kwh["mono"]


def test_unsupported_tiered_commercial_quota_excluded(parsed):
    assert (
        _excluded_reason(parsed, "000670GSVML57XXGASPREZZONETTOAMI")
        == policy.UNSUPPORTED_TIERED_PRICE_REASON
    )


@pytest.mark.parametrize(
    ("code", "components"),
    [
        ("030231GSVML01XX145GINDFSTDSMALL2", []),
        ("036052GSVML01XXGAS202604CAFF0003", ["03"]),
        ("035715GSVML01XXNESWGCBP052025V06", ["03", "06", "07"]),
        ("038170GSVML03XXSUPEDGASCAS012026", ["04", "05"]),
        ("034958GSVML01XXMYHOMEFLEXCOGASDI", ["03", "04", "05"]),
        ("001010GSVML01XXLWGASLOWPRICEDOME", ["06", "07"]),
        ("013783GSVML01XX00000000000017613", ["06"]),
        ("027699GSVML01XXGREENHOUSE16XXXXX", ["10"]),
        ("028284GSVML01XXMERGASVARDOME2025", ["09"]),
        ("002505GSVML01XX0000GMPREMIUM189N", ["05"]),
        ("035819GSVML05XXDMPSVGASONLINEX01", ["03", "10"]),
        ("030315GSVML05XX0PORTAUNAMICOMA26", ["03", "06", "07", "10"]),
        ("000836GSVML01XX000000000000FGASP", ["03", "06", "10"]),
        ("000035GSVML01XXLIBEROVALORE26DOM", ["04", "05", "06"]),
        ("000035GSVML01XXLIBEROVAR1DOMESTI", ["04", "05", "06", "09"]),
        ("029518GSVML01XXGS11_DM_BA_000121", ["03", "04", "05", "06", "07"]),
        ("027870GSVML02XX00000000GASONLINE", ["03", "06", "07", "09", "10"]),
        ("021889GSFML07XXYYFIXGASOVCAS2026", ["05", "06", "07", "10"]),
        (
            "024632GSVML01XXSTDDOMGASVAR00006",
            ["03", "04", "05", "06", "07", "09", "10"],
        ),
    ],
)
def test_regulated_components_as_declared(parsed, code, components):
    assert _offer(parsed, code).regulated_components == components


def test_psbil_index(parsed):
    assert _offer(parsed, "025434GSVML01XXGX105439010001226").index == "psbil"


def test_bimonthly_and_quarterly_psv_use_psv(parsed):
    assert _offer(parsed, "000657GSVML01XX00000ST3GDX122611").index == "psv"  # IDX 10
    assert _offer(parsed, "023034GSVML11XXCONGASCASAV010426").index == "psv"  # IDX 03


@pytest.mark.parametrize(
    ("idx", "expected"),
    [
        ("14", "psv"),
        ("10", "psv"),
        ("03", "psv"),
        ("15", "psbil"),
        ("11", "psbil"),
        ("04", "psbil"),
    ],
)
def test_gas_idx_mapping(idx, expected):
    assert policy.gas_idx_to_index(idx) == (expected, None)


@pytest.mark.parametrize("idx", ["05", "06", "07", "99", None])
def test_gas_idx_excluded_with_reason(idx):
    index, reason = policy.gas_idx_to_index(idx)
    assert index is None
    assert reason


def test_cmem_tutela_offer_excluded(parsed):
    # IDX 06 (CMEM) and a Sconto with TIPOLOGIA 04.
    assert (
        _excluded_reason(parsed, "027069GSVML01XX0000000MTGC202612")
        == policy.GAS_TUTELA_REASON
    )


def test_fixed_offer_with_index_excluded(parsed):
    reason = _excluded_reason(parsed, "001145GSFML01XX00FAMIGLIASICURAG")
    assert reason.startswith(policy.GAS_FIXED_WITH_INDEX_REASON)


def test_business_and_condominium_excluded(parsed):
    assert "non domestica" in _excluded_reason(
        parsed, "030367GSVML01XXORANG000000000804"
    )
    assert "condominio" in _excluded_reason(parsed, "030231GSVML01XX999CONDOMINIXDOMX")


def test_unsupported_structures_excluded(parsed):
    assert "PeriodoValidita" in _excluded_reason(
        parsed, "029748GSFML01XX261201GDDUE000000"
    )
    assert "Dispacciamento" in _excluded_reason(parsed, "100702A")


def test_geo_restricted_offer(parsed):
    regional = _offer(parsed, "000694GSVML01XXSOLUZIONEGAS0226D")
    assert regional.geo is not None and regional.geo.regioni
    communal = _offer(parsed, "000446GSFML06XXXXXGMMIAFISSA36AG")
    assert communal.geo is not None and len(communal.geo.comuni) > 1


def test_eur_smc_discount_keeps_unit(parsed):
    offer = _offer(parsed, "001145GSVML01XX026GASONLINESOCIO")
    assert any(d.unit is DiscountUnit.EUR_SMC for d in offer.discounts)


def test_percent_and_one_off_discounts(parsed):
    percent = _offer(parsed, "043981GSFML24XX0022240020004926A")
    assert any(d.unit is DiscountUnit.PERCENT for d in percent.discounts)
    one_off = _offer(parsed, "000416GSVML02XXSEPSVPRDO01012026")
    assert any(d.unit is DiscountUnit.EUR_ONE_OFF for d in one_off.discounts)


def test_consumption_limits(parsed):
    limited = _offer(parsed, "027220GSVML01XXP0000000000000415")
    assert (
        limited.consumption_min_kwh is not None
        or limited.consumption_max_kwh is not None
    )
    # CONSUMO_MAX=0 means "no upper limit" in gas files
    assert (
        _offer(parsed, "019773GSVML01XX0DO0PSV0825000668").consumption_max_kwh is None
    )


def test_dual_references_recorded_unresolved(parsed):
    start_gas = _offer(parsed, "026658GSVML01XX0000000STARTGAS26")
    assert start_gas.single_fuel is True
    assert start_gas.dual_partner_ids == ["026658ESVML01XX000000STARTLUCE26"]
    costi = _offer(parsed, "000852DSVML02XXCOSTIFISSIDUAL24D")
    assert costi.single_fuel is False
    assert costi.dual_partner_ids == ["000852DSVFL02XXCOSTIFISSIDUAL24D"]


def test_dual_offers_excluded_when_not_accepted():
    rows = parse_mlibero_file(
        str(FIXTURES / "gas_mlibero.xml"), Parameters(), commodity=Commodity.GAS
    )
    by_id = {(r.row_id if isinstance(r, Excluded) else r.id): r for r in rows}
    assert isinstance(by_id["000852DSVML02XXCOSTIFISSIDUAL24D"], Excluded)


def test_non_gas_file_rejected():
    rows = parse_mlibero_file(
        str(FIXTURES / "mlibero.xml"),
        Parameters(),
        commodity=Commodity.GAS,
        accept_dual=True,
    )
    assert rows
    assert all(isinstance(r, Excluded) and "TIPO_MERCATO" in r.reason for r in rows)


def test_gas_offer_model_rules():
    base = {
        "id": "x",
        "commodity": Commodity.GAS,
        "supplier": "s",
        "name": "n",
        "source": OfferSource.MLIBERO,
        "price_type": PriceType.VARIABLE,
        "band_structure": BandStructure.MONO,
        "spread_eur_kwh": {"mono": 0.1},
        "fixed_fee_eur_year": 10.0,
    }
    with pytest.raises(ValueError, match="psv/psbil"):
        Offer(**base)
    assert Offer(**base, index="psv").index == "psv"
    with pytest.raises(ValueError, match="mono"):
        Offer(
            **{**base, "band_structure": BandStructure.F1F23},
            index="psv",
        )


def test_old_offer_json_loads_as_electricity():
    offer = Offer.model_validate(
        {
            "id": "old",
            "supplier": "s",
            "name": "n",
            "source": "mlibero",
            "price_type": "fixed",
            "band_structure": "mono",
            "energy_price_eur_kwh": {"mono": 0.2},
            "spread_eur_kwh": {"mono": 0.0},
            "fixed_fee_eur_year": 0.0,
        }
    )
    assert offer.commodity is Commodity.ELECTRICITY
    assert offer.single_fuel is True
    assert offer.dual_partner_ids == []
    assert offer.index == "pun"


# -- PLACET gas ------------------------------------------------------------


@pytest.fixture(scope="module")
def placet_rows():
    return parse_placet_gas_file(str(FIXTURES / "gas_placet.csv"))


def test_placet_gas_offers(placet_rows):
    offers = [r for r in placet_rows if isinstance(r, Offer)]
    assert offers
    for offer in offers:
        assert offer.commodity is Commodity.GAS
        assert offer.source is OfferSource.PLACET
        assert offer.band_structure is BandStructure.MONO
        assert offer.duration_months == 12
        assert offer.regulated_components == []
    fixed = [o for o in offers if o.price_type is PriceType.FIXED]
    variable = [o for o in offers if o.price_type is PriceType.VARIABLE]
    assert fixed and variable
    assert all(o.energy_price_eur_kwh["mono"] > 0 for o in fixed)
    assert all(o.index == "psv" and not o.energy_price_eur_kwh for o in variable)
    assert all(o.fixed_fee_eur_year > 0 for o in offers)


def test_placet_gas_known_rows(placet_rows):
    by_id = {
        (r.row_id if isinstance(r, PlacetExcluded) else r.id): r for r in placet_rows
    }
    fixed = by_id["028269GSFMP01XXPLACGFISDOM260821"]
    assert isinstance(fixed, Offer)
    assert fixed.energy_price_eur_kwh == {"mono": pytest.approx(1.85)}
    assert fixed.fixed_fee_eur_year == pytest.approx(300.0)
    variable = by_id["028269GSVMP01XXPLACGVARDOM260812"]
    assert isinstance(variable, Offer)
    assert variable.spread_eur_kwh == {"mono": pytest.approx(0.45)}
    assert variable.fixed_fee_eur_year == pytest.approx(300.0)


def test_placet_gas_non_household_excluded(placet_rows):
    reasons = [r.reason for r in placet_rows if isinstance(r, PlacetExcluded)]
    assert any("non domestica" in r for r in reasons)
    assert any("condominio" in r for r in reasons)


def test_placet_gas_geo_restricted(placet_rows):
    geo = [r for r in placet_rows if isinstance(r, Offer) and r.geo is not None]
    assert geo


# -- parameters & indices --------------------------------------------------


def test_gas_parameters_keep_only_regulated_components():
    params = parse_parameters_file(str(FIXTURES / "gas_params.csv"))
    kept = gas_regulated_parameters(params)
    assert set(kept) == {"cpr", "grad", "qvd_f_d", "qvd_v_d"}
    assert kept["qvd_f_d"] == pytest.approx(55.39)
    assert kept["qvd_v_d"] == pytest.approx(0.007946)
    assert "tau1_cc1_a1" in params.values  # present in the file, never kept


def test_gas_indices_series():
    series = parse_gas_indices_file(str(FIXTURES / "indices.csv"))
    assert set(series) == {"psv", "psbil"}
    assert len(series["psv"].values) >= 12
    from datetime import date

    assert series["psbil"].get(date(2026, 6, 1)) == pytest.approx(0.504790)
    assert series["psv"].get(date(2026, 6, 1)) == pytest.approx(0.504194)
