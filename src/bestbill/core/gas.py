"""Gas and dual-fuel cost engine (pure, no I/O).

See docs/pricing-policy.md "Gas" and "Dual fuel". Reuses the electricity
machinery (:mod:`bestbill.core.calculator`) for eligibility, scenarios,
series substitution and discounts; electricity ``compare()`` is unchanged
apart from excluding dual-only offers.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from datetime import date
from typing import Literal

from bestbill import clock
from bestbill.arera import policy
from bestbill.core.calculator import (
    DUAL_ONLY_REASON,
    _apply_scenario,
    _conditional_discounts,
    _is_eligible,
    _italian_month_year,
    _priced_discounts,
    _resolve_pun_month,
    compare,
)
from bestbill.core.gas_models import (
    DualComparison,
    DualPair,
    GasAssumptions,
    GasComparison,
    GasConsumptionProfile,
    GasOfferResult,
    GasRegulatedParameters,
)
from bestbill.core.models import (
    AppliedDiscount,
    BreakEvenStatus,
    Commodity,
    ComuneRef,
    ConsumptionProfile,
    CostBreakdown,
    Discount,
    DiscountUnit,
    Flat,
    Historical,
    Offer,
    OfferResult,
    PriceType,
    PunSeries,
    Scaled,
    Scenario,
)
from bestbill.geo import resolve_comune

__all__ = ["compare_gas", "compare_dual", "GAS_INDICES"]

#: Gas indices a variable offer may be priced on.
GAS_INDICES = ("psv", "psbil")

_INDEX_LABEL = {"psv": "PSV", "psbil": "Psbil"}


def _resolve_index_series(
    series: PunSeries | None, months: list[date]
) -> tuple[dict[date, float], list[date]] | None:
    """Raw (pre-scenario) index value per month, substituting a missing month
    like the PUN is (latest earlier month, else latest overall). ``None`` if
    the series is missing or empty."""
    if series is None or series.is_empty:
        return None
    resolved: dict[date, float] = {}
    substituted: list[date] = []
    for month in months:
        found = _resolve_pun_month(series, month)
        if found is None:
            return None
        resolved[month] = found[0]
        if found[1]:
            substituted.append(month)
    return resolved, substituted


def _gas_statement(period_start: date, period_end: date, scenario: Scenario) -> str:
    period = f"{_italian_month_year(period_start)} – {_italian_month_year(period_end)}"
    base = (
        "Non include costi di rete, oneri di sistema e imposte: sono uguali "
        "per ogni fornitore e non dipendono dalla scelta dell'offerta."
    )
    lead = (
        "Spesa ipotetica nei prossimi 12 mesi, se consumassi come in "
        f"{period} e, per le offerte a prezzo variabile, il PSV"
    )
    tail = f"È una simulazione, non una previsione. {base}"
    if isinstance(scenario, Historical):
        return f"{lead} ripetesse l'andamento di quel periodo. {tail}"
    if isinstance(scenario, Scaled):
        pct = round((scenario.factor - 1) * 100)
        sign = "+" if pct >= 0 else ""
        return (
            f"{lead} ripetesse l'andamento di quel periodo con una variazione "
            f"del {sign}{pct}%. {tail}"
        )
    if isinstance(scenario, Flat):
        value = f"{scenario.value:.3f}".replace(".", ",")
        return f"{lead} restasse costante a {value} €/Smc. {tail}"
    raise ValueError(f"unsupported scenario: {scenario!r}")


def _gas_eligibility(
    offer: Offer,
    total_smc: float,
    today: date,
    residency: Literal["resident", "non_resident"],
    comune: ComuneRef | None,
    params: GasRegulatedParameters,
    include_dual_only: bool,
) -> str | None:
    if offer.commodity is not Commodity.GAS:
        return "offerta non gas"
    # CONSUMO_MAX = 0 means no upper limit.
    checked = (
        offer.model_copy(update={"consumption_max_kwh": None})
        if offer.consumption_max_kwh == 0
        else offer
    )
    reason = _is_eligible(checked, total_smc, today, residency, comune)
    if reason is not None:
        return reason
    if not offer.single_fuel and not include_dual_only:
        return DUAL_ONLY_REASON
    for code, value, label in (
        ("03", params.ccr_eur_smc, "CCR"),
        ("04", params.cpr, "CPR"),
        ("05", params.grad, "GRAD"),
        ("09", params.qvd_f_d, "QVD fissa"),
        ("10", params.qvd_v_d, "QVD variabile"),
    ):
        if code in offer.regulated_components and value is None:
            return f"parametro regolato mancante: {label}"
    return None


def _regulated_eur(
    offer: Offer, total_smc: float, params: GasRegulatedParameters
) -> dict[str, float]:
    """Euro value of the regulated components the offer declares. QT (06/07)
    adds nothing: it is billed in the network line only (verified against the
    Portale, docs/arera-data-gas.md)."""
    codes = set(offer.regulated_components)
    out: dict[str, float] = {}
    if "03" in codes and params.ccr_eur_smc is not None:
        out["ccr"] = params.ccr_eur_smc * total_smc
    if "04" in codes and params.cpr is not None:
        out["cpr"] = params.cpr * total_smc
    if "05" in codes and params.grad is not None:
        out["grad"] = params.grad * total_smc
    if "09" in codes and params.qvd_f_d is not None:
        out["qvd_f"] = params.qvd_f_d
    if "10" in codes and params.qvd_v_d is not None:
        out["qvd_v"] = params.qvd_v_d * total_smc
    return out


def _estimated(offer: Offer, params: GasRegulatedParameters) -> list[str]:
    declared = {"ccr"} if "03" in offer.regulated_components else set()
    return sorted(declared & params.estimated)


def _spread_value(offer: Offer, total_smc: float) -> float:
    return policy.band_value_eur(
        offer.spread_eur_kwh["mono"], offer.spread_tiers_eur_kwh.get("mono"), total_smc
    )


def _energy_eur(
    offer: Offer,
    monthly_smc: list[float],
    index_by_month: dict[date, float] | None,
    months: list[date],
) -> float:
    """Fixed: price × Smc (marginal tiers on annual Smc) + spread. Variable:
    Σ_m Smc_m × index_m + spread (tiers on annual Smc). No losses."""
    total = sum(monthly_smc)
    energy = _spread_value(offer, total)
    if offer.price_type is PriceType.FIXED:
        energy += policy.band_value_eur(
            offer.energy_price_eur_kwh["mono"],
            offer.energy_price_tiers_eur_kwh.get("mono"),
            total,
        )
    else:
        assert index_by_month is not None
        energy += sum(
            smc * index_by_month[m] for m, smc in zip(months, monthly_smc, strict=True)
        )
    return energy


def _discount_value(
    d: Discount, total_smc: float, base_eur: float, monthly_smc: list[float]
) -> float:
    """Annual euro value of a priced discount. €/Smc discounts reuse the
    €/kWh logic (bands, duration); percent applies to ``base_eur``."""
    if d.unit is DiscountUnit.EUR_SMC:
        d = d.model_copy(update={"unit": DiscountUnit.EUR_KWH})
    elif d.unit is DiscountUnit.EUR_KWH:
        return 0.0  # not a gas unit: keep display-only rather than guess
    return policy.discount_annual_value_eur(d, total_smc, base_eur, monthly_smc)


def _gas_breakdown(
    offer: Offer,
    monthly_smc: list[float],
    index_by_month: dict[date, float] | None,
    months: list[date],
    params: GasRegulatedParameters,
) -> tuple[CostBreakdown, list[AppliedDiscount], dict[str, float]]:
    total = sum(monthly_smc)
    energy = _energy_eur(offer, monthly_smc, index_by_month, months)
    quota = total * offer.per_kwh_extras_eur
    regulated = _regulated_eur(offer, total, params)
    applied: list[AppliedDiscount] = []
    for d in _priced_discounts(offer):
        value = _discount_value(d, total, energy, monthly_smc)
        if value > 0:
            fixed = d.unit in (DiscountUnit.EUR_YEAR, DiscountUnit.EUR_ONE_OFF)
            applied.append(
                AppliedDiscount(
                    name=d.name,
                    amount_in_estimate_eur=value,
                    declared_amount_eur=d.amount if fixed else None,
                    unit=d.unit,
                    instalment_months=d.instalment_months if fixed else None,
                    instalment_amount_eur=d.instalment_amount_eur if fixed else None,
                )
            )
    discounts = sum(a.amount_in_estimate_eur for a in applied)
    regulated_total = sum(regulated.values())
    total_cost = (
        energy
        + offer.fixed_fee_eur_year
        + quota
        + regulated_total
        + offer.one_off_fee_eur
        - discounts
    )
    breakdown = CostBreakdown(
        energy=energy,
        fixed_fees=offer.fixed_fee_eur_year,
        per_kwh_extras=quota,
        power_fee=0.0,
        dispatching=regulated_total,
        one_off=offer.one_off_fee_eur,
        discounts=discounts,
        total=total_cost,
    )
    return breakdown, applied, regulated


def _listed_price(offer: Offer, total_smc: float) -> float:
    if total_smc <= 0:
        return 0.0
    if offer.price_type is PriceType.FIXED:
        value = policy.band_value_eur(
            offer.energy_price_eur_kwh["mono"],
            offer.energy_price_tiers_eur_kwh.get("mono"),
            total_smc,
        )
    else:
        value = _spread_value(offer, total_smc)
    return value / total_smc


def _after_discount_price(
    offer: Offer, monthly_smc: list[float], listed: float
) -> float:
    """Listed price minus the per-Smc value of the percent and €/Smc priced
    discounts, percent on the listed amount (spread only for variable)."""
    total = sum(monthly_smc)
    if total <= 0:
        return listed
    base = listed * total
    saved = sum(
        _discount_value(d, total, base, monthly_smc)
        for d in _priced_discounts(offer)
        if d.unit in (DiscountUnit.PERCENT, DiscountUnit.EUR_SMC)
    )
    return max(0.0, listed - saved / total)


def _break_even(
    offer: Offer,
    monthly_smc: list[float],
    best_fixed_cost: float | None,
    params: GasRegulatedParameters,
) -> tuple[float | None, BreakEvenStatus | None]:
    """Flat average index value at which this variable offer costs the same
    as the cheapest eligible fixed offer; same semantics as electricity's
    ``_break_even_pun`` (k = total Smc, no losses factor)."""
    total = sum(monthly_smc)
    if best_fixed_cost is None or total <= 0:
        return None, None
    spread = _spread_value(offer, total)
    rest = (
        offer.fixed_fee_eur_year
        + offer.one_off_fee_eur
        + total * offer.per_kwh_extras_eur
        + sum(_regulated_eur(offer, total, params).values())
        + spread
    )
    rest -= sum(
        _discount_value(d, total, spread, monthly_smc) for d in _priced_discounts(offer)
    )
    break_even = (best_fixed_cost - rest) / total
    if break_even <= 0:
        return None, BreakEvenStatus.NEVER_CHEAPER
    return break_even, BreakEvenStatus.CHEAPER_BELOW


def compare_gas(
    offers: list[Offer],
    profile: GasConsumptionProfile,
    indices: dict[str, PunSeries],
    params: GasRegulatedParameters | None = None,
    scenario: Scenario | None = None,
    today: date | None = None,
    residency: Literal["resident", "non_resident"] = "resident",
    istat_comune: str | None = None,
    include_dual_only: bool = False,
) -> GasComparison:
    """Compare gas offers against 12 consecutive months of Smc.

    Prices the vendita-gas cost only (energy/spread, commercial quota, fixed
    fees, regulated components the offer declares, one-off, unconditional
    discounts); network, system charges, taxes and VAT are excluded. ``indices``
    maps ``"psv"``/``"psbil"`` to monthly €/Smc series (missing months are
    substituted like the PUN); the scenario applies to every index.
    ``params`` prices CPR/GRAD/QVD/CCR; an offer declaring a component whose
    parameter is missing is excluded. Dual-only offers (``single_fuel=False``)
    are excluded unless ``include_dual_only``.
    """
    scenario = scenario if scenario is not None else Historical()
    today = today if today is not None else clock.today()
    params = params if params is not None else GasRegulatedParameters()
    months = [m.month for m in profile.months]
    monthly_smc = [m.smc for m in profile.months]
    total = profile.total_smc

    index_used: dict[str, dict[date, float]] = {}
    index_subst: dict[str, list[date]] = {}
    for name in GAS_INDICES:
        resolved = _resolve_index_series(indices.get(name), months)
        if resolved is None:
            index_used[name] = {}
            index_subst[name] = []
        else:
            index_used[name] = _apply_scenario(resolved[0], scenario)
            index_subst[name] = resolved[1]

    comune = resolve_comune(istat_comune) if istat_comune is not None else None
    excluded: list[tuple[str, str]] = []
    eligible: list[Offer] = []
    for offer in offers:
        reason = _gas_eligibility(
            offer, total, today, residency, comune, params, include_dual_only
        )
        if reason is None and offer.price_type is PriceType.VARIABLE:
            if not index_used.get(offer.index):
                reason = (
                    f"{_INDEX_LABEL.get(offer.index, offer.index)} non disponibile "
                    "per il periodo richiesto"
                )
        if reason is not None:
            excluded.append((offer.id, reason))
        else:
            eligible.append(offer)

    priced = {
        o.id: _gas_breakdown(
            o,
            monthly_smc,
            index_used[o.index] if o.price_type is PriceType.VARIABLE else None,
            months,
            params,
        )
        for o in eligible
    }
    costs = {oid: v[0].total for oid, v in priced.items()}
    fixed_costs = [costs[o.id] for o in eligible if o.price_type is PriceType.FIXED]
    best_fixed = min(fixed_costs) if fixed_costs else None
    ordered = sorted(eligible, key=lambda o: (costs[o.id], o.supplier, o.name))
    best_cost = costs[ordered[0].id] if ordered else 0.0

    results: list[GasOfferResult] = []
    estimated_all: set[str] = set()
    for rank, offer in enumerate(ordered, start=1):
        breakdown, applied, regulated = priced[offer.id]
        cost = breakdown.total
        variable = offer.price_type is PriceType.VARIABLE
        be, be_status = (
            _break_even(offer, monthly_smc, best_fixed, params)
            if variable
            else (None, None)
        )
        listed = _listed_price(offer, total)
        after = _after_discount_price(offer, monthly_smc, listed)
        estimated = _estimated(offer, params)
        estimated_all.update(estimated)
        results.append(
            GasOfferResult(
                offer_id=offer.id,
                supplier=offer.supplier,
                name=offer.name,
                price_type=offer.price_type,
                cost_eur=cost,
                delta_vs_best_eur=cost - best_cost,
                eur_per_smc_effective=cost / total if total > 0 else 0.0,
                energy_price_eur_smc=listed,
                energy_price_kind="index_spread" if variable else "fixed",
                index=offer.index if variable else None,
                energy_price_after_discounts_eur_smc=after,
                energy_discount_pct=(
                    round((1 - after / listed) * 100, 1) if after < listed else None
                ),
                rank=rank,
                break_even_index_eur_smc=be,
                break_even_status=be_status,
                one_off_fee_eur=offer.one_off_fee_eur,
                conditional_discounts=_conditional_discounts(offer),
                applied_discounts=applied,
                breakdown=breakdown,
                regulated_components_eur=regulated,
                estimated_components=estimated,
                duration_months=offer.duration_months,
                duration_open_ended=offer.duration_open_ended,
            )
        )

    assumptions = GasAssumptions(
        period_start=profile.period_start,
        period_end=profile.period_end,
        index_months_used=index_used,
        substituted_index_months=index_subst,
        scenario=scenario,
        statement=_gas_statement(profile.period_start, profile.period_end, scenario),
        residency=residency,
        istat_comune=istat_comune,
        estimated_components=sorted(estimated_all),
    )
    return GasComparison(results=results, assumptions=assumptions, excluded=excluded)


# --------------------------------------------------------------------------
# Dual fuel
# --------------------------------------------------------------------------


def _norm_name(name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return "".join(c for c in stripped if c.isalnum())


def _supplier_keys(offers: Sequence[Offer]) -> dict[str, str]:
    """offer id -> supplier key: the VAT number when known; otherwise the VAT
    of another offer with the same normalised name; otherwise the
    normalised name."""
    name_to_vat = {
        _norm_name(o.supplier): o.supplier_vat for o in offers if o.supplier_vat
    }
    keys: dict[str, str] = {}
    for o in offers:
        norm = _norm_name(o.supplier)
        vat = o.supplier_vat or name_to_vat.get(norm)
        keys[o.id] = f"vat:{vat}" if vat else f"name:{norm}"
    return keys


def _pair(
    e: OfferResult, g: GasOfferResult, supplier: str | None
) -> tuple[float, OfferResult, GasOfferResult, str | None]:
    return e.cost_eur + g.cost_eur, e, g, supplier


def _rank_pairs(
    raw: list[tuple[float, OfferResult, GasOfferResult, str | None]],
    best_total: float,
) -> list[DualPair]:
    raw = sorted(raw, key=lambda p: (p[0], p[1].offer_id, p[2].offer_id))
    return [
        DualPair(
            electricity=e,
            gas=g,
            supplier=supplier,
            total_cost_eur=total,
            rank=rank,
            delta_vs_best_combination_eur=total - best_total,
        )
        for rank, (total, e, g, supplier) in enumerate(raw, start=1)
    ]


def compare_dual(
    offers: list[Offer],
    electricity_profile: ConsumptionProfile,
    gas_profile: GasConsumptionProfile,
    pun: PunSeries,
    indices: dict[str, PunSeries],
    params: GasRegulatedParameters | None = None,
    electricity_scenario: Scenario | None = None,
    gas_scenario: Scenario | None = None,
    today: date | None = None,
    residency: Literal["resident", "non_resident"] = "resident",
    istat_comune: str | None = None,
    committed_power_kw: float = 3.0,
) -> DualComparison:
    """Electricity + gas comparison. ``offers`` may mix both commodities.

    - ``best_combination``: cheapest eligible single-fuel electricity offer +
      cheapest eligible single-fuel gas offer (any suppliers).
    - ``single_supplier``: for every supplier (VAT, else normalised name) with
      both, its cheapest single-fuel electricity + cheapest single-fuel gas.
    - ``linked_dual``: explicitly linked pairs (``dual_partner_ids``, either
      direction) whose parts are both eligible; cost = sum of the parts, each
      with its own fees and discounts.

    ``delta_vs_best_combination_eur`` is relative to the best combination
    (negative when the pair beats it).
    """
    today = today if today is not None else clock.today()
    electricity = [o for o in offers if o.commodity is Commodity.ELECTRICITY]
    gas = [o for o in offers if o.commodity is Commodity.GAS]
    e_cmp = compare(
        electricity,
        electricity_profile,
        pun,
        electricity_scenario,
        today,
        residency,
        istat_comune,
        committed_power_kw,
        include_dual_only=True,
    )
    g_cmp = compare_gas(
        gas,
        gas_profile,
        indices,
        params,
        gas_scenario,
        today,
        residency,
        istat_comune,
        include_dual_only=True,
    )
    by_id = {o.id: o for o in offers}
    e_res = {r.offer_id: r for r in e_cmp.results}
    g_res = {r.offer_id: r for r in g_cmp.results}
    e_single = [r for r in e_cmp.results if by_id[r.offer_id].single_fuel]
    g_single = [r for r in g_cmp.results if by_id[r.offer_id].single_fuel]

    best: DualPair | None = None
    best_total = 0.0
    if e_single and g_single:
        e0, g0 = e_single[0], g_single[0]
        best_total = e0.cost_eur + g0.cost_eur
        same = e0.supplier == g0.supplier
        best = DualPair(
            electricity=e0,
            gas=g0,
            supplier=e0.supplier if same else None,
            total_cost_eur=best_total,
            rank=1,
            delta_vs_best_combination_eur=0.0,
        )

    keys = _supplier_keys(electricity + gas)
    cheapest_e: dict[str, OfferResult] = {}
    for r in e_single:  # already cost-ordered
        cheapest_e.setdefault(keys[r.offer_id], r)
    cheapest_g: dict[str, GasOfferResult] = {}
    for gr in g_single:
        cheapest_g.setdefault(keys[gr.offer_id], gr)
    single_raw = [
        _pair(cheapest_e[k], cheapest_g[k], cheapest_e[k].supplier)
        for k in cheapest_e
        if k in cheapest_g
    ]

    linked: dict[tuple[str, str], None] = {}
    for o in electricity:
        for pid in o.dual_partner_ids:
            if o.id in e_res and pid in g_res:
                linked[(o.id, pid)] = None
    for o in gas:
        for pid in o.dual_partner_ids:
            if o.id in g_res and pid in e_res:
                linked[(pid, o.id)] = None
    linked_raw = [
        _pair(
            e_res[eid],
            g_res[gid],
            e_res[eid].supplier if e_res[eid].supplier == g_res[gid].supplier else None,
        )
        for eid, gid in linked
    ]

    return DualComparison(
        best_combination=best,
        single_supplier=_rank_pairs(single_raw, best_total),
        linked_dual=_rank_pairs(linked_raw, best_total),
        electricity_assumptions=e_cmp.assumptions,
        gas_assumptions=g_cmp.assumptions,
        excluded_electricity=e_cmp.excluded,
        excluded_gas=g_cmp.excluded,
    )
