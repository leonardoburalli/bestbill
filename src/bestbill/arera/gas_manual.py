"""Manually maintained gas parameters that the open data lacks (CCR).

Committed in ``bestbill/data/gas_manual_parameters.json`` with their source
and ``as_of`` date; the catalogue build warns when the value is stale
relative to the snapshot date (``policy.GAS_MANUAL_MAX_AGE_DAYS``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from importlib import resources

from bestbill.arera import policy


@dataclass(frozen=True)
class GasManualParameters:
    ccr_eur_smc: float
    source: str
    as_of: date

    def age_days(self, snapshot_date: date) -> int:
        return (snapshot_date - self.as_of).days

    def staleness_warning(self, snapshot_date: date) -> str | None:
        age = self.age_days(snapshot_date)
        if age > policy.GAS_MANUAL_MAX_AGE_DAYS:
            return (
                f"gas manual parameters (CCR {self.ccr_eur_smc} €/Smc) are "
                f"{age} days old (as_of {self.as_of.isoformat()}, limit "
                f"{policy.GAS_MANUAL_MAX_AGE_DAYS}): refresh them from the "
                "Portale Offerte calculator"
            )
        return None


def parse_gas_manual_parameters(raw: str) -> GasManualParameters:
    data = json.loads(raw)
    return GasManualParameters(
        ccr_eur_smc=float(data["ccr_eur_smc"]),
        source=str(data["source"]),
        as_of=date.fromisoformat(data["as_of"]),
    )


def load_gas_manual_parameters() -> GasManualParameters:
    text = (
        resources.files("bestbill")
        .joinpath("data/gas_manual_parameters.json")
        .read_text("utf-8")
    )
    return parse_gas_manual_parameters(text)
