"""Endpoints. Consumption data is handled in memory and never stored or
logged: no route logs request bodies or values derived from them.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from datetime import date
from functools import lru_cache
from importlib import resources
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
)

import bestbill
from bestbill import clock
from bestbill.api.catalog_source import CatalogProvider, CatalogSnapshot
from bestbill.api.schemas import (
    BestCombination,
    CatalogCounts,
    CatalogMeta,
    CatalogSource,
    CompareRequest,
    CompareResponse,
    ComuneOut,
    CountsByCommodity,
    DualCompareRequest,
    DualCompareResponse,
    ErrorResponse,
    GasCompareRequest,
    GasCompareResponse,
    GasManualParametersMeta,
    GasResultItem,
    Health,
    LinkedDualItem,
    OfferListItem,
    OfferPage,
    ResultItem,
    SampleGasHousehold,
    SampleHousehold,
    SingleSupplierItem,
    SingleSupplierPage,
    ValidationErrorResponse,
    parse_month,
)
from bestbill.api.settings import STALE_AFTER_DAYS
from bestbill.arera import policy
from bestbill.core.calculator import compare
from bestbill.core.gas import compare_dual, compare_gas
from bestbill.core.gas_models import (
    GasConsumptionProfile,
    GasMonthlyConsumption,
    GasOfferResult,
)
from bestbill.core.models import (
    Commodity,
    ConsumptionProfile,
    Offer,
    OfferResult,
    OfferSource,
    PriceType,
)
from bestbill.geo import get_comune, search_comuni

router = APIRouter(prefix="/api")

NOT_LOADED = "Il catalogo delle offerte non è ancora disponibile. Riprova tra poco."
GAS_UNAVAILABLE = "Offerte gas non disponibili nel catalogo."
GAS_UNAVAILABLE_RESPONSES: dict[int | str, dict[str, Any]] = {
    503: {
        "model": ErrorResponse,
        "description": "Catalogue not loaded yet, or it has no gas offers.",
    }
}
NOT_LOADED_RESPONSES: dict[int | str, dict[str, Any]] = {
    503: {"model": ErrorResponse, "description": "Catalogue not loaded yet."}
}


def get_provider(request: Request) -> CatalogProvider:
    provider: CatalogProvider = request.app.state.provider
    return provider


def get_snapshot(
    provider: Annotated[CatalogProvider, Depends(get_provider)],
) -> CatalogSnapshot:
    snapshot = provider.snapshot
    if snapshot is None:
        raise HTTPException(status_code=503, detail=NOT_LOADED)
    return snapshot


Snapshot = Annotated[CatalogSnapshot, Depends(get_snapshot)]


def get_gas_snapshot(snap: Snapshot) -> CatalogSnapshot:
    if not snap.gas_loaded:
        raise HTTPException(status_code=503, detail=GAS_UNAVAILABLE)
    return snap


GasSnapshot = Annotated[CatalogSnapshot, Depends(get_gas_snapshot)]


def _field_error(field: str, message: str) -> HTTPException:
    return HTTPException(status_code=422, detail=[{"field": field, "message": message}])


@router.get("/health", response_model_exclude_unset=True)
def health(provider: Annotated[CatalogProvider, Depends(get_provider)]) -> Health:
    # ``gas_loaded`` is only set (so only serialised) with a loaded catalogue:
    # the not-loaded response stays exactly as before gas support.
    snap = provider.snapshot
    out = Health(
        status="ok",
        version=bestbill.__version__,
        catalog_loaded=snap is not None,
        snapshot_date=snap.snapshot_date if snap else None,
        catalog_age_days=snap.age_days() if snap else None,
    )
    if snap is not None:
        out.gas_loaded = snap.gas_loaded
    return out


@router.head("/health", include_in_schema=False)
def health_head() -> Response:
    """Liveness for uptime checkers and platforms that probe with HEAD."""
    return Response(status_code=200)


@router.get("/catalog/meta", responses=NOT_LOADED_RESPONSES)
def catalog_meta(snap: Snapshot) -> CatalogMeta:
    manifest = snap.manifest
    sources = [
        CatalogSource.model_validate(s)
        for s in manifest.get("sources", [])
        if isinstance(s, dict)
    ]
    age = snap.age_days()
    manual: GasManualParametersMeta | None = None
    if snap.gas_manual is not None:
        as_of: date | None = snap.gas_manual["as_of"]
        manual = GasManualParametersMeta(
            ccr_eur_smc=snap.gas_manual["ccr_eur_smc"],
            as_of=as_of,
            stale=as_of is not None
            and (clock.today() - as_of).days > policy.GAS_MANUAL_MAX_AGE_DAYS,
        )
    electricity_counts = CatalogCounts.model_validate(snap.stats)
    return CatalogMeta(
        snapshot_date=snap.snapshot_date,
        age_days=age,
        stale=age > STALE_AFTER_DAYS,
        counts=electricity_counts,
        counts_by_commodity=CountsByCommodity(
            electricity=electricity_counts,
            gas=CatalogCounts.model_validate(
                snap.gas_stats
                or {
                    "included": 0,
                    "included_by_source": {},
                    "excluded": 0,
                    "excluded_by_reason": {},
                }
            ),
        ),
        dual_pairs=snap.dual_pairs,
        gas_manual_parameters=manual,
        sources=sources,
        licence=manifest.get("licence"),
        attribution=snap.attribution,
    )


@router.get(
    "/offers", responses=NOT_LOADED_RESPONSES, response_model_exclude_unset=True
)
def list_offers(
    snap: Snapshot,
    commodity: Commodity | None = None,
    price_type: PriceType | None = None,
    source: OfferSource | None = None,
    supplier: Annotated[str | None, Query(max_length=100)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OfferPage:
    """``commodity`` (electricity | gas) selects the offer pool (default
    electricity). Only when it is given explicitly do items also carry
    ``commodity``, ``single_fuel`` and ``dual_partner_ids``; without it the
    response is exactly the pre-gas one.
    """
    if commodity is Commodity.GAS:
        if not snap.gas_loaded:
            raise HTTPException(status_code=503, detail=GAS_UNAVAILABLE)
        pool: tuple[Offer, ...] = snap.gas_offers
    else:
        pool = snap.offers
    supplier_q = supplier.casefold() if supplier else None
    name_q = q.casefold() if q else None
    matching = [
        o
        for o in pool
        if (price_type is None or o.price_type is price_type)
        and (source is None or o.source is source)
        and (supplier_q is None or supplier_q in o.supplier.casefold())
        and (name_q is None or name_q in o.name.casefold())
    ]
    matching.sort(key=lambda o: (o.supplier.casefold(), o.name.casefold(), o.id))
    page = matching[offset : offset + limit]

    def extra(o: Offer) -> dict[str, Any]:
        if commodity is None:
            return {}
        return {
            "commodity": o.commodity,
            "single_fuel": o.single_fuel,
            "dual_partner_ids": o.dual_partner_ids,
        }

    return OfferPage(
        total=len(matching),
        limit=limit,
        offset=offset,
        items=[
            OfferListItem(
                id=o.id,
                supplier=o.supplier,
                name=o.name,
                url=o.url,
                price_type=o.price_type,
                band_structure=o.band_structure,
                source=o.source,
                valid_to=o.valid_to,
                duration_months=o.duration_months,
                duration_open_ended=o.duration_open_ended,
                **extra(o),
            )
            for o in page
        ],
    )


@router.get("/comuni")
def comuni(
    q: Annotated[str, Query(min_length=2, max_length=60)],
) -> list[ComuneOut]:
    return [
        ComuneOut(
            codice=c.codice_comune,
            nome=c.nome,
            sigla_provincia=c.sigla_provincia,
            regione=c.nome_regione,
        )
        for c in search_comuni(q, limit=20)
    ]


def _month_str(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


@lru_cache(maxsize=1)
def _load_sample() -> SampleHousehold:
    raw = resources.files("bestbill").joinpath("data/sample.json").read_text("utf-8")
    return SampleHousehold.model_validate_json(raw)


@lru_cache(maxsize=1)
def _load_sample_gas() -> SampleGasHousehold:
    raw = (
        resources.files("bestbill").joinpath("data/sample_gas.json").read_text("utf-8")
    )
    return SampleGasHousehold.model_validate_json(raw)


@router.get("/sample")
def sample(
    commodity: Commodity = Commodity.ELECTRICITY,
) -> SampleHousehold | SampleGasHousehold:
    """Synthetic household. ``commodity=gas`` returns ``months[].smc`` (Smc)
    instead of ``months[].kwh``; both samples cover the same months."""
    if commodity is Commodity.GAS:
        return _load_sample_gas()
    return _load_sample()


def _fold(text: str) -> str:
    """Case- and accent-insensitive form for substring search."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _result_item(r: OfferResult, offer: Offer) -> ResultItem:
    return ResultItem(
        **r.model_dump(),
        supplier_vat=offer.supplier_vat,
        supplier_name_source=offer.supplier_name_source,
        url=offer.url,
        source=offer.source,
        band_structure=offer.band_structure,
        valid_from=offer.valid_from,
        valid_to=offer.valid_to,
    )


