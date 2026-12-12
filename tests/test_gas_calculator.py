"""Gas and dual-fuel engine: golden Portale values, scenarios, eligibility,
regulated components, dual comparison."""

from __future__ import annotations

import pathlib
from datetime import date

import pytest
import yaml
from conftest import GAS_FIXTURE_TODAY
from helpers import fixed_offer, make_profile, make_pun, months_from

from bestbill.arera.mlibero import Excluded, parse_mlibero_file
from bestbill.arera.parameters import Parameters
from bestbill.core.calculator import DUAL_ONLY_REASON, compare
from bestbill.core.calculator import compare as compare_electricity
from bestbill.core.gas import compare_dual, compare_gas
from bestbill.core.gas_models import (
    GAS_COST_LABEL,
    GasConsumptionProfile,
    GasMonthlyConsumption,
    GasRegulatedParameters,
)
from bestbill.core.models import (
    BreakEvenStatus,
    Commodity,
    ConsumptionTier,
    Discount,
    DiscountUnit,
    DiscountValidity,
    Flat,
    Offer,
    PunSeries,
    Scaled,
)

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
GOLDEN = yaml.safe_load((FIXTURES / "golden" / "gas_portale.yaml").read_text())
MILANO = "015146"
START = (2025, 12)


def gas_profile(smc_list: list[float], start=START) -> GasConsumptionProfile:
    return GasConsumptionProfile(
        months=[
            GasMonthlyConsumption(month=m, smc=v)
            for m, v in zip(months_from(start), smc_list, strict=True)
        ]
    )


def series(values: list[float], start=START) -> PunSeries:
    return make_pun(values, start)


def gas_offer(
    offer_id="g1",
    supplier="Alfa",
    name="Alfa Gas",
    price=0.80,
    fee=100.0,
    variable=False,
    spread=0.0,
    index="psv",
    **kwargs,
) -> Offer:
    return Offer(
        id=offer_id,
        commodity=Commodity.GAS,
        supplier=supplier,
        name=name,
        source="mlibero",
        price_type="variable" if variable else "fixed",
        band_structure="mono",
        energy_price_eur_kwh={} if variable else {"mono": price},
        spread_eur_kwh={"mono": spread},
        fixed_fee_eur_year=fee,
        index=index if variable else "pun",
        **kwargs,
    )


FLAT12 = [100.0] * 12
PROFILE = gas_profile(FLAT12)  # 1,200 Smc
PSV = series([0.50] * 12)


def cmp_gas(offers, profile=PROFILE, indices=None, **kw):
    kw.setdefault("today", GAS_FIXTURE_TODAY)
    return compare_gas(
        offers, profile, {"psv": PSV} if indices is None else indices, **kw
    )


# ---------------------------------------------------------------- golden ---


@pytest.fixture(scope="module")
def golden_offers() -> dict[str, Offer]:
    rows = parse_mlibero_file(
        str(FIXTURES / "arera" / "gas_mlibero.xml"),
        Parameters(),
        commodity=Commodity.GAS,
        accept_dual=True,
    )
    return {r.id: r for r in rows if not isinstance(r, Excluded)}


def test_golden_portale_gas(golden_offers):
    smc = GOLDEN["consumption_smc"]
    psv = GOLDEN["psv_part_eur"] / smc
    profile = gas_profile([smc / 12] * 12)
    params = GasRegulatedParameters(ccr_eur_smc=GOLDEN["ccr_eur"] / smc)
    offers = [golden_offers[g["code"]] for g in GOLDEN["offers"]]
    result = compare_gas(
        offers,
        profile,
        {"psv": series([0.1] * 12)},  # irrelevant: flat scenario
        params,
        Flat(value=psv),
        today=GAS_FIXTURE_TODAY,
        istat_comune=MILANO,
    )
    by_id = {r.offer_id: r for r in result.results}
    assert len(by_id) == len(GOLDEN["offers"]), result.excluded
    for g in GOLDEN["offers"]:
        assert by_id[g["code"]].cost_eur == pytest.approx(
            g["vendita_eur"], abs=g["tolerance_eur"]
        ), g["name"]
    # CCR is flagged as an estimate, only where declared
    assert by_id["014629GSVML01XXGNSPUDVAR2610SAGN"].estimated_components == ["ccr"]
    assert by_id["000328GSVML01XX00000000000OP2030"].estimated_components == []
    assert result.assumptions.estimated_components == ["ccr"]
    assert result.assumptions.cost_label == GAS_COST_LABEL


