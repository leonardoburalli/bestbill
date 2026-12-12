"""Build ``catalog.sqlite`` + ``manifest.json`` from the ARERA source files."""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from bestbill import clock
from bestbill.arera import policy
from bestbill.arera.gas_manual import (
    GasManualParameters,
    load_gas_manual_parameters,
)
from bestbill.arera.indices import parse_gas_indices_file, parse_indices_file
from bestbill.arera.mlibero import Excluded as MliberoExcluded
from bestbill.arera.mlibero import iter_mlibero_offers
from bestbill.arera.operators import (
    RICERCA_OPERATORI_URL,
    parse_operators_file,
    write_operators_csv,
)
from bestbill.arera.parameters import (
    Parameters,
    gas_regulated_parameters,
    parse_parameters_file,
)
from bestbill.arera.placet import Excluded as PlacetExcluded
from bestbill.arera.placet import parse_placet_file, parse_placet_gas_file
from bestbill.core.bands import DEFAULT_HOUSEHOLD_SPLIT
from bestbill.core.calculator import estimate_annual_cost
from bestbill.core.models import (
    Band,
    Commodity,
    ConsumptionProfile,
    DiscountUnit,
    MonthlyConsumption,
    Offer,
    OfferSource,
    PunSeries,
)

log = logging.getLogger(__name__)

SCHEMA_VERSION = 4

#: Licence of the published catalogue: it combines the ARERA operators list
#: (CC BY-SA 4.0) with the Portale Offerte offers/parameters (CC BY 4.0),
#: so the more restrictive share-alike licence applies to the whole
#: derived catalogue (see PROVENANCE.md).
CATALOGUE_LICENCE = "CC-BY-SA-4.0"

ATTRIBUTION = (
    "Elenco venditori: ARERA – Ricerca operatori (www.arera.it), licenza "
    "CC BY-SA 4.0. Offerte e parametri: Portale Offerte "
    "(www.ilportaleofferte.it), gestito da Acquirente Unico S.p.A. su "
    "disposizioni di ARERA, licenza CC BY 4.0. Catalogo BestBill derivato: "
    "CC BY-SA 4.0."
)

#: Sources listed in the manifest's ``sources`` block (name, url, licence).
_PORTALE_OFFERTE_URL = "https://www.ilportaleofferte.it"

_SCHEMA_SQL = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE offers (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    price_type TEXT NOT NULL,
    supplier TEXT NOT NULL,
    band_structure TEXT NOT NULL,
    customer TEXT NOT NULL,
    residency TEXT NOT NULL,
    has_geo INTEGER NOT NULL,
    data TEXT NOT NULL,
    commodity TEXT NOT NULL DEFAULT 'electricity'
);
CREATE INDEX idx_offers_commodity ON offers(commodity);

CREATE TABLE offer_geo (
    offer_id TEXT NOT NULL REFERENCES offers(id),
    level TEXT NOT NULL,
    code TEXT NOT NULL
);
CREATE INDEX idx_offer_geo_offer_id ON offer_geo(offer_id);
CREATE INDEX idx_offer_geo_level_code ON offer_geo(level, code);

CREATE TABLE pun (
    month TEXT PRIMARY KEY,
    value REAL NOT NULL
);

-- Monthly index series other than PUN (gas: name 'psv' / 'psbil', €/Smc).
CREATE TABLE indices (
    month TEXT NOT NULL,
    name TEXT NOT NULL,
    value REAL NOT NULL,
    PRIMARY KEY (name, month)
);

CREATE TABLE excluded (
    offer_id TEXT NOT NULL,
    source TEXT NOT NULL,
    reason TEXT NOT NULL,
    commodity TEXT NOT NULL DEFAULT 'electricity'
);

