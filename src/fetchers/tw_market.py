"""Taiwan market, TAIFEX futures & options daily data fetcher."""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import pandas as pd
import requests
from dotenv import load_dotenv

from src.fetchers.us_market import _download_single_ticker

logger = logging.getLogger(__name__)

FINMIND_URL = "https://api.finmindtrade.com/api/v4/data"


def _get_finmind_headers() -> Dict[str, str]:
    """Load optional FINMIND_API_TOKEN from .env into Authorization header."""
    load_dotenv()
    token = os.getenv("FINMIND_API_TOKEN", "").strip()
    if token:
        return {"Authorization": f"Bearer {token}"}
    return {}


def _finmind_query(
    session: requests.Session,
    dataset: str,
    data_id: str,
    start_date: str,
    end_date: str,
    headers: Dict[str, str],
    max_retries: int = 3,
) -> pd.DataFrame:
    """Query FinMind v4 REST API with retry logic."""
    params = {
        "dataset": dataset,
        "data_id": data_id,
        "start_date": start_date,
        "end_date": end_date,
    }
    last_err: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = session.get(FINMIND_URL, params=params, headers=headers, timeout=45)
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("status") == 200 or payload.get("msg") == "success":
                return pd.DataFrame(payload.get("data", []))
            logger.warning(
                "FinMind %s (%s..%s) msg=%s (attempt %d/%d)",
                dataset,
                start_date,
                end_date,
                payload.get("msg"),
                attempt,
                max_retries,
            )
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            logger.warning(
                "FinMind %s (%s..%s) error: %s (attempt %d/%d)",
                dataset,
                start_date,
                end_date,
                exc,
                attempt,
                max_retries,
            )
        time.sleep(1.5 * attempt)

    logger.error("FinMind %s failed after %d attempts: %s", dataset, max_retries, last_err)
    return pd.DataFrame()


def _fetch_tx_front_month_day(
    session: requests.Session,
    start_date: str,
    end_date: str,
    headers: Dict[str, str],
) -> pd.DataFrame:
    """Fetch TX (台指期) front-month day-session (日盤) OHLC from FinMind."""
    logger.info("Fetching TX front-month day-session OHLC from FinMind...")
    df = _finmind_query(session, "TaiwanFuturesDaily", "TX", start_date, end_date, headers)
    if df.empty:
        return pd.DataFrame(columns=["tw_date"])

    # Day session only ('position') and standard 6-digit monthly contract (YYYYMM)
    df = df[df["trading_session"] == "position"].copy()
    df["contract_date"] = df["contract_date"].astype(str).str.strip()
    df = df[df["contract_date"].str.fullmatch(r"\d{6}")]
    df = df[df["open"].astype(float) > 0]

    # Prefer contracts with positive volume, then pick earliest contract_date (front month)
    df["has_vol"] = (df["volume"].astype(float) > 0).astype(int)
    df = df.sort_values(["date", "has_vol", "contract_date"], ascending=[True, False, True])
    front = df.drop_duplicates(subset=["date"], keep="first").copy()

    front["tw_date"] = pd.to_datetime(front["date"]).dt.normalize().astype("datetime64[ns]")
    front = front.rename(
        columns={
            "open": "tx_open",
            "max": "tx_high",
            "min": "tx_low",
            "close": "tx_close",
            "volume": "tx_volume",
            "open_interest": "tx_open_interest",
        }
    )
    cols = [
        "tw_date",
        "tx_open",
        "tx_high",
        "tx_low",
        "tx_close",
        "tx_volume",
        "tx_open_interest",
    ]
    return front[cols].sort_values("tw_date").reset_index(drop=True)


def _fetch_tx_foreign_net_oi(
    session: requests.Session,
    start_date: str,
    end_date: str,
    headers: Dict[str, str],
) -> pd.DataFrame:
    """Fetch Foreign Institutional Investors TX net open interest (外資台指期淨未平倉)."""
    logger.info("Fetching TX foreign institutional net OI from FinMind...")
    df = _finmind_query(
        session, "TaiwanFuturesInstitutionalInvestors", "TX", start_date, end_date, headers
    )
    if df.empty:
        return pd.DataFrame(columns=["tw_date", "tx_foreign_net_oi"])

    foreign = df[df["institutional_investors"] == "外資"].copy()
    foreign["tw_date"] = pd.to_datetime(foreign["date"]).dt.normalize().astype("datetime64[ns]")
    foreign["tx_foreign_net_oi"] = (
        foreign["long_open_interest_balance_volume"].astype(float)
        - foreign["short_open_interest_balance_volume"].astype(float)
    )
    return (
        foreign[["tw_date", "tx_foreign_net_oi"]]
        .drop_duplicates(subset=["tw_date"])
        .sort_values("tw_date")
        .reset_index(drop=True)
    )