# ------------------------------------------------------------- pricing -----


def test_fixed_breakdown_and_display_fields():
    r = cmp_gas(
        [gas_offer(price=0.8, fee=100.0, per_kwh_extras_eur=0.05, one_off_fee_eur=10)]
    )
    res = r.results[0]
    assert res.breakdown.energy == pytest.approx(960)
    assert res.breakdown.fixed_fees == 100
    assert res.breakdown.per_kwh_extras == pytest.approx(60)
    assert res.breakdown.power_fee == 0
    assert res.breakdown.dispatching == 0
    assert res.cost_eur == pytest.approx(960 + 100 + 60 + 10)
    assert res.energy_price_kind == "fixed" and res.index is None
    assert res.energy_price_eur_smc == pytest.approx(0.8)
    assert res.eur_per_smc_effective == pytest.approx(res.cost_eur / 1200)
    assert res.rank == 1 and res.delta_vs_best_eur == 0


def test_variable_psv_monthly_series():
    psv = series([0.4, 0.5, 0.6] * 4)
    profile = gas_profile([200, 100, 0] * 4)
    r = cmp_gas([gas_offer(variable=True, spread=0.1, fee=0)], profile, {"psv": psv})
    # Σ smc×psv = 4×(80+50) = 520; spread 0.1×1200... total smc = 1200
    assert r.results[0].cost_eur == pytest.approx(520 + 0.1 * 1200)
    assert r.results[0].energy_price_kind == "index_spread"
    assert r.results[0].index == "psv"
    assert r.results[0].energy_price_eur_smc == pytest.approx(0.1)


def test_psbil_offer_uses_psbil_series():
    psbil = series([0.70] * 12)
    offers = [
        gas_offer("p", variable=True, index="psbil", fee=0),
        gas_offer("v", variable=True, index="psv", fee=0),
    ]
    r = cmp_gas(offers, indices={"psv": PSV, "psbil": psbil})
    by = {x.offer_id: x for x in r.results}
    assert by["p"].cost_eur == pytest.approx(0.70 * 1200)
    assert by["v"].cost_eur == pytest.approx(0.50 * 1200)
    assert by["p"].index == "psbil"
    assert set(r.assumptions.index_months_used) == {"psv", "psbil"}


def test_missing_index_series_excludes_variable_only():
    r = cmp_gas(
        [gas_offer("p", variable=True, index="psbil"), gas_offer("f")],
        indices={"psv": PSV},
    )
    assert [x.offer_id for x in r.results] == ["f"]
    assert r.excluded == [("p", "Psbil non disponibile per il periodo richiesto")]


def test_missing_months_substituted_and_reported():
    short = series([0.3, 0.4, 0.5])  # Dec 2025 – Feb 2026 only
    r = cmp_gas([gas_offer(variable=True, fee=0)], indices={"psv": short})
    used = r.assumptions.index_months_used["psv"]
    assert used[date(2026, 2, 1)] == 0.5
    assert used[date(2026, 8, 1)] == 0.5  # latest earlier month
    assert r.assumptions.substituted_index_months["psv"] == months_from((2026, 3), 9)
    assert r.results[0].cost_eur == pytest.approx(100 * (0.3 + 0.4 + 10 * 0.5))


def test_scaled_and_flat_scenarios():
    off = [gas_offer(variable=True, fee=0)]
    scaled = cmp_gas(off, scenario=Scaled(factor=1.2))
    assert scaled.results[0].cost_eur == pytest.approx(0.5 * 1.2 * 1200)
    assert "+20%" in scaled.assumptions.statement
    flat = cmp_gas(off, scenario=Flat(value=0.9))
    assert flat.results[0].cost_eur == pytest.approx(0.9 * 1200)
    assert "0,900 €/Smc" in flat.assumptions.statement
    assert "il PSV" in flat.assumptions.statement


