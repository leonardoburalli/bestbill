"""Gas and dual-fuel result models (pure Pydantic, no I/O).

Electricity models (``bestbill.core.models``) are untouched; gas reuses
``Offer``, ``CostBreakdown``, ``AppliedDiscount``, the scenarios and
``PunSeries`` (as a generic monthly series) and adds the types below.
See docs/pricing-policy.md "Gas" and "Dual fuel".
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from bestbill.core.models import (
    AppliedDiscount,
    Assumptions,
    BreakEvenStatus,
    CostBreakdown,
    Discount,
    IndexName,
    OfferResult,
    PriceType,
    Scenario,
)

__all__ = [
    "GAS_COST_LABEL",
    "GasMonthlyConsumption",
    "GasConsumptionProfile",
    "GasRegulatedParameters",
    "GasAssumptions",
    "GasOfferResult",
    "GasComparison",
    "DualPair",
    "DualComparison",
]

#: Label of the cost the gas engine estimates (never the full gas bill).
GAS_COST_LABEL = "costo vendita gas (IVA esclusa)"


class GasMonthlyConsumption(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    month: date
    smc: float = Field(ge=0)

    @field_validator("month")
    @classmethod
    def _month_is_first_of_month(cls, value: date) -> date:
        if value.day != 1:
            raise ValueError("month must be the first day of the calendar month")
        return value


class GasConsumptionProfile(BaseModel):
    """Exactly 12 consecutive calendar months of gas consumption, in Smc."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    months: list[GasMonthlyConsumption]

    @model_validator(mode="after")
    def _exactly_twelve_consecutive_months(self) -> GasConsumptionProfile:
        ordered = sorted(self.months, key=lambda m: m.month)
        seen = [m.month for m in ordered]
        if len(seen) != len(set(seen)):
            raise ValueError("consumption months must be distinct")
        if len(ordered) != 12:
            raise ValueError(
                f"consumption profile must have exactly 12 months, got {len(ordered)}"
            )
        for previous, current in zip(ordered, ordered[1:], strict=False):
            nxt = (
                date(previous.month.year + 1, 1, 1)
                if previous.month.month == 12
                else date(previous.month.year, previous.month.month + 1, 1)
            )
            if current.month != nxt:
                raise ValueError(
                    "consumption months must be 12 consecutive calendar months "
                    f"(gap between {previous.month} and {current.month})"
                )
        object.__setattr__(self, "months", ordered)
        return self

    @property
    def total_smc(self) -> float:
        return sum(m.smc for m in self.months)

    @property
    def period_start(self) -> date:
        return self.months[0].month

    @property
    def period_end(self) -> date:
        return self.months[-1].month