def _gas_item(r: GasOfferResult, offer: Offer) -> GasResultItem:
    return GasResultItem(
        **r.model_dump(),
        supplier_vat=offer.supplier_vat,
        supplier_name_source=offer.supplier_name_source,
        url=offer.url,
        source=offer.source,
        valid_from=offer.valid_from,
        valid_to=offer.valid_to,
    )


def _gas_profile(consumption: list[Any]) -> GasConsumptionProfile:
    return GasConsumptionProfile(
        months=[
            GasMonthlyConsumption(month=parse_month(m.month), smc=m.smc)
            for m in consumption
        ]
    )


@router.post(
    "/compare",
    responses={
        **NOT_LOADED_RESPONSES,
        413: {"model": ErrorResponse, "description": "Body over 64 KB."},
        422: {"model": ValidationErrorResponse},
    },
)
def compare_offers(body: CompareRequest, snap: Snapshot) -> CompareResponse:
    """Backtest ("perfect foresight"): what today's offers would have cost on
    your last 12 months of consumption and PUN. Commodity/retailer cost only,
    before VAT. Not a forecast.
    """
    if body.istat_comune is not None and get_comune(body.istat_comune) is None:
        raise _field_error("istat_comune", "Codice comune ISTAT sconosciuto.")

    profile = ConsumptionProfile(months=[m.to_core() for m in body.consumption])
    comparison = compare(
        list(snap.offers),
        profile,
        snap.pun,
        scenario=body.scenario,
        residency=body.residency,
        istat_comune=body.istat_comune,
        committed_power_kw=body.committed_power_kw,
    )
    by_id = {o.id: o for o in snap.offers}
    matching = [
        r
        for r in comparison.results
        if (body.filters.price_type is None or r.price_type is body.filters.price_type)
        and (
            body.filters.source is None
            or by_id[r.offer_id].source.value == body.filters.source
        )
        and by_id[r.offer_id].duration_within(
            body.filters.min_duration_months, body.filters.max_duration_months
        )
    ]
    best_cost = matching[0].cost_eur if matching else 0.0
    matching = [
        r.model_copy(update={"rank": rank, "delta_vs_best_eur": r.cost_eur - best_cost})
        for rank, r in enumerate(matching, start=1)
    ]
    hits = matching
    search_matching: int | None = None
    if body.search is not None:
        needle = _fold(body.search)
        hits = [
            r
            for r in matching
            if needle in _fold(r.supplier) or needle in _fold(r.name)
        ]
        search_matching = len(hits)
    items = [
        _result_item(r, by_id[r.offer_id])
        for r in hits[body.offset : body.offset + body.top_n]
    ]
    reasons = Counter(reason for _, reason in comparison.excluded)
    return CompareResponse(
        snapshot_date=snap.snapshot_date,
        assumptions=comparison.assumptions,
        total_eligible=len(comparison.results),
        total_matching=len(matching),
        search_matching=search_matching,
        offset=body.offset,
        results=items,
        excluded_count=len(comparison.excluded),
        excluded_by_reason=dict(reasons),
    )