CREATE TABLE parameters (
    source TEXT NOT NULL,
    nome_parametro TEXT NOT NULL,
    valore REAL NOT NULL,
    descrizione TEXT NOT NULL,
    PRIMARY KEY (source, nome_parametro)
);
"""


@dataclass(frozen=True)
class BuildResult:
    sqlite_path: Path
    manifest_path: Path
    manifest: dict[str, Any]
    operators_csv_path: Path | None = None
    #: Local-only audit list of fixed-euro discounts (never published).
    discount_review_path: Path | None = None
    discount_review_count: int = 0


DISCOUNT_REVIEW_FILENAME = "discount-review.csv"
_DISCOUNT_REVIEW_COLUMNS = [
    "offer_id",
    "name",
    "supplier",
    "discount_name",
    "unit",
    "declared_amount_eur",
    "first_12_months_amount_eur",
    "instalment_months",
    "instalment_amount_eur",
    "instalment_every_months",
    "duration_months",
    "text",
]


def discount_review_rows(offers: list[Offer]) -> list[dict[str, Any]]:
    """Unconditional fixed-euro discounts on offers longer than 12 months or
    with instalment info, with the amount the estimate actually credits."""
    rows: list[dict[str, Any]] = []
    for offer in offers:
        long_offer = offer.duration_months is not None and offer.duration_months > 12
        for d in offer.discounts:
            if d.conditional or d.unit not in (
                DiscountUnit.EUR_YEAR,
                DiscountUnit.EUR_ONE_OFF,
            ):
                continue
            if not (long_offer or d.instalment_months is not None):
                continue
            priced = policy.discount_is_priced(d.validity, d.conditional)
            rows.append(
                {
                    "offer_id": offer.id,
                    "name": offer.name,
                    "supplier": offer.supplier,
                    "discount_name": d.name,
                    "unit": d.unit.value,
                    "declared_amount_eur": round(d.amount, 2),
                    "first_12_months_amount_eur": round(
                        policy.instalments_value_in_first_12_months(d) if priced else 0,
                        2,
                    ),
                    "instalment_months": d.instalment_months,
                    "instalment_amount_eur": d.instalment_amount_eur,
                    "instalment_every_months": (
                        d.instalment_every_months
                        if d.instalment_months is not None
                        else None
                    ),
                    "duration_months": offer.duration_months,
                    "text": " ".join(d.description.split())[:200],
                }
            )
    return rows


def write_discount_review(offers: list[Offer], path: Path) -> int:
    rows = discount_review_rows(offers)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_DISCOUNT_REVIEW_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def _reference_profile(pun: PunSeries) -> tuple[ConsumptionProfile, PunSeries]:
    """The ARERA reference domestic customer (2,700 kWh/year, standard
    band split) over the last 12 published PUN months (or a fixed
    12-month synthetic window if the series is shorter).
    """
    months_available = sorted(pun.values)
    if len(months_available) >= 12:
        months = months_available[-12:]
        reference_pun = PunSeries(values={m: pun.values[m] for m in months})
    else:
        months = [date(2024, m, 1) for m in range(1, 13)]
        reference_pun = pun

    monthly_kwh = policy.REFERENCE_CONSUMPTION_KWH / 12
    entries = [
        MonthlyConsumption(
            month=m,
            kwh=monthly_kwh,
            bands={
                Band.F1: monthly_kwh * DEFAULT_HOUSEHOLD_SPLIT[Band.F1],
                Band.F2: monthly_kwh * DEFAULT_HOUSEHOLD_SPLIT[Band.F2],
                Band.F3: monthly_kwh * DEFAULT_HOUSEHOLD_SPLIT[Band.F3],
            },
        )
        for m in months
    ]
    return ConsumptionProfile(months=entries), reference_pun


def _is_plausible(offer: Offer, profile: ConsumptionProfile, pun: PunSeries) -> bool:
    cost = estimate_annual_cost(
        offer, profile, pun, committed_power_kw=policy.REFERENCE_POWER_KW
    )
    if cost is None:
        return False
    return policy.PLAUSIBLE_MIN_EUR <= cost <= policy.PLAUSIBLE_MAX_EUR


def _dispatching_identity(params_ml: Parameters) -> dict[str, Any]:
    diff = policy.dispatching_identity_diff(params_ml)
    if diff is None:
        return {"available": False}
    ok = abs(diff) <= policy.DISPATCHING_IDENTITY_TOLERANCE
    return {"available": True, "diff": diff, "ok": ok}


def _gas_index_level(series: dict[str, PunSeries], name: str) -> float:
    """Mean of the last 12 published months of a gas index (€/Smc); 0 if the
    series is missing (the plausibility gate then judges the spread alone)."""
    values = series.get(name)
    if values is None or values.is_empty:
        return 0.0
    months = sorted(values.values)[-12:]
    return sum(values.values[m] for m in months) / len(months)


def _gas_is_plausible(offer: Offer, series: dict[str, PunSeries]) -> bool:
    mono = "mono"
    cost = policy.gas_estimated_cost_eur(
        price_type=offer.price_type,
        energy_price=offer.energy_price_eur_kwh.get(mono, 0.0),
        spread=offer.spread_eur_kwh.get(mono, 0.0),
        energy_tiers=offer.energy_price_tiers_eur_kwh.get(mono, []),
        spread_tiers=offer.spread_tiers_eur_kwh.get(mono, []),
        extras_eur_smc=offer.per_kwh_extras_eur,
        fixed_fee_eur_year=offer.fixed_fee_eur_year,
        one_off_eur=offer.one_off_fee_eur,
        index_eur_smc=_gas_index_level(series, offer.index),
    )
    return policy.GAS_PLAUSIBLE_MIN_EUR <= cost <= policy.GAS_PLAUSIBLE_MAX_EUR


def _link_dual(offers: list[Offer]) -> tuple[list[Offer], list[tuple[str, str]]]:
    """Resolve ``OffertaDual`` references against the imported offers.

    A reference is kept only if it points to an imported offer of the OTHER
    commodity, and recorded in both directions (a G→E-only reference also
    sets the electricity offer's partner). Returns the offers with
    ``dual_partner_ids`` rewritten (sorted) and the unique linked pairs.
    """
    by_id = {o.id: o for o in offers}
    links: dict[str, set[str]] = {}
    pairs: set[tuple[str, str]] = set()
    for offer in offers:
        for ref in offer.dual_partner_ids:
            partner = by_id.get(ref)
            if partner is None or partner.commodity is offer.commodity:
                continue
            links.setdefault(offer.id, set()).add(partner.id)
            links.setdefault(partner.id, set()).add(offer.id)
            pairs.add(tuple(sorted((offer.id, partner.id))))  # type: ignore[arg-type]
    linked = [
        o.model_copy(update={"dual_partner_ids": sorted(links.get(o.id, set()))})
        for o in offers
    ]
    return linked, sorted(pairs)


def build_catalog(
    placet_path: str | Path,
    mlibero_path: str | Path,
    indices_path: str | Path,
    params_ml_path: str | Path,
    params_e_path: str | Path,
    out_dir: str | Path,
    snapshot_date: date | None = None,
    operators_path: str | Path | None = None,
    *,
    placet_gas_path: str | Path | None = None,
    mlibero_gas_path: str | Path | None = None,
    params_gas_path: str | Path | None = None,
    params_ml_gas_path: str | Path | None = None,
    extra_mlibero_paths: Sequence[str | Path] = (),
    gas_manual: GasManualParameters | None = None,
) -> BuildResult:
    """Build the catalogue. Gas is optional but all-or-nothing:
    ``placet_gas_path``, ``mlibero_gas_path`` and ``params_gas_path`` must be
    given together (``params_ml_gas_path`` defaults to ``params_gas_path``;
    the two files are identical today). ``extra_mlibero_paths`` are further
    electricity mercato libero XMLs parsed like ``mlibero_path`` (used to
    supply the electricity side of dual-fuel pairs in tests).
    """
    gas_inputs = (placet_gas_path, mlibero_gas_path, params_gas_path)
    with_gas = all(p is not None for p in gas_inputs)
    if not with_gas and any(p is not None for p in gas_inputs):
        raise ValueError(
            "placet_gas_path, mlibero_gas_path and params_gas_path must be "
            "given together"
        )
    snapshot_date = snapshot_date if snapshot_date is not None else clock.today()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sqlite_path = out_dir / "catalog.sqlite"
    manifest_path = out_dir / "manifest.json"

    pun = parse_indices_file(str(indices_path))
    gas_series: dict[str, PunSeries] = (
        parse_gas_indices_file(str(indices_path)) if with_gas else {}
    )
    params_ml = parse_parameters_file(str(params_ml_path))
    params_e = parse_parameters_file(str(params_e_path))
    params_gas: Parameters | None = None
    params_ml_gas: Parameters | None = None
    if with_gas:
        assert params_gas_path is not None
        params_gas = parse_parameters_file(str(params_gas_path))
        params_ml_gas = (
            parse_parameters_file(str(params_ml_gas_path))
            if params_ml_gas_path is not None
            else params_gas
        )
    manual = (
        (gas_manual if gas_manual is not None else load_gas_manual_parameters())
        if with_gas
        else None
    )
    operators = (
        parse_operators_file(str(operators_path)) if operators_path is not None else {}
    )

    # Data minimisation / republishing (see PROVENANCE.md): we never
    # publish the raw ARERA zip/xlsx (addresses + customer contacts), only
    # this minimised name/VAT/website csv, written next to catalog.sqlite.
    operators_csv_path: Path | None = None
    if operators_path is not None:
        operators_csv_path = out_dir / "retailers.csv"
        write_operators_csv(operators, operators_csv_path)

    offers: list[Offer] = []
    #: (offer id, source, reason, commodity)
    excluded: list[tuple[str, str, str, str]] = []
    seen_ids: set[str] = set()
    electricity = Commodity.ELECTRICITY.value
    gas = Commodity.GAS.value

    def _add(offer: Offer) -> None:
        if offer.id in seen_ids:
            excluded.append(
                (
                    offer.id,
                    offer.source.value,
                    "cod_offerta duplicato",
                    offer.commodity.value,
                )
            )
            return
        seen_ids.add(offer.id)
        offers.append(offer)

    for placet_row in parse_placet_file(str(placet_path), params_e):
        if isinstance(placet_row, PlacetExcluded):
            excluded.append(
                (
                    placet_row.row_id,
                    OfferSource.PLACET.value,
                    placet_row.reason,
                    electricity,
                )
            )
        else:
            _add(placet_row)

    if with_gas:
        assert placet_gas_path is not None
        for gas_placet_row in parse_placet_gas_file(str(placet_gas_path)):
            if isinstance(gas_placet_row, PlacetExcluded):
                excluded.append(
                    (
                        gas_placet_row.row_id,
                        OfferSource.PLACET.value,
                        gas_placet_row.reason,
                        gas,
                    )
                )
            else:
                _add(gas_placet_row)

    # PLACET offers carry both denominazione and p_iva; use them as the
    # second-choice name source for mercato libero offers whose VAT isn't
    # in the ARERA operators export (see bestbill.arera.mlibero). The
    # electricity PLACET names win over the gas ones for the same VAT.
    placet_names: dict[str, str] = {}
    for offer in sorted(offers, key=lambda o: o.commodity is Commodity.GAS):
        if offer.source is OfferSource.PLACET and offer.supplier_vat:
            placet_names.setdefault(offer.supplier_vat, offer.supplier)

    for ml_path in (mlibero_path, *extra_mlibero_paths):
        for mlibero_row in iter_mlibero_offers(
            str(ml_path),
            params_ml,
            operators=operators,
            placet_names=placet_names,
            accept_dual=True,
        ):
            if isinstance(mlibero_row, MliberoExcluded):
                excluded.append(
                    (
                        mlibero_row.row_id,
                        OfferSource.MLIBERO.value,
                        mlibero_row.reason,
                        electricity,
                    )
                )
            else:
                _add(mlibero_row)

    if with_gas:
        assert mlibero_gas_path is not None and params_ml_gas is not None
        for mlibero_row in iter_mlibero_offers(
            str(mlibero_gas_path),
            params_ml_gas,
            operators=operators,
            placet_names=placet_names,
            commodity=Commodity.GAS,
            accept_dual=True,
        ):
            if isinstance(mlibero_row, MliberoExcluded):
                excluded.append(
                    (
                        mlibero_row.row_id,
                        OfferSource.MLIBERO.value,
                        mlibero_row.reason,
                        gas,
                    )
                )
            else:
                _add(mlibero_row)

    reference_profile, reference_pun = _reference_profile(pun)
    priced_offers: list[Offer] = []
    for offer in offers:
        plausible = (
            _gas_is_plausible(offer, gas_series)
            if offer.commodity is Commodity.GAS
            else _is_plausible(offer, reference_profile, reference_pun)
        )
        if plausible:
            priced_offers.append(offer)
        else:
            excluded.append(
                (
                    offer.id,
                    offer.source.value,
                    "prezzo non plausibile",
                    offer.commodity.value,
                )
            )

    # Dual fuel: resolve OffertaDual links among the imported offers, then
    # keep OFFERTA_SINGOLA=NO offers only if linked to a counterpart.
    linked_offers, dual_pairs = _link_dual(priced_offers)
    priced_offers = []
    for offer in linked_offers:
        if not offer.single_fuel and not offer.dual_partner_ids:
            excluded.append(
                (
                    offer.id,
                    offer.source.value,
                    policy.DUAL_UNLINKED_REASON,
                    offer.commodity.value,
                )
            )
        else:
            priced_offers.append(offer)

    if sqlite_path.exists():
        sqlite_path.unlink()
    conn = sqlite3.connect(sqlite_path)
    try:
        conn.executescript(_SCHEMA_SQL)
        for offer in priced_offers:
            conn.execute(
                "INSERT INTO offers "
                "(id, source, price_type, supplier, band_structure, customer, "
                "residency, has_geo, data, commodity) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    offer.id,
                    offer.source.value,
                    offer.price_type.value,
                    offer.supplier,
                    offer.band_structure.value,
                    offer.customer.value,
                    offer.residency.value,
                    1 if offer.geo is not None else 0,
                    offer.model_dump_json(),
                    offer.commodity.value,
                ),
            )
            if offer.geo is not None:
                for level, codes in (
                    ("regione", offer.geo.regioni),
                    ("provincia", offer.geo.province),
                    ("comune", offer.geo.comuni),
                ):
                    for code in codes:
                        conn.execute(
                            "INSERT INTO offer_geo (offer_id, level, code) "
                            "VALUES (?, ?, ?)",
                            (offer.id, level, code),
                        )
        for month, value in pun.values.items():
            conn.execute(
                "INSERT INTO pun (month, value) VALUES (?, ?)",
                (month.isoformat(), value),
            )
        for name, series in gas_series.items():
            for month, value in series.values.items():
                conn.execute(
                    "INSERT INTO indices (month, name, value) VALUES (?, ?, ?)",
                    (month.isoformat(), name, value),
                )
        for offer_id, source, reason, commodity in excluded:
            conn.execute(
                "INSERT INTO excluded (offer_id, source, reason, commodity) "
                "VALUES (?, ?, ?, ?)",
                (offer_id, source, reason, commodity),
            )
        parameter_sets: list[tuple[str, dict[str, float], dict[str, str]]] = [
            ("mlibero", params_ml.values, params_ml.descriptions),
            ("placet", params_e.values, params_e.descriptions),
        ]
        if params_gas is not None and params_ml_gas is not None:
            for source_name, gas_params in (
                ("gas_mlibero", params_ml_gas),
                ("gas_placet", params_gas),
            ):
                parameter_sets.append(
                    (
                        source_name,
                        gas_regulated_parameters(gas_params),
                        gas_params.descriptions,
                    )
                )
        if manual is not None:
            parameter_sets.append(
                (
                    "gas_manual",
                    {"ccr_eur_smc": manual.ccr_eur_smc},
                    {
                        "ccr_eur_smc": f"CCR €/Smc, {manual.source} "
                        f"(as of {manual.as_of.isoformat()})"
                    },
                )
            )
        for source_name, values, descriptions in parameter_sets:
            for name, value in values.items():
                conn.execute(
                    "INSERT INTO parameters "
                    "(source, nome_parametro, valore, descrizione) VALUES (?, ?, ?, ?)",
                    (source_name, name, value, descriptions.get(name, "")),
                )

        counts_by_reason: dict[str, int] = {}
        for _, _, reason, _ in excluded:
            counts_by_reason[reason] = counts_by_reason.get(reason, 0) + 1
        commodities = [electricity, gas] if with_gas else [electricity]
        counts_by_commodity: dict[str, dict[str, Any]] = {}
        for commodity in commodities:
            counts_by_commodity[commodity] = {
                "included": sum(
                    1 for o in priced_offers if o.commodity.value == commodity
                ),
                "excluded": sum(1 for *_, c in excluded if c == commodity),
                "excluded_by_reason": {},
                "by_source": {},
            }
            for _, _, reason, c in excluded:
                if c == commodity:
                    by_reason = counts_by_commodity[commodity]["excluded_by_reason"]
                    by_reason[reason] = by_reason.get(reason, 0) + 1
            for source in (OfferSource.PLACET.value, OfferSource.MLIBERO.value):
                counts_by_commodity[commodity]["by_source"][source] = {
                    "included": sum(
                        1
                        for o in priced_offers
                        if o.commodity.value == commodity and o.source.value == source
                    ),
                    "excluded": sum(
                        1 for _, s, _, c in excluded if s == source and c == commodity
                    ),
                }
        # ``by_source`` stays electricity-only (published manifests of the
        # previous schema); gas lives under ``by_commodity``.
        counts_by_source = counts_by_commodity[electricity]["by_source"]
        regulated_combos: dict[str, int] = {}
        for o in priced_offers:
            if o.commodity is Commodity.GAS and o.source is OfferSource.MLIBERO:
                key = "+".join(o.regulated_components) or "none"
                regulated_combos[key] = regulated_combos.get(key, 0) + 1

        supplier_name_groups: dict[str, set[str]] = {
            "arera": set(),
            "placet": set(),
            "domain": set(),
            "vat": set(),
        }
        for offer in priced_offers:
            name_source = offer.supplier_name_source
            if name_source is None:
                continue
            key = offer.supplier_vat or offer.supplier
            supplier_name_groups[name_source.value].add(key)
        supplier_names = {k: len(v) for k, v in supplier_name_groups.items()}

        meta_rows = {
            "schema_version": str(SCHEMA_VERSION),
            "snapshot_date": snapshot_date.isoformat(),
            "attribution": ATTRIBUTION,
        }
        for meta_key, meta_value in meta_rows.items():
            conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?)", (meta_key, meta_value)
            )
        conn.commit()
    finally:
        conn.close()

    sha256 = hashlib.sha256(sqlite_path.read_bytes()).hexdigest()
    dispatching_identity = _dispatching_identity(params_ml)
    warnings: list[str] = []
    if dispatching_identity.get("available") and not dispatching_identity.get("ok"):
        warnings.append(
            "dispatching identity check failed: |Cdisp + mean(cpty_mrkt_1..3) - "
            f"cdispd| = {abs(dispatching_identity['diff']):.6f} exceeds "
            f"{policy.DISPATCHING_IDENTITY_TOLERANCE:g}"
        )
    gas_manual_manifest: dict[str, Any] | None = None
    if manual is not None:
        gas_manual_manifest = {
            "ccr_eur_smc": manual.ccr_eur_smc,
            "source": manual.source,
            "as_of": manual.as_of.isoformat(),
            "age_days": manual.age_days(snapshot_date),
            "stale": manual.staleness_warning(snapshot_date) is not None,
        }
        stale_warning = manual.staleness_warning(snapshot_date)
        if stale_warning is not None:
            log.warning(stale_warning)
            warnings.append(stale_warning)
    portale = _PORTALE_OFFERTE_URL
    file_date = snapshot_date.isoformat()

    def _source(name: str) -> dict[str, Any]:
        return {
            "name": name,
            "url": portale,
            "licence": "CC-BY-4.0",
            "file_date": file_date,
        }

    sources = [
        {
            "name": "ARERA – Ricerca operatori",
            "url": RICERCA_OPERATORI_URL,
            "licence": "CC-BY-SA-4.0",
            "file_date": snapshot_date.isoformat() if operators_path else None,
            "file": (
                operators_csv_path.name if operators_csv_path is not None else None
            ),
        },
        _source("Portale Offerte – PLACET"),
        _source("Portale Offerte – Mercato libero"),
        _source("Portale Offerte – Indici storici (PUN)"),
        _source("Portale Offerte – Parametri mercato libero"),
        _source("Portale Offerte – Parametri PLACET"),
    ]
    if with_gas:
        sources += [
            _source("Portale Offerte – PLACET gas"),
            _source("Portale Offerte – Mercato libero gas"),
            _source("Portale Offerte – Indici storici (PSV, Psbil)"),
            _source("Portale Offerte – Parametri gas"),
        ]
    source_files: dict[str, Any] = {
        "placet": {"path": str(placet_path)},
        "mlibero": {"path": str(mlibero_path)},
        "indices": {"path": str(indices_path)},
        "parametri_mercato_libero": {"path": str(params_ml_path)},
        "parametri_placet": {"path": str(params_e_path)},
        "operators": (
            {"path": str(operators_path)} if operators_path is not None else None
        ),
    }
    if extra_mlibero_paths:
        source_files["mlibero_extra"] = [{"path": str(p)} for p in extra_mlibero_paths]
    if with_gas:
        source_files["placet_gas"] = {"path": str(placet_gas_path)}
        source_files["mlibero_gas"] = {"path": str(mlibero_gas_path)}
        source_files["parametri_gas"] = {"path": str(params_gas_path)}
        if params_ml_gas_path is not None:
            source_files["parametri_mercato_libero_gas"] = {
                "path": str(params_ml_gas_path)
            }
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "snapshot_date": snapshot_date.isoformat(),
        "source_files": source_files,
        "sqlite_sha256": sha256,
        "counts": {
            "total": len(priced_offers) + len(excluded),
            "included": len(priced_offers),
            "excluded": len(excluded),
            "excluded_by_reason": counts_by_reason,
            "by_source": counts_by_source,
            "by_commodity": counts_by_commodity,
        },
        "dual": {
            "pairs": len(dual_pairs),
            "linked_offers": sum(1 for o in priced_offers if o.dual_partner_ids),
            "single_fuel_false_included": sum(
                1 for o in priced_offers if not o.single_fuel
            ),
        },
        "gas_regulated_components": regulated_combos,
        "gas_manual_parameters": gas_manual_manifest,
        "supplier_names": supplier_names,
        "pun_months": len(pun.values),
        "index_months": {
            "pun": len(pun.values),
            **{name: len(series.values) for name, series in gas_series.items()},
        },
        "dispatching_identity": dispatching_identity,
        "warnings": warnings,
        "licence": CATALOGUE_LICENCE,
        "sources": sources,
        "attribution": ATTRIBUTION,
        "files": [
            path.name
            for path in (sqlite_path, manifest_path, operators_csv_path)
            if path is not None
        ],
    }
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    review_path = out_dir / DISCOUNT_REVIEW_FILENAME
    review_count = write_discount_review(priced_offers, review_path)

    return BuildResult(
        discount_review_path=review_path,
        discount_review_count=review_count,
        sqlite_path=sqlite_path,
        manifest_path=manifest_path,
        manifest=manifest,
        operators_csv_path=operators_csv_path,
    )