def test_marginal_tiers_on_annual_smc():
    tiers = [
        ConsumptionTier(from_kwh=0, to_kwh=700, price_eur_kwh=0.0),
        ConsumptionTier(from_kwh=700, to_kwh=None, price_eur_kwh=0.1),
    ]
    off = gas_offer(variable=True, fee=0, spread_tiers_eur_kwh={"mono": tiers})
    r = cmp_gas([off])
    assert r.results[0].cost_eur == pytest.approx(0.5 * 1200 + 0.1 * 500)
    assert r.results[0].energy_price_eur_smc == pytest.approx(50 / 1200)
    fixed = gas_offer("f", price=0.8, fee=0, energy_price_tiers_eur_kwh={"mono": tiers})
    assert cmp_gas([fixed]).results[0].cost_eur == pytest.approx(0.8 * 1200 + 50)


@pytest.mark.parametrize(
    ("smc_min", "smc_max", "eligible"),
    [(None, 1500, True), (None, 1000, False), (1300, None, False), (None, 0, True)],
)
def test_consumo_min_max_on_annual_smc(smc_min, smc_max, eligible):
    off = gas_offer(consumption_min_kwh=smc_min, consumption_max_kwh=smc_max)
    r = cmp_gas([off])
    assert bool(r.results) is eligible
    if not eligible:
        assert "soglia" in r.excluded[0][1]


def test_validity_window_residency_geo_use_clock():
    offers = [
        gas_offer("future", valid_from=date(2027, 1, 1)),
        gas_offer("past", valid_to=date(2026, 1, 1)),
        gas_offer("res", residency="non_residents"),
        gas_offer("ok"),
    ]
    r = cmp_gas(offers)
    assert [x.offer_id for x in r.results] == ["ok"]
    assert {e[0] for e in r.excluded} == {"future", "past", "res"}


def test_electricity_offer_not_priced_as_gas():
    r = cmp_gas([fixed_offer("e1")])
    assert r.results == [] and r.excluded[0][0] == "e1"


@pytest.mark.parametrize(
    ("codes", "extra"),
    [
        (["03"], 0.02 * 1200),
        (["04"], 0.03 * 1200),
        (["05"], 0.04 * 1200),
        (["09"], 50.0),
        (["10"], 0.01 * 1200),
        (["06", "07"], 0.0),
        (["03", "04", "05", "06", "07", "09", "10"], 24 + 36 + 48 + 50 + 12),
    ],
)
def test_regulated_components(codes, extra):
    params = GasRegulatedParameters(
        ccr_eur_smc=0.02, cpr=0.03, grad=0.04, qvd_f_d=50.0, qvd_v_d=0.01
    )
    off = gas_offer(price=0.8, fee=100, regulated_components=codes)
    res = cmp_gas([off], params=params).results[0]
    assert res.cost_eur == pytest.approx(960 + 100 + extra)
    assert res.breakdown.dispatching == pytest.approx(extra)
    assert sum(res.regulated_components_eur.values()) == pytest.approx(extra)
    assert res.estimated_components == (["ccr"] if "03" in codes else [])


def test_qvd_split_between_fixed_and_variable():
    params = GasRegulatedParameters(qvd_f_d=55.39, qvd_v_d=0.007946)
    res = cmp_gas(
        [gas_offer(regulated_components=["09", "10"])], params=params
    ).results[0]
    assert res.regulated_components_eur == pytest.approx(
        {"qvd_f": 55.39, "qvd_v": 0.007946 * 1200}
    )


def test_missing_regulated_parameter_excludes_offer():
    r = cmp_gas(
        [gas_offer(regulated_components=["03"])], params=GasRegulatedParameters()
    )
    assert r.results == []
    assert "CCR" in r.excluded[0][1]


def test_discounts_all_kinds():
    ds = [
        Discount(
            name="pct",
            validity=DiscountValidity.ON_ENTRY,
            conditional=False,
            amount=10,
            unit=DiscountUnit.PERCENT,
        ),
        Discount(
            name="smc",
            validity=DiscountValidity.ON_ENTRY,
            conditional=False,
            amount=0.02,
            unit=DiscountUnit.EUR_SMC,
        ),
        Discount(
            name="year",
            validity=DiscountValidity.ON_ENTRY,
            conditional=False,
            amount=30,
            unit=DiscountUnit.EUR_YEAR,
        ),
        Discount(
            name="inst",
            validity=DiscountValidity.ON_ENTRY,
            conditional=False,
            amount=120,
            unit=DiscountUnit.EUR_ONE_OFF,
            instalment_months=24,
            instalment_amount_eur=5,
        ),
        Discount(
            name="cond",
            validity=DiscountValidity.ON_ENTRY,
            conditional=True,
            amount=99,
            unit=DiscountUnit.EUR_YEAR,
        ),
    ]
    res = cmp_gas([gas_offer(price=0.8, fee=100, discounts=ds)]).results[0]
    expected = 96 + 24 + 30 + 60  # 12 × 5 instalments
    assert res.breakdown.discounts == pytest.approx(expected)
    assert res.cost_eur == pytest.approx(960 + 100 - expected)
    assert {a.name for a in res.applied_discounts} == {"pct", "smc", "year", "inst"}
    assert [d.name for d in res.conditional_discounts] == ["cond"]
    # after-discount price: percent + €/Smc only
    assert res.energy_price_after_discounts_eur_smc == pytest.approx(0.8 - 0.08 - 0.02)
    assert res.energy_discount_pct == 12.5