@router.post(
    "/compare/gas",
    responses={
        **GAS_UNAVAILABLE_RESPONSES,
        413: {"model": ErrorResponse, "description": "Body over 64 KB."},
        422: {"model": ValidationErrorResponse},
    },
)
def compare_gas_offers(
    body: GasCompareRequest, snap: GasSnapshot
) -> GasCompareResponse:
    """Gas backtest: what today's gas offers would have cost on your last 12
    months of Smc and the PSV/Psbil series. Gas sales cost only (energy,
    commercial fee, regulated components the offer declares), before VAT.
    Same ranking/filter/search/pagination semantics as `/api/compare`.
    """
    if body.istat_comune is not None and get_comune(body.istat_comune) is None:
        raise _field_error("istat_comune", "Codice comune ISTAT sconosciuto.")

    comparison = compare_gas(
        list(snap.gas_offers),
        _gas_profile(body.consumption),
        snap.gas_indices,
        snap.gas_params,
        scenario=body.scenario,
        residency=body.residency,
        istat_comune=body.istat_comune,
    )
    by_id = {o.id: o for o in snap.gas_offers}
    matching = [
        r
        for r in comparison.results
        if (body.filters.price_type is None or r.price_type is body.filters.price_type)
        and (
            body.filters.source is None
            or by_id[r.offer_id].source.value == body.filters.source
        )
        and by_id[r.offer_id].duration_within(
            body.filters.min_duration_months, body.filters.max_duration_months
        )
    ]
    best_cost = matching[0].cost_eur if matching else 0.0
    matching = [
        r.model_copy(update={"rank": rank, "delta_vs_best_eur": r.cost_eur - best_cost})
        for rank, r in enumerate(matching, start=1)
    ]
    hits = matching
    search_matching: int | None = None
    if body.search is not None:
        needle = _fold(body.search)
        hits = [
            r
            for r in matching
            if needle in _fold(r.supplier) or needle in _fold(r.name)
        ]
        search_matching = len(hits)
    items = [
        _gas_item(r, by_id[r.offer_id])
        for r in hits[body.offset : body.offset + body.top_n]
    ]
    reasons = Counter(reason for _, reason in comparison.excluded)
    return GasCompareResponse(
        snapshot_date=snap.snapshot_date,
        assumptions=comparison.assumptions,
        total_eligible=len(comparison.results),
        total_matching=len(matching),
        search_matching=search_matching,
        offset=body.offset,
        results=items,
        excluded_count=len(comparison.excluded),
        excluded_by_reason=dict(reasons),
    )


