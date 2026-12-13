"""
ETF data health check
---------------------

Runs after the collector and fails loudly when the data stops being
trustworthy. Until now a provider could silently return nothing for a
ticker for months and nothing anywhere would say so.

Checks:

    1. no weekend sessions in the CSVs
    2. shares coverage on the latest session
    3. per-ticker staleness (a ticker that stopped updating)
    4. price presence on recent rows

Exit codes:

    0 = healthy
    1 = degraded (workflow goes red, optional ntfy push)

Environment:

    NTFY_URL   optional, e.g. https://ntfy.sh/mytopic
"""

import csv
import os
import sys
from datetime import timedelta
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).parent.parent

SHARES_FILE = REPO_ROOT / "data" / "etf_shares.csv"
FLOWS_FILE = REPO_ROOT / "data" / "etf_flows.csv"
AUM_FILE = REPO_ROOT / "data" / "etf_aum.csv"

# A ticker is stale when its last observation lags the newest session
# by more than this many calendar days (covers a long weekend + holiday).
STALE_DAYS = 4

# Provider availability is naturally noisy (~100-147 of ~150 tickers per
# session), so coverage is judged against the instrument's own recent
# median instead of an absolute threshold.
COVERAGE_LOOKBACK = 30
COVERAGE_FLOOR = 0.80

# Recent window used for the price-presence check.
RECENT_DAYS = 14

failures: list[str] = []
notes: list[str] = []


def load(path: Path, name: str, date_col: str = "date") -> pd.DataFrame | None:

    if not path.exists():
        failures.append(f"{name} missing at {path}")
        return None

    try:
        with open(path, encoding="utf-8") as fh:
            header = next(csv.reader(fh))

        df = pd.read_csv(
            path,
            parse_dates=[date_col] if date_col in header else None,
        )

    except Exception as exc:  # noqa: BLE001
        failures.append(f"{name} unreadable: {exc}")
        return None

    if df.empty:
        failures.append(f"{name} is empty")
        return None

    if date_col not in df.columns:
        failures.append(f"{name} has no {date_col} column")
        return None

    df[date_col] = pd.to_datetime(df[date_col], errors="coerce")

    if "ticker" in df.columns:
        df = df.dropna(subset=[date_col, "ticker"])
    else:
        df = df.dropna(subset=[date_col])

    return df


def check(shares: pd.DataFrame, flows: pd.DataFrame | None) -> None:

    latest = shares["date"].max()

    print(f"Latest session        : {latest.date()} ({latest.day_name()})")

    # ------------------------------------------------------------------
    # 1. weekend sessions
    # ------------------------------------------------------------------

    weekend = shares[shares["date"].dt.dayofweek >= 5]

    if not weekend.empty:
        failures.append(
            f"{weekend['date'].nunique()} weekend session(s) still present "
            f"(e.g. {weekend['date'].max().date()})"
        )

    # ------------------------------------------------------------------
    # 2. coverage on the latest session, vs. its own recent median
    # ------------------------------------------------------------------

    today_rows = shares[shares["date"] == latest]

    tickers_today = today_rows["ticker"].nunique()

    per_session = (
        shares
        .groupby("date")["ticker"]
        .nunique()
        .sort_index()
    )

    baseline = per_session.tail(COVERAGE_LOOKBACK + 1).iloc[:-1]

    median = float(baseline.median()) if not baseline.empty else 0.0

    print(
        f"Coverage (latest)     : {tickers_today} tickers "
        f"vs {median:.0f} median (last {COVERAGE_LOOKBACK} sessions)"
    )

    if median and tickers_today < median * COVERAGE_FLOOR:
        failures.append(
            f"coverage {tickers_today} is below "
            f"{COVERAGE_FLOOR * 100:.0f}% of the {median:.0f} median"
        )

    # ------------------------------------------------------------------
    # 3. staleness per ticker
    # ------------------------------------------------------------------

    universe = shares["ticker"].nunique()

    last_seen = shares.groupby("ticker")["date"].max()

    lag = (latest - last_seen).dt.days

    stale = lag[lag > STALE_DAYS].sort_values(ascending=False)

    dead = lag[lag > 21].sort_values(ascending=False)

    print(f"Stale tickers         : {len(stale)}")

    for ticker, days in stale.head(40).items():
        print(f"    {ticker:6s} last {last_seen[ticker].date()} ({days}d)")

    if len(stale) > universe * 0.10:

        failures.append(
            f"{len(stale)}/{universe} tickers stale by more than "
            f"{STALE_DAYS} days"
        )

    else:
        notes.append(f"{len(stale)} stale ticker(s): {', '.join(stale.index)}")

    if len(dead):
        notes.append(
            f"{len(dead)} ticker(s) dead for >21d "
            f"(provider likely broken): {', '.join(dead.index)}"
        )

    # ------------------------------------------------------------------
    # 4. price presence on recent rows
    # ------------------------------------------------------------------

    recent = shares[shares["date"] >= latest - timedelta(days=RECENT_DAYS)]

    missing_price = recent["price"].isna().sum()

    print(f"Rows without price    : {missing_price} (last {RECENT_DAYS}d)")

    if len(recent) and missing_price / len(recent) > 0.10:
        failures.append(
            f"{missing_price}/{len(recent)} recent rows have no price"
        )

    # ------------------------------------------------------------------
    # 5. flows freshness
    # ------------------------------------------------------------------

    if flows is not None:
        latest_flow = flows["date"].max()
        print(f"Latest flow date      : {latest_flow.date()}")

        gap = (latest - latest_flow).days

        if gap > STALE_DAYS:
            failures.append(
                f"flows are {gap}d behind shares "
                f"({latest_flow.date()} vs {latest.date()})"
            )


def main() -> None:

    shares = load(SHARES_FILE, "etf_shares.csv")

    if shares is None:
        report()
        sys.exit(1)

    flows = load(FLOWS_FILE, "etf_flows.csv")

    aum = load(AUM_FILE, "etf_aum.csv", date_col="updated_date")

    if aum is not None:
        print(
            f"AUM rows              : {len(aum)} "
            f"(updated {aum['updated_date'].max().date()})"
        )

    check(shares, flows)

    report()


def report() -> None:

    print()
    print("=" * 60)

    if failures:
        print("STATUS: DEGRADED")

        for item in failures:
            print(f"  ❌ {item}")

    else:
        print("STATUS: HEALTHY")

    for item in notes:
        print(f"  ℹ️  {item}")

    print("=" * 60)

    if failures:
        push_ntfy(
            "ETF data degraded: "
            + "; ".join(failures[:3])
        )

        sys.exit(1)


def push_ntfy(message: str) -> None:

    url = os.environ.get("NTFY_URL", "").strip()

    if not url:
        return

    try:
        import requests

        requests.post(
            url,
            data=message.encode("utf-8"),
            headers={
                "Title": "ETF data health",
                "Priority": "high",
                "Tags": "warning",
            },
            timeout=15,
        )

        print(f"ntfy pushed → {url}")

    except Exception as exc:  # noqa: BLE001
        print(f"ntfy push failed: {exc}")


if __name__ == "__main__":
    main()