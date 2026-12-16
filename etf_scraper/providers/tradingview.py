"""
TradingView ETF shares outstanding scraper.

TradingView hard-caps symbol page loads from a single IP — roughly 60
distinct symbol pages — and then answers 403 for ten minutes or more.
Measured on a GitHub runner: 59 consecutive tickers resolved fine, the
60th and every request after it returned 403, and the block was still in
place 9 minutes later.

The scraper therefore:

    * works through an explicit request budget instead of running blind,
    * trips a circuit breaker on the first 403/429 and stops hammering,
    * exposes wait_for_recovery() so the caller can pause and continue,
    * remembers the exchange that hosts each ticker, so a ticker costs a
      single request on every later run instead of up to three.
"""

import logging
import re
import time

import requests

log = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

_BASE = "https://www.tradingview.com/symbols"

_EXCHANGES = (
    "AMEX",
    "NASDAQ",
    "NYSE",
)

_STATE = {
    "budget": 50,
    "left": 50,
    "blocked": False,
    "blocked_at": None,
    "exchanges": {},
}


# ============================================================================
# Budget / breaker control
# ============================================================================

def configure(
    budget: int = 50,
    exchanges: dict[str, str] | None = None,
) -> None:
    """
    Start a new budgeted wave.

    exchanges: ticker -> exchange cache from previous runs (mutated in place
    so the caller can persist it afterwards).
    """

    _STATE["budget"] = int(budget)
    _STATE["left"] = int(budget)
    _STATE["blocked"] = False
    _STATE["blocked_at"] = None

    if exchanges is not None:
        _STATE["exchanges"] = exchanges


def budget_left() -> int:
    return _STATE["left"]


def is_blocked() -> bool:
    return bool(_STATE["blocked"])


def exchanges() -> dict[str, str]:
    return _STATE["exchanges"]


# ============================================================================
# Parsing
# ============================================================================

def _extract_shares(text: str) -> int | None:
    """
    Extract shares_outstanding from TradingView embedded JSON.
    """

    patterns = [
        r'"shares_outstanding"\s*:\s*(\d+(?:\.\d+)?)',
        r'"sharesOutstanding"\s*:\s*(\d+(?:\.\d+)?)',
    ]

    for pattern in patterns:
        m = re.search(pattern, text)

        if m:
            try:
                value = float(m.group(1))

                if value > 0:
                    return int(value)

            except ValueError:
                pass

    return None


# ============================================================================
# Fetch
# ============================================================================

def fetch_shares(
    ticker: str,
    session: requests.Session | None = None,
) -> int | None:

    ticker = ticker.upper().strip()

    if _STATE["blocked"]:
        return None

    if _STATE["left"] <= 0:
        return None

    sess = session or requests.Session()

    order = list(_EXCHANGES)

    known = _STATE["exchanges"].get(ticker)

    if known in order:
        order.remove(known)
        order.insert(0, known)

    for exchange in order:

        if _STATE["blocked"] or _STATE["left"] <= 0:
            return None

        url = f"{_BASE}/{exchange}-{ticker}/"

        _STATE["left"] -= 1

        try:
            r = sess.get(
                url,
                headers=_HEADERS,
                timeout=15,
            )

        except Exception as exc:
            log.debug(
                "tradingview: %s %s fetch error — %s",
                exchange,
                ticker,
                exc,
            )
            continue

        if r.status_code in (403, 429):

            _STATE["blocked"] = True
            _STATE["blocked_at"] = time.time()
            _STATE["left"] = 0

            log.warning(
                "tradingview: HTTP %s on %s-%s — page budget exhausted, "
                "pausing TradingView",
                r.status_code,
                exchange,
                ticker,
            )

            return None

        if r.status_code == 404:
            continue

        if r.status_code >= 500:

            log.debug(
                "tradingview: %s %s HTTP %s",
                exchange,
                ticker,
                r.status_code,
            )
            continue

        shares = _extract_shares(r.text)

        if shares is not None:

            _STATE["exchanges"][ticker] = exchange

            log.info(
                "tradingview: %s shares outstanding = %s "
                "(exchange=%s)",
                ticker,
                f"{shares:,}",
                exchange,
            )

            return shares

    log.debug(
        "tradingview: %s shares_outstanding not found",
        ticker,
    )

    return None


def wait_for_recovery(
    timeout: int = 900,
    interval: int = 60,
    probe: str = "SPY",
) -> bool:
    """
    Block until TradingView answers a symbol page again.

    Returns True when the block lifted, False when timeout ran out.
    """

    if not _STATE["blocked"]:
        return True

    deadline = time.time() + timeout
    waited = 0

    while time.time() < deadline:

        time.sleep(interval)
        waited += interval

        try:
            r = requests.get(
                f"{_BASE}/AMEX-{probe}/",
                headers=_HEADERS,
                timeout=15,
            )

        except Exception as exc:

            log.info(
                "tradingview: recovery probe failed — %s",
                exc,
            )
            continue

        if r.status_code == 200:

            _STATE["blocked"] = False
            _STATE["blocked_at"] = None
            _STATE["left"] = _STATE["budget"]

            log.info(
                "tradingview: recovered after %ds",
                waited,
            )

            return True

        log.info(
            "tradingview: still rate-limited after %ds (HTTP %s)",
            waited,
            r.status_code,
        )

    return False


def fetch_all(tickers: list[str]) -> dict[str, int]:

    sess = requests.Session()

    results: dict[str, int] = {}

    for ticker in tickers:

        shares = fetch_shares(
            ticker,
            session=sess,
        )

        if shares is not None:
            results[ticker] = shares

    return results