@router.post(
    "/compare/dual",
    responses={
        **GAS_UNAVAILABLE_RESPONSES,
        413: {"model": ErrorResponse, "description": "Body over 64 KB."},
        422: {"model": ValidationErrorResponse},
    },
)
def compare_dual_offers(
    body: DualCompareRequest, snap: GasSnapshot
) -> DualCompareResponse:
    """Electricity + gas together (backtest, commodity cost before VAT).

    - `best_combination`: cheapest single-fuel electricity + cheapest
      single-fuel gas offer, suppliers may differ.
    - `single_supplier`: per supplier with both, its cheapest of each
      (paginated with `top_n`/`offset`; `search` filters by supplier name,
      ranks unchanged).
    - `linked_dual`: explicitly linked dual-fuel pairs (up to `top_n`).
    """
    if body.istat_comune is not None and get_comune(body.istat_comune) is None:
        raise _field_error("istat_comune", "Codice comune ISTAT sconosciuto.")

    result = compare_dual(
        [*snap.offers, *snap.gas_offers],
        ConsumptionProfile(months=[m.to_core() for m in body.electricity.consumption]),
        _gas_profile(body.gas.consumption),
        snap.pun,
        snap.gas_indices,
        snap.gas_params,
        electricity_scenario=body.scenario_electricity,
        gas_scenario=body.scenario_gas,
        residency=body.residency,
        istat_comune=body.istat_comune,
        committed_power_kw=body.electricity.committed_power_kw,
    )
    by_id: dict[str, Offer] = {o.id: o for o in (*snap.offers, *snap.gas_offers)}

    def parts(pair: Any) -> dict[str, Any]:
        return {
            "electricity": _result_item(
                pair.electricity, by_id[pair.electricity.offer_id]
            ),
            "gas": _gas_item(pair.gas, by_id[pair.gas.offer_id]),
            "total_eur": pair.total_cost_eur,
        }

    best = result.best_combination
    best_combination = BestCombination(**parts(best)) if best is not None else None

    suppliers = result.single_supplier
    hits = suppliers
    search_matching: int | None = None
    if body.search is not None:
        needle = _fold(body.search)
        hits = [p for p in suppliers if needle in _fold(p.supplier or "")]
        search_matching = len(hits)
    single = [
        SingleSupplierItem(
            rank=p.rank,
            supplier=p.supplier or p.electricity.supplier,
            supplier_vat=by_id[p.electricity.offer_id].supplier_vat,
            delta_vs_best_combination_eur=p.delta_vs_best_combination_eur,
            **parts(p),
        )
        for p in hits[body.offset : body.offset + body.top_n]
    ]
    linked = [
        LinkedDualItem(
            rank=p.rank,
            delta_vs_best_combination_eur=p.delta_vs_best_combination_eur,
            **parts(p),
        )
        for p in result.linked_dual[: body.top_n]
    ]
    return DualCompareResponse(
        snapshot_date=snap.snapshot_date,
        assumptions_electricity=result.electricity_assumptions,
        assumptions_gas=result.gas_assumptions,
        best_combination=best_combination,
        single_supplier=SingleSupplierPage(
            total=len(suppliers),
            search_matching=search_matching,
            offset=body.offset,
            results=single,
        ),
        linked_dual=linked,
    )
