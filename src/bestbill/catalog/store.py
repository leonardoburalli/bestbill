"""Read-only query layer over ``catalog.sqlite``."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any, Literal

from bestbill.core.models import Commodity, Offer, PunSeries
from bestbill.geo import resolve_comune

#: Offer fields that older published catalogues still carry but the model no
#: longer has. Dropped on read so a new API can serve an older catalogue until
#: the next ``make catalog-publish``.
RETIRED_OFFER_KEYS = frozenset({"dispatching_is_standard_estimate"})


def offer_from_json(data: str) -> Offer:
    raw = json.loads(data)
    if isinstance(raw, dict):
        for key in RETIRED_OFFER_KEYS.intersection(raw):
            del raw[key]
    return Offer.model_validate(raw)


class CatalogStore:
    """Opens ``catalog.sqlite`` read-only (``mode=ro``); never writes."""

    def __init__(self, sqlite_path: str | Path):
        self._path = Path(sqlite_path)
        self._conn = sqlite3.connect(f"file:{self._path}?mode=ro", uri=True)
        self._conn.row_factory = sqlite3.Row
        # schema_version 3 catalogues (electricity only) have no commodity
        # column, no ``indices`` table and no gas parameters.
        self._has_commodity = "commodity" in {
            r["name"] for r in self._conn.execute("PRAGMA table_info(offers)")
        }
        self._tables = {
            r["name"]
            for r in self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    def _commodity_clause(
        self, commodity: Commodity | None, column: str = "commodity"
    ) -> tuple[str | None, list[str]]:
        """SQL clause (and params) restricting to ``commodity``; ``None``
        means no restriction. Old catalogues are all electricity: asking for
        gas matches nothing (``0``), asking for electricity needs no clause.
        """
        if commodity is None:
            return None, []
        if not self._has_commodity:
            return (None, []) if commodity is Commodity.ELECTRICITY else ("0", [])
        return f"{column} = ?", [commodity.value]

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> CatalogStore:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def meta(self) -> dict[str, str]:
        rows = self._conn.execute("SELECT key, value FROM meta").fetchall()
        return {r["key"]: r["value"] for r in rows}

    def offers(
        self,
        *,
        source: str | None = None,
        price_type: str | None = None,
        supplier: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
        commodity: Commodity | None = Commodity.ELECTRICITY,
    ) -> list[Offer]:
        """Offers of one commodity (electricity by default, so existing
        readers see exactly what they saw before gas); ``commodity=None``
        returns every commodity."""
        clauses: list[str] = []
        params: list[str] = []
        clause, clause_params = self._commodity_clause(commodity)
        if clause is not None:
            clauses.append(clause)
            params.extend(clause_params)
        if source is not None:
            clauses.append("source = ?")
            params.append(source)
        if price_type is not None:
            clauses.append("price_type = ?")
            params.append(price_type)
        if supplier is not None:
            clauses.append("supplier = ?")
            params.append(supplier)
        if q is not None:
            clauses.append("(supplier LIKE ? OR data LIKE ?)")
            params.extend([f"%{q}%", f"%{q}%"])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT data FROM offers {where} ORDER BY id LIMIT ? OFFSET ?"  # noqa: S608
        rows = self._conn.execute(sql, (*params, limit, offset)).fetchall()
        return [offer_from_json(r["data"]) for r in rows]

    def offer_ids_in_geo(
        self, level: Literal["regione", "provincia", "comune"], code: str
    ) -> set[str]:
        rows = self._conn.execute(
            "SELECT offer_id FROM offer_geo WHERE level = ? AND code = ?", (level, code)
        ).fetchall()
        return {r["offer_id"] for r in rows}

    def eligible_offers(
        self,
        *,
        customer: str = "domestic",
        residency: Literal["resident", "non_resident"] = "resident",
        istat_comune: str | None = None,
        commodity: Commodity = Commodity.ELECTRICITY,
    ) -> list[Offer]:
        """National offers, plus geo-restricted offers matching
        ``istat_comune`` (comune, provincia or regione, see
        ``bestbill.geo``); residency filtering is left to
        ``bestbill.core.calculator.compare`` (this is a coarse
        pre-filter to avoid loading every row).
        """
        clause, clause_params = self._commodity_clause(commodity)
        extra = f" AND {clause}" if clause is not None else ""
        rows = self._conn.execute(
            "SELECT data FROM offers WHERE customer = ? AND has_geo = 0"  # noqa: S608
            + extra,
            (customer, *clause_params),
        ).fetchall()
        offers = [offer_from_json(r["data"]) for r in rows]
        if istat_comune is not None:
            ref = resolve_comune(istat_comune)
            geo_rows = self._conn.execute(
                "SELECT DISTINCT offer_id FROM offer_geo WHERE "
                "(level = 'comune' AND code = ?) OR (level = 'provincia' AND code = ?)"
                " OR (level = 'regione' AND code = ?)",
                (ref.codice, ref.provincia, ref.regione),
            ).fetchall()
            geo_ids = [r["offer_id"] for r in geo_rows]
            if geo_ids:
                placeholders = ",".join("?" * len(geo_ids))
                geo_data_rows = self._conn.execute(
                    f"SELECT data FROM offers WHERE id IN ({placeholders})"  # noqa: S608
                    + extra,
                    [*geo_ids, *clause_params],
                ).fetchall()
                offers.extend(offer_from_json(r["data"]) for r in geo_data_rows)
        del residency  # eligibility on residency is handled by compare()
        return offers

    def offers_by_ids(self, ids: Sequence[str]) -> list[Offer]:
        """Offers (any commodity) with the given ids, ordered by id."""
        if not ids:
            return []
        placeholders = ",".join("?" * len(ids))
        rows = self._conn.execute(
            f"SELECT data FROM offers WHERE id IN ({placeholders}) ORDER BY id",  # noqa: S608
            list(ids),
        ).fetchall()
        return [offer_from_json(r["data"]) for r in rows]

    def stats(
        self, commodity: Commodity | None = Commodity.ELECTRICITY
    ) -> dict[str, Any]:
        """Counts for the meta endpoint: included offers (total and by
        source) and excluded offers by reason, for one commodity
        (electricity by default; ``None`` = all).
        """
        clause, params = self._commodity_clause(commodity)
        where = f"WHERE {clause} " if clause is not None else ""
        by_source = {
            r["source"]: r["n"]
            for r in self._conn.execute(
                "SELECT source, COUNT(*) AS n FROM offers "  # noqa: S608
                f"{where}GROUP BY source",
                params,
            )
        }
        excluded = {
            r["reason"]: r["n"]
            for r in self._conn.execute(
                "SELECT reason, COUNT(*) AS n FROM excluded "  # noqa: S608
                f"{where}GROUP BY reason ORDER BY n DESC, reason",
                params,
            )
        }
        return {
            "included": sum(by_source.values()),
            "included_by_source": by_source,
            "excluded": sum(excluded.values()),
            "excluded_by_reason": excluded,
        }

    def pun_series(self) -> PunSeries:
        rows = self._conn.execute("SELECT month, value FROM pun").fetchall()
        return PunSeries(
            values={date.fromisoformat(r["month"]): r["value"] for r in rows}
        )

    def index_series(self, name: str) -> PunSeries:
        """Monthly series of an index: ``pun`` (€/kWh) or a gas index
        ``psv`` / ``psbil`` (€/Smc). Empty if the catalogue lacks it."""
        if name == "pun":
            return self.pun_series()
        if "indices" not in self._tables:
            return PunSeries(values={})
        rows = self._conn.execute(
            "SELECT month, value FROM indices WHERE name = ?", (name,)
        ).fetchall()
        return PunSeries(
            values={date.fromisoformat(r["month"]): r["value"] for r in rows}
        )

    def parameters(self, source: str) -> dict[str, float]:
        """``nome_parametro -> valore`` for one parameters source
        (``mlibero``, ``placet``, ``gas_mlibero``, ``gas_placet``,
        ``gas_manual``)."""
        rows = self._conn.execute(
            "SELECT nome_parametro, valore FROM parameters WHERE source = ?",
            (source,),
        ).fetchall()
        return {r["nome_parametro"]: r["valore"] for r in rows}

    def parameter_descriptions(self, source: str) -> dict[str, str]:
        """``nome_parametro -> descrizione`` for one parameters source."""
        rows = self._conn.execute(
            "SELECT nome_parametro, descrizione FROM parameters WHERE source = ?",
            (source,),
        ).fetchall()
        return {r["nome_parametro"]: r["descrizione"] or "" for r in rows}

    def suppliers(
        self, commodity: Commodity | None = Commodity.ELECTRICITY
    ) -> Sequence[str]:
        clause, params = self._commodity_clause(commodity)
        where = f"WHERE {clause} " if clause is not None else ""
        rows = self._conn.execute(
            f"SELECT DISTINCT supplier FROM offers {where}ORDER BY supplier",  # noqa: S608
            params,
        ).fetchall()
        return [r["supplier"] for r in rows]