class GasRegulatedParameters(BaseModel):
    """Regulated gas parameters used to price the ``ComponentiRegolate`` an
    offer declares. ``None`` means the value isn't available: offers that
    declare the matching component are then excluded. Build it from the
    catalogue's ``gas_mlibero`` (or ``gas_placet``) plus ``gas_manual``
    parameters -- see :meth:`from_mapping`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: CPR (code 04), €/Smc.
    cpr: float | None = None
    #: GRAD (code 05), €/Smc.
    grad: float | None = None
    #: QVD fissa (code 09), €/year.
    qvd_f_d: float | None = None
    #: QVD variabile (code 10), €/Smc.
    qvd_v_d: float | None = None
    #: CCR (code 03), €/Smc. Not in the open data: manually maintained.
    ccr_eur_smc: float | None = None
    #: Components whose value is a manual estimate, flagged on the results.
    estimated: frozenset[str] = frozenset({"ccr"})

    @classmethod
    def from_mapping(cls, values: dict[str, float]) -> GasRegulatedParameters:
        return cls(
            cpr=values.get("cpr"),
            grad=values.get("grad"),
            qvd_f_d=values.get("qvd_f_d"),
            qvd_v_d=values.get("qvd_v_d"),
            ccr_eur_smc=values.get("ccr_eur_smc"),
        )


class GasAssumptions(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    period_start: date
    period_end: date
    #: Per index (``psv`` / ``psbil``): month -> €/Smc actually used
    #: (after the scenario). Empty for an index with no data.
    index_months_used: dict[str, dict[date, float]]
    #: Per index: months whose value was substituted (latest earlier month).
    substituted_index_months: dict[str, list[date]]
    scenario: Scenario
    statement: str
    residency: Literal["resident", "non_resident"] = "resident"
    istat_comune: str | None = None
    cost_label: str = GAS_COST_LABEL
    #: Regulated components priced with a manual estimate for at least one
    #: eligible offer (today: ``["ccr"]``).
    estimated_components: list[str] = Field(default_factory=list)


class GasOfferResult(BaseModel):
    """Ranking result for one gas offer. Mirrors ``OfferResult`` per Smc.

    ``breakdown`` mapping: ``energy`` = price × Smc (or Σ Smc_m × index_m +
    spread); ``fixed_fees`` = €/year fee; ``per_kwh_extras`` = commercial
    quota (€/Smc); ``power_fee`` = 0; ``dispatching`` = regulated components
    the offer declares (CPR, GRAD, QVD fissa/variabile, CCR; detail in
    ``regulated_components_eur``); ``one_off``; ``discounts``; ``total``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    offer_id: str
    supplier: str
    name: str
    price_type: PriceType
    cost_eur: float
    delta_vs_best_eur: float
    eur_per_smc_effective: float
    #: Advertised unit price €/Smc before VAT: listed price (fixed) or spread
    #: over the index (variable). Excludes index, discounts, quota, fees.
    energy_price_eur_smc: float
    energy_price_kind: Literal["fixed", "index_spread"]
    #: Index of a variable offer (``psv`` | ``psbil``); ``None`` for fixed.
    index: IndexName | None = None
    energy_price_after_discounts_eur_smc: float
    energy_discount_pct: float | None = None
    rank: int = Field(ge=1)
    break_even_index_eur_smc: float | None = None
    break_even_status: BreakEvenStatus | None = None
    one_off_fee_eur: float = 0.0
    conditional_discounts: list[Discount] = Field(default_factory=list)
    applied_discounts: list[AppliedDiscount] = Field(default_factory=list)
    breakdown: CostBreakdown
    #: Euro value of each regulated component counted (keys ``ccr``, ``cpr``,
    #: ``grad``, ``qvd_f``, ``qvd_v``); QT (06/07) adds 0 and isn't listed.
    regulated_components_eur: dict[str, float] = Field(default_factory=dict)
    #: Regulated components priced with a manual estimate (``["ccr"]``).
    estimated_components: list[str] = Field(default_factory=list)
    duration_months: int | None = None
    duration_open_ended: bool = False


class GasComparison(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    results: list[GasOfferResult]
    assumptions: GasAssumptions
    excluded: list[tuple[str, str]]


class DualPair(BaseModel):
    """An electricity offer + a gas offer and their combined cost."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    electricity: OfferResult
    gas: GasOfferResult
    #: Supplier shared by both parts (``None`` for ``best_combination``
    #: when the suppliers differ).
    supplier: str | None = None
    total_cost_eur: float
    rank: int = Field(ge=1)
    #: Total minus the ``best_combination`` total (negative when this pair
    #: is cheaper than the best separate combination).
    delta_vs_best_combination_eur: float


class DualComparison(BaseModel):
    """Result of :func:`bestbill.core.gas.compare_dual`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: Cheapest single-fuel electricity + cheapest single-fuel gas.
    best_combination: DualPair | None
    #: Same-supplier pairs of single-fuel offers, cheapest first.
    single_supplier: list[DualPair]
    #: Explicitly linked dual pairs, cheapest first.
    linked_dual: list[DualPair]
    electricity_assumptions: Assumptions
    gas_assumptions: GasAssumptions
    excluded_electricity: list[tuple[str, str]]
    excluded_gas: list[tuple[str, str]]
