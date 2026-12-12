"""Request/response models of the API (also the source of ``openapi.json``)."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from bestbill.core.gas_models import GasAssumptions
from bestbill.core.models import (
    AppliedDiscount,
    Assumptions,
    Band,
    BandStructure,
    BreakEvenStatus,
    CostBreakdown,
    Discount,
    Historical,
    IndexName,
    MonthlyConsumption,
    OfferSource,
    PriceType,
    Scenario,
    SupplierNameSource,
)
from bestbill.core.models import Commodity as Commodity

_MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"
MonthStr = Annotated[str, Field(pattern=_MONTH_PATTERN, examples=["2025-09"])]
Kwh = Annotated[float, Field(ge=0, le=100_000, allow_inf_nan=False)]
Smc = Annotated[float, Field(ge=0, le=100_000, allow_inf_nan=False)]

BAND_TOLERANCE_MESSAGE = (
    "La somma di F1, F2 e F3 deve coincidere con i kWh totali del mese "
    "(tolleranza 0,5%)."
)


def parse_month(value: str) -> date:
    year, month = value.split("-")
    return date(int(year), int(month), 1)


# -- health / meta -----------------------------------------------------------
class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    catalog_loaded: bool
    snapshot_date: date | None = None
    catalog_age_days: int | None = None
    gas_loaded: bool | None = Field(
        default=None,
        description="True when the loaded catalogue carries gas offers "
        "(schema 4+). Omitted while no catalogue is loaded.",
    )


class CatalogSource(BaseModel):
    name: str
    url: str | None = None
    licence: str | None = None
    file_date: date | None = None


class CatalogCounts(BaseModel):
    included: int
    included_by_source: dict[str, int]
    excluded: int
    excluded_by_reason: dict[str, int]


class CountsByCommodity(BaseModel):
    electricity: CatalogCounts
    gas: CatalogCounts


class GasManualParametersMeta(BaseModel):
    ccr_eur_smc: float = Field(
        description="CCR (EUR/Smc): a manually maintained estimate, not in "
        "the ARERA open data."
    )
    as_of: date | None = None
    stale: bool = Field(
        description="True when the manual value is older than 90 days "
        "(relative to today)."
    )


class CatalogMeta(BaseModel):
    snapshot_date: date
    age_days: int
    stale: bool = Field(description="True when the snapshot is older than 3 days.")
    counts: CatalogCounts = Field(
        description="Electricity counts (unchanged meaning); see "
        "counts_by_commodity for gas."
    )
    counts_by_commodity: CountsByCommodity
    dual_pairs: int = Field(
        default=0,
        description="Electricity+gas offer pairs explicitly linked as dual fuel.",
    )
    gas_manual_parameters: GasManualParametersMeta | None = Field(
        default=None, description="Null when the catalogue has no gas data."
    )
    sources: list[CatalogSource]
    licence: str | None = None
    attribution: str


# -- offers / comuni / sample ------------------------------------------------
class OfferListItem(BaseModel):
    id: str
    commodity: Commodity = Commodity.ELECTRICITY
    single_fuel: bool = Field(
        default=True,
        description="False for offers sold only together with the other commodity.",
    )
    dual_partner_ids: list[str] = Field(
        default_factory=list,
        description="Ids of the linked offers of the other commodity.",
    )
    supplier: str
    name: str
    url: str | None
    price_type: PriceType
    band_structure: BandStructure
    source: OfferSource
    valid_to: date | None
    duration_months: int | None = Field(
        default=None,
        description="Months the economic conditions are guaranteed; null when "
        "open-ended or unknown.",
    )
    duration_open_ended: bool = Field(
        default=False, description="True for offers with no fixed term."
    )


class OfferPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[OfferListItem]


class ComuneOut(BaseModel):
    codice: str = Field(description="6-digit ISTAT comune code.")
    nome: str
    sigla_provincia: str
    regione: str


class SampleMonth(BaseModel):
    """One month of consumption, in the same shape `/api/compare` accepts.

    No PUN: the API always prices variable offers with ARERA's monthly PUN
    from the catalogue, never a user-supplied one.
    """

    month: MonthStr
    kwh: float


class SampleHousehold(BaseModel):
    location: str
    description: str
    months: list[SampleMonth]


class SampleGasMonth(BaseModel):
    """One month of gas consumption, in the shape `/api/compare/gas` accepts."""

    month: MonthStr
    smc: float


class SampleGasHousehold(BaseModel):
    """Gas sample (`/api/sample?commodity=gas`); same months as the
    electricity sample, so a dual request can reuse both."""

    location: str
    description: str
    months: list[SampleGasMonth]


# -- compare -----------------------------------------------------------------
class MonthInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month: MonthStr
    kwh: Kwh
    f1: Kwh | None = None
    f2: Kwh | None = None
    f3: Kwh | None = None

    @model_validator(mode="after")
    def _bands_all_or_none(self) -> MonthInput:
        given = [b is not None for b in (self.f1, self.f2, self.f3)]
        if any(given) and not all(given):
            raise ValueError("Indica tutte e tre le fasce F1, F2 e F3, oppure nessuna.")
        return self

    @property
    def has_bands(self) -> bool:
        return self.f1 is not None

    def to_core(self) -> MonthlyConsumption:
        bands = None
        if self.f1 is not None and self.f2 is not None and self.f3 is not None:
            bands = {Band.F1: self.f1, Band.F2: self.f2, Band.F3: self.f3}
        try:
            return MonthlyConsumption(
                month=parse_month(self.month), kwh=self.kwh, bands=bands
            )
        except ValueError:
            raise ValueError(BAND_TOLERANCE_MESSAGE) from None


def _check_consecutive(months: list[date]) -> None:
    if len(set(months)) != len(months):
        raise ValueError("I mesi devono essere tutti diversi.")
    ordered = sorted(months)
    for a, b in zip(ordered, ordered[1:], strict=False):
        expected = (a.year + a.month // 12, a.month % 12 + 1)
        if (b.year, b.month) != expected:
            raise ValueError("Servono 12 mesi consecutivi, senza buchi.")


class CompareFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price_type: PriceType | None = None
    source: Literal["placet", "mlibero"] | None = None
    min_duration_months: int | None = Field(
        default=None,
        ge=1,
        le=120,
        description="Keep only offers whose economic conditions are guaranteed "
        "for at least this many months. Open-ended (indeterminata) and "
        "unknown-duration offers are EXCLUDED, since they do not guarantee "
        "the conditions for a fixed period.",
    )
    max_duration_months: int | None = Field(
        default=None,
        ge=1,
        le=120,
        description="Keep only offers whose economic conditions are guaranteed "
        "for at most this many months (combine with min_duration_months for an "
        "exact duration). Open-ended and unknown-duration offers are EXCLUDED.",
    )

    @model_validator(mode="after")
    def _check_duration_bounds(self) -> CompareFilters:
        lo, hi = self.min_duration_months, self.max_duration_months
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("La durata minima non può superare la durata massima.")
        return self


def _check_electricity_consumption(
    consumption: list[MonthInput],
) -> list[MonthInput]:
    _check_consecutive([parse_month(m.month) for m in consumption])
    if len({m.has_bands for m in consumption}) > 1:
        raise ValueError(
            "Le fasce F1/F2/F3 vanno indicate per tutti i mesi o per nessuno."
        )
    for m in consumption:
        m.to_core()
    return consumption


class CompareRequest(BaseModel):
    """12 consecutive months of household consumption. Processed in memory
    and never stored or logged.
    """

    model_config = ConfigDict(extra="forbid")

    consumption: list[MonthInput] = Field(min_length=12, max_length=12)
    residency: Literal["resident", "non_resident"] = "resident"
    istat_comune: str | None = Field(
        default=None,
        pattern=r"^\d{6}$",
        description="6-digit ISTAT comune code; needed to see area-restricted offers.",
    )
    committed_power_kw: float = Field(default=3.0, gt=0, le=30, allow_inf_nan=False)
    scenario: Scenario = Field(default_factory=Historical)
    filters: CompareFilters = Field(default_factory=CompareFilters)
    top_n: int = Field(default=50, ge=1, le=200)
    offset: int = Field(
        default=0, ge=0, description="Matching results to skip (pagination)."
    )
    search: str | None = Field(
        default=None,
        max_length=100,
        description="Case- and accent-insensitive substring match on supplier "
        "or offer name, applied after ranking and filters (ranks unchanged).",
    )

    @field_validator("search")
    @classmethod
    def _trim_search(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @field_validator("consumption")
    @classmethod
    def _check_consumption(cls, consumption: list[MonthInput]) -> list[MonthInput]:
        return _check_electricity_consumption(consumption)


class ResultItem(BaseModel):
    """One ranked offer. ``cost_eur`` is the commodity/retailer cost only,
    before VAT (see ``assumptions.cost_label``); ``rank`` and
    ``delta_vs_best_eur`` are within the filtered list (never changed by
    ``search``).
    """

    offer_id: str
    rank: int
    supplier: str
    name: str
    supplier_vat: str | None
    supplier_name_source: SupplierNameSource | None
    url: str | None
    source: OfferSource
    price_type: PriceType
    band_structure: BandStructure
    valid_from: date | None
    valid_to: date | None
    cost_eur: float
    delta_vs_best_eur: float
    eur_per_kwh_effective: float
    energy_price_eur_kwh: float = Field(
        description="Advertised unit energy price (EUR/kWh, ex VAT): weighted "
        "listed price (fixed) or spread over PUN (pun_spread); excludes "
        "discounts, fixed fees, extras, dispatching, power fee and losses."
    )
    energy_price_kind: Literal["fixed", "pun_spread"]
    energy_price_after_discounts_eur_kwh: float = Field(
        description="energy_price_eur_kwh after unconditional percent and "
        "EUR/kWh energy discounts (variable offers: spread only). Fixed "
        "EUR/year, one-off and conditional discounts are not included."
    )
    energy_discount_pct: float | None = Field(
        description="(1 - after/listed) x 100, 1 decimal; null when no "
        "discount applies."
    )
    breakdown: CostBreakdown
    break_even_pun_eur_kwh: float | None
    break_even_status: BreakEvenStatus | None
    one_off_fee_eur: float
    conditional_discounts: list[Discount]
    applied_discounts: list[AppliedDiscount] = Field(
        default_factory=list,
        description="Unconditional discounts counted in breakdown.discounts "
        "(amount_in_estimate_eur > 0); the amounts sum to it. Bonuses paid in "
        "instalments only count the instalments falling in the first 12 months.",
    )
    duration_months: int | None = Field(
        default=None,
        description="Months the economic conditions are guaranteed; null when "
        "open-ended or unknown.",
    )
    duration_open_ended: bool = Field(
        default=False, description="True for offers with no fixed term."
    )


class CompareResponse(BaseModel):
    snapshot_date: date
    assumptions: Assumptions
    total_eligible: int = Field(description="Offers eligible for this household.")
    total_matching: int = Field(
        description="Eligible offers matching the filters (ignores search)."
    )
    search_matching: int | None = Field(
        default=None,
        description="Filtered offers matching `search`; null without search.",
    )
    offset: int = 0
    results: list[ResultItem]
    excluded_count: int
    excluded_by_reason: dict[str, int]


class ErrorDetail(BaseModel):
    field: str
    message: str


class ValidationErrorResponse(BaseModel):
    detail: list[ErrorDetail]


class ErrorResponse(BaseModel):
    detail: str


# -- gas ---------------------------------------------------------------------
class GasMonthInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month: MonthStr
    smc: Smc = Field(description="Standard cubic metres (Smc) in the month.")


def _check_gas_consumption(consumption: list[GasMonthInput]) -> list[GasMonthInput]:
    _check_consecutive([parse_month(m.month) for m in consumption])
    return consumption


class GasCompareRequest(BaseModel):
    """12 consecutive months of household gas consumption (Smc). Processed in
    memory and never stored or logged. Same semantics as `CompareRequest`.
    """

    model_config = ConfigDict(extra="forbid")

    consumption: list[GasMonthInput] = Field(min_length=12, max_length=12)
    residency: Literal["resident", "non_resident"] = "resident"
    istat_comune: str | None = Field(
        default=None,
        pattern=r"^\d{6}$",
        description="6-digit ISTAT comune code; needed to see area-restricted offers.",
    )
    scenario: Scenario = Field(
        default_factory=Historical,
        description="Applies to the PSV/Psbil series (EUR/Smc); `flat.value` "
        "is a EUR/Smc level.",
    )
    filters: CompareFilters = Field(default_factory=CompareFilters)
    top_n: int = Field(default=50, ge=1, le=200)
    offset: int = Field(
        default=0, ge=0, description="Matching results to skip (pagination)."
    )
    search: str | None = Field(
        default=None,
        max_length=100,
        description="Case- and accent-insensitive substring match on supplier "
        "or offer name, applied after ranking and filters (ranks unchanged).",
    )

    @field_validator("search")
    @classmethod
    def _trim_search(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @field_validator("consumption")
    @classmethod
    def _check_consumption(
        cls, consumption: list[GasMonthInput]
    ) -> list[GasMonthInput]:
        return _check_gas_consumption(consumption)


class GasResultItem(BaseModel):
    """One ranked gas offer. ``cost_eur`` is the gas sales cost only, before
    VAT (see ``assumptions.cost_label``); ``rank`` and ``delta_vs_best_eur``
    are within the filtered list (never changed by ``search``). The CCV
    (commercial fee) is in ``breakdown.fixed_fees``; regulated components
    the offer declares are in ``breakdown.dispatching`` /
    ``regulated_components_eur``.
    """

    commodity: Literal["gas"] = "gas"
    offer_id: str
    rank: int
    supplier: str
    name: str
    supplier_vat: str | None
    supplier_name_source: SupplierNameSource | None
    url: str | None
    source: OfferSource
    price_type: PriceType
    valid_from: date | None
    valid_to: date | None
    cost_eur: float
    delta_vs_best_eur: float
    eur_per_smc_effective: float
    energy_price_eur_smc: float = Field(
        description="Advertised unit price (EUR/Smc, ex VAT): listed price "
        "(fixed) or spread over the index (index_spread)."
    )
    energy_price_kind: Literal["fixed", "index_spread"]
    index: IndexName | None = Field(
        default=None, description="psv or psbil for variable offers."
    )
    energy_price_after_discounts_eur_smc: float
    energy_discount_pct: float | None = None
    breakdown: CostBreakdown
    break_even_index_eur_smc: float | None = None
    break_even_status: BreakEvenStatus | None = None
    one_off_fee_eur: float = 0.0
    conditional_discounts: list[Discount] = Field(default_factory=list)
    applied_discounts: list[AppliedDiscount] = Field(default_factory=list)
    regulated_components_eur: dict[str, float] = Field(default_factory=dict)
    estimated_components: list[str] = Field(
        default_factory=list,
        description="Regulated components priced with a manual estimate "
        '(today: ["ccr"]).',
    )
    duration_months: int | None = None
    duration_open_ended: bool = False


class GasCompareResponse(BaseModel):
    snapshot_date: date
    assumptions: GasAssumptions
    total_eligible: int = Field(description="Offers eligible for this household.")
    total_matching: int = Field(
        description="Eligible offers matching the filters (ignores search)."
    )
    search_matching: int | None = None
    offset: int = 0
    results: list[GasResultItem]
    excluded_count: int
    excluded_by_reason: dict[str, int]


# -- dual --------------------------------------------------------------------
class DualElectricityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consumption: list[MonthInput] = Field(min_length=12, max_length=12)
    committed_power_kw: float = Field(default=3.0, gt=0, le=30, allow_inf_nan=False)

    @field_validator("consumption")
    @classmethod
    def _check_consumption(cls, consumption: list[MonthInput]) -> list[MonthInput]:
        return _check_electricity_consumption(consumption)


class DualGasInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consumption: list[GasMonthInput] = Field(min_length=12, max_length=12)

    @field_validator("consumption")
    @classmethod
    def _check_consumption(
        cls, consumption: list[GasMonthInput]
    ) -> list[GasMonthInput]:
        return _check_gas_consumption(consumption)


class DualCompareRequest(BaseModel):
    """Electricity + gas together. Residency and comune are shared."""

    model_config = ConfigDict(extra="forbid")

    electricity: DualElectricityInput
    gas: DualGasInput
    residency: Literal["resident", "non_resident"] = "resident"
    istat_comune: str | None = Field(
        default=None,
        pattern=r"^\d{6}$",
        description="6-digit ISTAT comune code, shared by both commodities.",
    )
    scenario_electricity: Scenario = Field(default_factory=Historical)
    scenario_gas: Scenario = Field(default_factory=Historical)
    top_n: int = Field(
        default=50,
        ge=1,
        le=200,
        description="Max rows of `single_supplier` and of `linked_dual`.",
    )
    offset: int = Field(
        default=0, ge=0, description="`single_supplier` rows to skip (pagination)."
    )
    search: str | None = Field(
        default=None,
        max_length=100,
        description="Case- and accent-insensitive substring match on the "
        "supplier name, applied to `single_supplier` only (ranks unchanged).",
    )

    @field_validator("search")
    @classmethod
    def _trim_search(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class BestCombination(BaseModel):
    """Cheapest single-fuel electricity offer + cheapest single-fuel gas
    offer (suppliers may differ)."""

    electricity: ResultItem
    gas: GasResultItem
    total_eur: float


class SingleSupplierItem(BaseModel):
    """A supplier's cheapest electricity + cheapest gas single-fuel offers."""

    rank: int
    supplier: str
    supplier_vat: str | None
    electricity: ResultItem
    gas: GasResultItem
    total_eur: float
    delta_vs_best_combination_eur: float


class SingleSupplierPage(BaseModel):
    total: int = Field(description="Suppliers with both commodities (ignores search).")
    search_matching: int | None = None
    offset: int = 0
    results: list[SingleSupplierItem]


class LinkedDualItem(BaseModel):
    """An explicitly linked dual-fuel electricity+gas pair."""

    rank: int
    electricity: ResultItem
    gas: GasResultItem
    total_eur: float
    delta_vs_best_combination_eur: float


class DualCompareResponse(BaseModel):
    snapshot_date: date
    assumptions_electricity: Assumptions
    assumptions_gas: GasAssumptions
    best_combination: BestCombination | None
    single_supplier: SingleSupplierPage
    linked_dual: list[LinkedDualItem]