def test_break_even_index_against_cheapest_fixed():
    offers = [
        gas_offer("f", price=0.70, fee=100),  # 940
        gas_offer("v", variable=True, spread=0.05, fee=50),  # 1200 P + 60 + 50
    ]
    res = {x.offer_id: x for x in cmp_gas(offers).results}
    assert res["v"].break_even_index_eur_smc == pytest.approx((940 - 110) / 1200)
    assert res["v"].break_even_status is BreakEvenStatus.CHEAPER_BELOW
    assert res["f"].break_even_status is None


def test_break_even_never_cheaper_and_no_fixed():
    offers = [
        gas_offer("f", price=0.0, fee=0),
        gas_offer("v", variable=True, spread=0.05, fee=50),
    ]
    v = {x.offer_id: x for x in cmp_gas(offers).results}["v"]
    assert v.break_even_index_eur_smc is None
    assert v.break_even_status is BreakEvenStatus.NEVER_CHEAPER
    only_var = cmp_gas([gas_offer("v", variable=True)]).results[0]
    assert only_var.break_even_status is None


def test_ranking_and_delta():
    r = cmp_gas([gas_offer("a", price=0.9), gas_offer("b", price=0.7)])
    assert [x.offer_id for x in r.results] == ["b", "a"]
    assert r.results[1].delta_vs_best_eur == pytest.approx(0.2 * 1200)


def test_statement_italian_gas():
    s = cmp_gas([gas_offer()]).assumptions.statement
    assert "dic 2025 – nov 2026" in s
    assert "il PSV ripetesse l'andamento di quel periodo" in s


# ------------------------------------------------------------ dual-only ----


def test_dual_only_excluded_from_single_compare():
    dual_g = gas_offer("dg", single_fuel=False, dual_partner_ids=["de"])
    r = cmp_gas([dual_g, gas_offer("g")])
    assert [x.offer_id for x in r.results] == ["g"]
    assert r.excluded == [("dg", DUAL_ONLY_REASON)]
    e = compare(
        [fixed_offer("de", single_fuel=False), fixed_offer("e")],
        make_profile([100] * 12),
        make_pun([0.1] * 12),
        today=date(2025, 6, 1),
    )
    assert [x.offer_id for x in e.results] == ["e"]
    assert e.excluded == [("de", DUAL_ONLY_REASON)]


# ----------------------------------------------------------------- dual ----

E_PROFILE = make_profile([200] * 12, start=START)
PUN = make_pun([0.10] * 12, start=START)


def dual(offers, **kw):
    kw.setdefault("today", GAS_FIXTURE_TODAY)
    return compare_dual(offers, E_PROFILE, PROFILE, PUN, {"psv": PSV}, **kw)


def e_offer(oid, supplier, price, vat=None, **kw):
    return fixed_offer(
        oid, supplier, f"{supplier} Luce", price=price, fee=0, supplier_vat=vat, **kw
    )


def g_offer(oid, supplier, price, vat=None, **kw):
    return gas_offer(
        oid, supplier, f"{supplier} Gas", price=price, fee=0, supplier_vat=vat, **kw
    )


