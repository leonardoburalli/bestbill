"""Deterministic ARERA Portale Offerte URL builder and downloader.

Files are published 22:30-23:05 UTC on day D-1 (see docs/arera-data.md);
if today's file (or the requested date's file) is missing, retry with
backoff and then fall back to D-1, D-2, D-3, tagging the effective date.
No network calls happen at import time or in the test suite (mocked).
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

BASE_URL = "https://www.ilportaleofferte.it/portaleOfferte/resources/opendata/csv"
INDICES_URL = (
    "https://www.ilportaleofferte.it/portaleOfferte/resources/cms/documents/"
    "5d6f1085b4d5f20821af55764e647671.csv"
)

MAX_FALLBACK_DAYS = 3
USER_AGENT = "bestbill (+https://github.com/leonardoburalli/bestbill)"
MAX_RETRIES = 3
BACKOFF_SECONDS = 1.0


class FetchError(RuntimeError):
    """All retries and fallback days were exhausted."""


@dataclass(frozen=True)
class FetchResult:
    path: Path
    effective_date: date


def _month_folder(d: date) -> str:
    # "month folder has no leading zero" (docs/arera-data.md)
    return f"{d.year}_{d.month}"


def mlibero_url(d: date) -> str:
    return (
        f"{BASE_URL}/offerteML/{_month_folder(d)}/PO_Offerte_E_MLIBERO_{d:%Y%m%d}.xml"
    )


def placet_url(d: date) -> str:
    return f"{BASE_URL}/offerte/{_month_folder(d)}/PO_Offerte_E_PLACET_{d:%Y%m%d}.csv"


def parametri_ml_url(d: date) -> str:
    return (
        f"{BASE_URL}/parametriML/{_month_folder(d)}/"
        f"PO_Parametri_Mercato_Libero_E_{d:%Y%m%d}.csv"
    )


def parametri_e_url(d: date) -> str:
    return f"{BASE_URL}/parametri/{_month_folder(d)}/PO_Parametri_E_{d:%Y%m%d}.csv"


def placet_gas_url(d: date) -> str:
    return f"{BASE_URL}/offerte/{_month_folder(d)}/PO_Offerte_G_PLACET_{d:%Y%m%d}.csv"


def mlibero_gas_url(d: date) -> str:
    return (
        f"{BASE_URL}/offerteML/{_month_folder(d)}/PO_Offerte_G_MLIBERO_{d:%Y%m%d}.xml"
    )


def parametri_g_url(d: date) -> str:
    """Gas parameters, PLACET variant (byte-identical to the ML one today)."""
    return f"{BASE_URL}/parametri/{_month_folder(d)}/PO_Parametri_G_{d:%Y%m%d}.csv"


def parametri_ml_g_url(d: date) -> str:
    """Gas parameters, mercato libero variant."""
    return (
        f"{BASE_URL}/parametriML/{_month_folder(d)}/"
        f"PO_Parametri_Mercato_Libero_G_{d:%Y%m%d}.csv"
    )


def _download(
    url: str,
    *,
    opener: urllib.request.OpenerDirector | None = None,
    timeout: float = 30.0,
) -> bytes:
    if opener is not None:
        with opener.open(url, timeout=timeout) as response:
            return response.read()  # type: ignore[no-any-return]
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()  # type: ignore[no-any-return]


def _download_with_retries(
    url: str,
    *,
    max_retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> bytes | None:
    sleep_fn = sleep if sleep is not None else time.sleep
    last_error: Exception | None = None
    for attempt in range(max_retries):
        try:
            return _download(url, opener=opener)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt < max_retries - 1:
                sleep_fn(backoff_seconds * (2**attempt))
    del last_error
    return None


def fetch_with_fallback(
    url_builder: Callable[[date], str],
    target: date,
    dest: Path,
    *,
    max_fallback_days: int = MAX_FALLBACK_DAYS,
    max_retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> FetchResult:
    """Try ``target``, then ``target - 1``, ... down to
    ``target - max_fallback_days``. Raises :class:`FetchError` if every day
    fails.
    """
    for offset in range(max_fallback_days + 1):
        day = target - timedelta(days=offset)
        url = url_builder(day)
        content = _download_with_retries(
            url,
            max_retries=max_retries,
            backoff_seconds=backoff_seconds,
            sleep=sleep,
            opener=opener,
        )
        if content is not None:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
            return FetchResult(path=dest, effective_date=day)
    raise FetchError(
        f"could not fetch {url_builder.__name__} for {target} or the "
        f"{max_fallback_days} preceding days"
    )


def fetch_mlibero(
    target: date,
    dest: Path,
    *,
    max_fallback_days: int = MAX_FALLBACK_DAYS,
    max_retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> FetchResult:
    return fetch_with_fallback(
        mlibero_url,
        target,
        dest,
        max_fallback_days=max_fallback_days,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
        sleep=sleep,
        opener=opener,
    )


def fetch_placet(
    target: date,
    dest: Path,
    *,
    max_fallback_days: int = MAX_FALLBACK_DAYS,
    max_retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> FetchResult:
    return fetch_with_fallback(
        placet_url,
        target,
        dest,
        max_fallback_days=max_fallback_days,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
        sleep=sleep,
        opener=opener,
    )


def fetch_parametri_ml(
    target: date,
    dest: Path,
    *,
    max_fallback_days: int = MAX_FALLBACK_DAYS,
    max_retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> FetchResult:
    """Mercato libero dispatching parameters (msd, modeol, cpty_mrkt_*, ...
    see docs/arera-data.md and bestbill.arera.parameters)."""
    return fetch_with_fallback(
        parametri_ml_url,
        target,
        dest,
        max_fallback_days=max_fallback_days,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
        sleep=sleep,
        opener=opener,
    )


def fetch_parametri_e(
    target: date,
    dest: Path,
    *,
    max_fallback_days: int = MAX_FALLBACK_DAYS,
    max_retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> FetchResult:
    """PLACET dispatching parameters (dispbt_d, cdispd, ...)."""
    return fetch_with_fallback(
        parametri_e_url,
        target,
        dest,
        max_fallback_days=max_fallback_days,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
        sleep=sleep,
        opener=opener,
    )


def _fetch(
    url_builder: Callable[[date], str],
    target: date,
    dest: Path,
    *,
    max_fallback_days: int,
    max_retries: int,
    backoff_seconds: float,
    sleep: Callable[[float], None] | None,
    opener: urllib.request.OpenerDirector | None,
) -> FetchResult:
    return fetch_with_fallback(
        url_builder,
        target,
        dest,
        max_fallback_days=max_fallback_days,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
        sleep=sleep,
        opener=opener,
    )


def fetch_placet_gas(
    target: date,
    dest: Path,
    *,
    max_fallback_days: int = MAX_FALLBACK_DAYS,
    max_retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> FetchResult:
    return _fetch(
        placet_gas_url,
        target,
        dest,
        max_fallback_days=max_fallback_days,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
        sleep=sleep,
        opener=opener,
    )


def fetch_mlibero_gas(
    target: date,
    dest: Path,
    *,
    max_fallback_days: int = MAX_FALLBACK_DAYS,
    max_retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> FetchResult:
    return _fetch(
        mlibero_gas_url,
        target,
        dest,
        max_fallback_days=max_fallback_days,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
        sleep=sleep,
        opener=opener,
    )


def fetch_parametri_g(
    target: date,
    dest: Path,
    *,
    max_fallback_days: int = MAX_FALLBACK_DAYS,
    max_retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> FetchResult:
    """Gas parameters (cpr, grad, qvd_*; see bestbill.arera.parameters)."""
    return _fetch(
        parametri_g_url,
        target,
        dest,
        max_fallback_days=max_fallback_days,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
        sleep=sleep,
        opener=opener,
    )


def fetch_parametri_ml_g(
    target: date,
    dest: Path,
    *,
    max_fallback_days: int = MAX_FALLBACK_DAYS,
    max_retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> FetchResult:
    """Gas parameters, mercato libero variant."""
    return _fetch(
        parametri_ml_g_url,
        target,
        dest,
        max_fallback_days=max_fallback_days,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
        sleep=sleep,
        opener=opener,
    )


def fetch_indices(dest: Path, *, timeout: float = 30.0) -> Path:
    """The indices file has a single, non-dated URL (no fallback needed)."""
    content = _download(INDICES_URL, timeout=timeout)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)
    return dest


def fetch_operators(
    dest: Path,
    *,
    timeout: float = 30.0,
    opener: urllib.request.OpenerDirector | None = None,
    max_retries: int = MAX_RETRIES,
    backoff_seconds: float = BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
) -> Path:
    """Download the ARERA "Ricerca operatori" export zip: fetch the
    ricerca-operatori page, discover the current ``export-mercato-vend*.zip``
    URL (the timestamp changes at every ARERA refresh -- see
    ``bestbill.arera.operators``), then download it.

    Raises :class:`FetchError` if the page can't be fetched, the export
    link can't be found on it, or the zip itself can't be downloaded. The
    caller (``bestbill catalog fetch``) treats this as a soft failure: the
    operator list is optional (``--operators`` on ``catalog build``), and
    ``.cicd/catalog.sh`` falls back to the previous snapshot's cached
    export when this fails.
    """
    from bestbill.arera.operators import (
        RICERCA_OPERATORI_URL,
        OperatorsFormatError,
        discover_export_url,
    )

    try:
        html_bytes = _download(RICERCA_OPERATORI_URL, opener=opener, timeout=timeout)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError(f"could not fetch the ricerca-operatori page: {exc}") from exc

    try:
        zip_url = discover_export_url(html_bytes.decode("utf-8", errors="replace"))
    except OperatorsFormatError as exc:
        raise FetchError(str(exc)) from exc

    content = _download_with_retries(
        zip_url,
        max_retries=max_retries,
        backoff_seconds=backoff_seconds,
        sleep=sleep,
        opener=opener,
    )
    if content is None:
        raise FetchError(f"could not download the operators export zip at {zip_url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)
    return dest