def _fetch_txo_put_call_ratio(
    session: requests.Session,
    start_date: str,
    end_date: str,
    headers: Dict[str, str],
) -> pd.DataFrame:
    """Fetch TXO daily options in 6-month chunks and compute Put/Call Ratios."""
    logger.info("Fetching TXO Put/Call Ratio from FinMind (chunked by 180 days)...")
    dt_start = datetime.strptime(start_date, "%Y-%m-%d")
    dt_end = datetime.strptime(end_date, "%Y-%m-%d")

    chunks: List[pd.DataFrame] = []
    cur = dt_start
    while cur <= dt_end:
        chunk_end = min(cur + timedelta(days=179), dt_end)
        s_str = cur.strftime("%Y-%m-%d")
        e_str = chunk_end.strftime("%Y-%m-%d")
        logger.info("  TXO chunk %s -> %s ...", s_str, e_str)
        raw = _finmind_query(session, "TaiwanOptionDaily", "TXO", s_str, e_str, headers)
        if not raw.empty:
            agg = (
                raw.groupby(["date", "call_put"], as_index=False)[["volume", "open_interest"]]
                .sum()
            )
            chunks.append(agg)
        cur = chunk_end + timedelta(days=1)
        time.sleep(0.5)

    if not chunks:
        return pd.DataFrame(columns=["tw_date", "txo_pc_volume_ratio", "txo_pc_oi_ratio"])

    all_agg = pd.concat(chunks, ignore_index=True)
    all_agg = all_agg.groupby(["date", "call_put"], as_index=False)[["volume", "open_interest"]].sum()

    piv_vol = all_agg.pivot(index="date", columns="call_put", values="volume").fillna(0.0)
    piv_oi = all_agg.pivot(index="date", columns="call_put", values="open_interest").fillna(0.0)

    res = pd.DataFrame({"date": piv_vol.index})
    res["tw_date"] = pd.to_datetime(res["date"]).dt.normalize().astype("datetime64[ns]")
    call_v = piv_vol.get("call", pd.Series(0.0, index=piv_vol.index)).values
    put_v = piv_vol.get("put", pd.Series(0.0, index=piv_vol.index)).values
    call_oi = piv_oi.get("call", pd.Series(0.0, index=piv_oi.index)).values
    put_oi = piv_oi.get("put", pd.Series(0.0, index=piv_oi.index)).values

    res["txo_pc_volume_ratio"] = pd.Series(put_v / pd.Series(call_v).replace(0, float("nan")) * 100.0).values
    res["txo_pc_oi_ratio"] = pd.Series(put_oi / pd.Series(call_oi).replace(0, float("nan")) * 100.0).values

    return (
        res[["tw_date", "txo_pc_volume_ratio", "txo_pc_oi_ratio"]]
        .sort_values("tw_date")
        .reset_index(drop=True)
    )


def fetch_tw_market_data(period: str = "5y") -> pd.DataFrame:
    """Fetch 5-year Taiwan equity (^TWII, 2330.TW) and TAIFEX/FinMind derivatives data.

    Note: VIXTWN is omitted because www.taifex.com.tw times out from cloud IPs and
    neither TAIFEX OpenAPI v1 nor FinMind free tier exposes historical VIXTWN.
    See STATE.md for details and alternatives.
    """
    logger.info("Fetching Taiwan equity data (period=%s)...", period)
    twii_raw = _download_single_ticker("^TWII", period=period)
    tsmc_raw = _download_single_ticker("2330.TW", period=period)

    twii = twii_raw[["date", "Open", "High", "Low", "Close", "Volume"]].rename(
        columns={
            "date": "tw_date",
            "Open": "TWII_Open",
            "High": "TWII_High",
            "Low": "TWII_Low",
            "Close": "TWII_Close",
            "Volume": "TWII_Volume",
        }
    )
    tsmc = tsmc_raw[["date", "Open", "High", "Low", "Close", "Volume"]].rename(
        columns={
            "date": "tw_date",
            "Open": "TW2330_Open",
            "High": "TW2330_High",
            "Low": "TW2330_Low",
            "Close": "TW2330_Close",
            "Volume": "TW2330_Volume",
        }
    )

    merged = pd.merge(twii, tsmc, on="tw_date", how="inner").sort_values("tw_date").reset_index(drop=True)

    start_date = merged["tw_date"].min().strftime("%Y-%m-%d")
    end_date = merged["tw_date"].max().strftime("%Y-%m-%d")

    headers = _get_finmind_headers()
    with requests.Session() as session:
        tx_ohlc = _fetch_tx_front_month_day(session, start_date, end_date, headers)
        tx_inst = _fetch_tx_foreign_net_oi(session, start_date, end_date, headers)
        txo_pc = _fetch_txo_put_call_ratio(session, start_date, end_date, headers)

    for extra_df in (tx_ohlc, tx_inst, txo_pc):
        if not extra_df.empty and len(extra_df.columns) > 1:
            merged = pd.merge(merged, extra_df, on="tw_date", how="left")

    logger.info(
        "TW market data ready: %d rows (%s to %s)",
        len(merged),
        merged["tw_date"].min().strftime("%Y-%m-%d"),
        merged["tw_date"].max().strftime("%Y-%m-%d"),
    )
    return merged