def test_dual_best_combination_and_single_supplier_by_vat():
    offers = [
        e_offer("eA", "Alfa Spa", 0.20, "111"),  # 480
        e_offer("eB", "Beta", 0.10, "222"),  # 240
        e_offer("eB2", "Beta", 0.12, "222"),
        g_offer("gA", "Alfa S.p.A.", 0.60, "111"),  # 720 (name differs, VAT same)
        g_offer("gB", "Beta", 0.90, "222"),  # 1080
        g_offer("gC", "Gamma", 0.50, "333"),  # 600
    ]
    d = dual(offers)
    best = d.best_combination
    assert (best.electricity.offer_id, best.gas.offer_id) == ("eB", "gC")
    assert best.total_cost_eur == pytest.approx(240 + 600)
    assert best.supplier is None and best.rank == 1
    pairs = [(p.electricity.offer_id, p.gas.offer_id) for p in d.single_supplier]
    by = {p.supplier: p for p in d.single_supplier}
    assert by["Beta"].total_cost_eur == pytest.approx(240 + 1080)
    assert by["Alfa Spa"].total_cost_eur == pytest.approx(480 + 720)
    # eA+gA = 1200 < eB+gB = 1320
    assert pairs[0] == ("eA", "gA") and [p.rank for p in d.single_supplier] == [1, 2]
    assert d.single_supplier[0].delta_vs_best_combination_eur == pytest.approx(
        1200 - 840
    )
    assert d.linked_dual == []
    assert d.gas_assumptions.cost_label == GAS_COST_LABEL


def test_single_supplier_name_fallback_without_vat():
    offers = [
        e_offer("e1", "Società Èlia", 0.1),
        g_offer("g1", "societa elia", 0.5),
        g_offer("g2", "Other", 0.1),
    ]
    d = dual(offers)
    assert [(p.electricity.offer_id, p.gas.offer_id) for p in d.single_supplier] == [
        ("e1", "g1")
    ]


def test_linked_pair_cost_is_sum_of_parts_either_direction():
    e_link = e_offer(
        "eL", "Delta", 0.30, "444", single_fuel=False, dual_partner_ids=["gL"]
    )
    g_link = g_offer("gL", "Delta", 0.70, "444", single_fuel=False)
    e2 = e_offer("eM", "Eps", 0.30, "555", single_fuel=False)
    g2 = g_offer("gM", "Eps", 0.70, "555", single_fuel=False, dual_partner_ids=["eM"])
    cheap = [e_offer("e0", "Zed", 0.10, "999"), g_offer("g0", "Zed", 0.50, "999")]
    d = dual([e_link, g_link, e2, g2, *cheap])
    assert {(p.electricity.offer_id, p.gas.offer_id) for p in d.linked_dual} == {
        ("eL", "gL"),
        ("eM", "gM"),
    }
    p = d.linked_dual[0]
    assert p.total_cost_eur == pytest.approx(p.electricity.cost_eur + p.gas.cost_eur)
    assert p.total_cost_eur == pytest.approx(0.30 * 2400 + 0.70 * 1200)
    assert p.delta_vs_best_combination_eur == pytest.approx(
        p.total_cost_eur - (240 + 600)
    )
    # dual-only parts never enter best_combination / single_supplier
    assert (
        d.best_combination.electricity.offer_id,
        d.best_combination.gas.offer_id,
    ) == ("e0", "g0")
    assert [x.supplier for x in d.single_supplier] == ["Zed"]


def test_linked_pair_with_ineligible_part_dropped_and_single_fuel_linked_allowed():
    e_link = e_offer(
        "eL", "Delta", 0.30, "444", single_fuel=False, dual_partner_ids=["gL"]
    )
    g_bad = g_offer(
        "gL", "Delta", 0.70, "444", single_fuel=False, valid_to=date(2026, 1, 1)
    )
    e_ok = e_offer("eS", "Eps", 0.30, "555", dual_partner_ids=["gS"])
    g_ok = g_offer("gS", "Eps", 0.70, "555")
    d = dual([e_link, g_bad, e_ok, g_ok])
    assert [(p.electricity.offer_id, p.gas.offer_id) for p in d.linked_dual] == [
        ("eS", "gS")
    ]
    assert ("gL", "offerta scaduta (valid_to nel passato)") in d.excluded_gas


def test_dual_with_missing_side_has_no_best_combination():
    d = dual([e_offer("e1", "A", 0.1, "1")])
    assert (
        d.best_combination is None and d.single_supplier == [] and d.linked_dual == []
    )


def test_electricity_compare_unchanged_signature():
    r = compare_electricity(
        [fixed_offer("e")],
        make_profile([100] * 12),
        make_pun([0.1] * 12),
        today=date(2025, 6, 1),
    )
    assert r.assumptions.cost_label == "costo materia energia (IVA esclusa)"
