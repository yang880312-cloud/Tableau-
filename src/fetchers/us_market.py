"""US market & FX daily data fetcher using yfinance."""

from __future__ import annotations

import logging
import time
from typing import Dict

import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

US_TICKERS: Dict[str, str] = {
    "^SOX": "SOX",
    "TSM": "TSM",
    "^VIX": "VIX",
    "TWD=X": "USD_TWD",
}


def _download_single_ticker(
    ticker: str,
    period: str = "5y",
    max_retries: int = 4,
    pause_seconds: float = 1.0,
) -> pd.DataFrame:
    """Download daily OHLCV for a single ticker with retry & backoff."""
    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            df = yf.download(
                ticker,
                period=period,
                interval="1d",
                auto_adjust=False,
                progress=False,
                threads=False,
            )
            if df is not None and not df.empty:
                # Handle yfinance >= 0.2 MultiIndex columns: (Price, Ticker)
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.get_level_values(0)
                df = df.reset_index()
                date_col = "Date" if "Date" in df.columns else df.columns[0]
                df["date"] = (
                    pd.to_datetime(df[date_col])
                    .dt.tz_localize(None)
                    .dt.normalize()
                    .astype("datetime64[ns]")
                )
                df = df.drop_duplicates(subset=["date"]).sort_values("date")
                time.sleep(pause_seconds)
                return df
            logger.warning("Empty dataframe for %s (attempt %d/%d)", ticker, attempt, max_retries)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.warning(
                "Error fetching %s (attempt %d/%d): %s", ticker, attempt, max_retries, exc
            )
        time.sleep(pause_seconds * (2 ** (attempt - 1)))

    raise RuntimeError(f"Failed to download {ticker} after {max_retries} attempts: {last_exc}")


def fetch_us_market_data(period: str = "5y") -> pd.DataFrame:
    """Fetch 5-year daily data for ^SOX, TSM, ^VIX, and TWD=X.

    Returns a DataFrame keyed by ``us_date`` (US equity trading days) with:
    - us_date
    - SOX_Open, SOX_High, SOX_Low, SOX_Close, SOX_Volume
    - TSM_Open, TSM_High, TSM_Low, TSM_Close, TSM_Volume
    - VIX_Close
    - USD_TWD
    """
    logger.info("Fetching US market & FX data (period=%s)...", period)
    raw: Dict[str, pd.DataFrame] = {}
    for ticker, prefix in US_TICKERS.items():
        logger.info("Downloading %s (%s)...", ticker, prefix)
        raw[prefix] = _download_single_ticker(ticker, period=period)

    sox = raw["SOX"][["date", "Open", "High", "Low", "Close", "Volume"]].rename(
        columns={
            "date": "us_date",
            "Open": "SOX_Open",
            "High": "SOX_High",
            "Low": "SOX_Low",
            "Close": "SOX_Close",
            "Volume": "SOX_Volume",
        }
    )
    tsm = raw["TSM"][["date", "Open", "High", "Low", "Close", "Volume"]].rename(
        columns={
            "date": "us_date",
            "Open": "TSM_Open",
            "High": "TSM_High",
            "Low": "TSM_Low",
            "Close": "TSM_Close",
            "Volume": "TSM_Volume",
        }
    )
    vix = raw["VIX"][["date", "Close"]].rename(columns={"date": "us_date", "Close": "VIX_Close"})
    fx = raw["USD_TWD"][["date", "Close"]].rename(columns={"date": "us_date", "Close": "USD_TWD"})

    # Inner join SOX and TSM on US equity trading days
    merged = pd.merge(sox, tsm, on="us_date", how="inner").sort_values("us_date")

    # Backward asof-join for VIX and USD/TWD to avoid look-ahead bias
    merged = pd.merge_asof(
        merged,
        vix.sort_values("us_date"),
        on="us_date",
        direction="backward",
    )
    merged = pd.merge_asof(
        merged,
        fx.sort_values("us_date"),
        on="us_date",
        direction="backward",
    )

    merged = merged.dropna(subset=["SOX_Close", "TSM_Close"]).reset_index(drop=True)
    logger.info(
        "US market data ready: %d rows (%s to %s)",
        len(merged),
        merged["us_date"].min().strftime("%Y-%m-%d"),
        merged["us_date"].max().strftime("%Y-%m-%d"),
    )
    return merged
