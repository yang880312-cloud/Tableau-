"""Core time-alignment and feature/label engineering processor (zero look-ahead bias)."""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def align_and_build_dataset(us_df: pd.DataFrame, tw_df: pd.DataFrame) -> pd.DataFrame:
    """Align US market close data (us_date < tw_date) to Taiwan trading days (tw_date).

    Rules enforced:
    1. Strict causal alignment: each tw_date aligns to the latest US trading day
       with ``us_date < tw_date`` (``allow_exact_matches=False``).
    2. Holiday gap handling: when Taiwan is closed for multiple days while US markets
       trade, ``SOX_Return`` and ``TSM_Return`` capture the cumulative return across
       all intermediate US sessions: ``(Close[us_date] / Close[prev_us_date]) - 1``.
    3. Target labels (``tw_next_1d_return``, ``tw_next_2d_return``) are computed
       strictly from future TWII closes and must NEVER be used as model features.
    """
    if us_df.empty or tw_df.empty:
        raise ValueError("Input DataFrames us_df and tw_df must both be non-empty.")

    us = us_df.copy()
    tw = tw_df.copy()

    us["us_date"] = pd.to_datetime(us["us_date"]).dt.normalize().astype("datetime64[ns]")
    tw["tw_date"] = pd.to_datetime(tw["tw_date"]).dt.normalize().astype("datetime64[ns]")

    us = us.sort_values("us_date").drop_duplicates(subset=["us_date"]).reset_index(drop=True)
    tw = tw.sort_values("tw_date").drop_duplicates(subset=["tw_date"]).reset_index(drop=True)

    # Track US trading day ordinal index to count US sessions elapsed per TW step
    us["_us_idx"] = np.arange(len(us), dtype=int)

    # Strict causal alignment: us_date < tw_date
    aligned = pd.merge_asof(
        tw,
        us,
        left_on="tw_date",
        right_on="us_date",
        direction="backward",
        allow_exact_matches=False,
    )

    # Drop leading TW rows that have no prior US trading day
    aligned = aligned.dropna(subset=["us_date"]).reset_index(drop=True)

    # Compute US sessions elapsed since previous TW row & cumulative US returns
    prev_us_idx = aligned["_us_idx"].shift(1)
    aligned["us_trading_days_in_gap"] = (aligned["_us_idx"] - prev_us_idx).astype("Int64")

    prev_sox_close = aligned["SOX_Close"].shift(1)
    prev_tsm_close = aligned["TSM_Close"].shift(1)

    # For the very first row, fall back to 1-day US return if available in us_df
    us_sox_1d = us.set_index("us_date")["SOX_Close"].pct_change()
    us_tsm_1d = us.set_index("us_date")["TSM_Close"].pct_change()

    aligned["SOX_Return"] = (aligned["SOX_Close"] - prev_sox_close) / prev_sox_close
    aligned["TSM_Return"] = (aligned["TSM_Close"] - prev_tsm_close) / prev_tsm_close

    # Fill first row using the US 1-day return on that us_date
    if pd.isna(aligned.loc[0, "SOX_Return"]):
        first_us_date = aligned.loc[0, "us_date"]
        aligned.loc[0, "SOX_Return"] = us_sox_1d.get(first_us_date, np.nan)
        aligned.loc[0, "TSM_Return"] = us_tsm_1d.get(first_us_date, np.nan)
        aligned.loc[0, "us_trading_days_in_gap"] = 1

    # Derived ADR & TW market metrics
    aligned["adr_twd_price"] = (aligned["TSM_Close"] * aligned["USD_TWD"]) / 5.0
    prev_tw2330_close = aligned["TW2330_Close"].shift(1)
    aligned["premarket_adr_premium_pct"] = (
        aligned["adr_twd_price"] - prev_tw2330_close
    ) / prev_tw2330_close
    aligned["adr_premium_pct"] = (
        aligned["adr_twd_price"] - aligned["TW2330_Close"]
    ) / aligned["TW2330_Close"]

    prev_twii_close = aligned["TWII_Close"].shift(1)
    aligned["tw_overnight_gap_pct"] = (aligned["TWII_Open"] - prev_twii_close) / prev_twii_close
    aligned["tw_intraday_return_pct"] = (
        aligned["TWII_Close"] - aligned["TWII_Open"]
    ) / aligned["TWII_Open"]
    aligned["tw_intraday_range_pct"] = (
        aligned["TWII_High"] - aligned["TWII_Low"]
    ) / aligned["TWII_Open"]

    # TAIFEX TX front-month day-session return metrics
    if {"tx_open", "tx_high", "tx_low", "tx_close"}.issubset(aligned.columns):
        prev_tx_close = aligned["tx_close"].shift(1)
        aligned["tx_overnight_gap_pct"] = (aligned["tx_open"] - prev_tx_close) / prev_tx_close
        aligned["tx_intraday_return_pct"] = (
            aligned["tx_close"] - aligned["tx_open"]
        ) / aligned["tx_open"]
        aligned["tx_intraday_range_pct"] = (
            aligned["tx_high"] - aligned["tx_low"]
        ) / aligned["tx_open"]

    # Pre-market known TAIFEX positioning (published after market close -> shift 1 TW day)
    for col, prev_col in [
        ("tx_foreign_net_oi", "prev_tx_foreign_net_oi"),
        ("txo_pc_volume_ratio", "prev_txo_pc_volume_ratio"),
        ("txo_pc_oi_ratio", "prev_txo_pc_oi_ratio"),
    ]:
        if col in aligned.columns:
            aligned[prev_col] = aligned[col].shift(1)

    # Target Labels ONLY (forward-looking returns — DO NOT use as features)
    aligned["tw_next_1d_return"] = (
        aligned["TWII_Close"].shift(-1) - aligned["TWII_Close"]
    ) / aligned["TWII_Close"]
    aligned["tw_next_2d_return"] = (
        aligned["TWII_Close"].shift(-2) - aligned["TWII_Close"]
    ) / aligned["TWII_Close"]

    # Drop internal helper column and format dates as YYYY-MM-DD
    aligned = aligned.drop(columns=["_us_idx"])
    aligned["tw_date"] = aligned["tw_date"].dt.strftime("%Y-%m-%d")
    aligned["us_date"] = aligned["us_date"].dt.strftime("%Y-%m-%d")

    # Order columns logically for Tableau
    preferred_order = [
        "tw_date",
        "us_date",
        "us_trading_days_in_gap",
        # US Market & FX
        "SOX_Open",
        "SOX_High",
        "SOX_Low",
        "SOX_Close",
        "SOX_Volume",
        "SOX_Return",
        "TSM_Open",
        "TSM_High",
        "TSM_Low",
        "TSM_Close",
        "TSM_Volume",
        "TSM_Return",
        "VIX_Close",
        "USD_TWD",
        # ADR & Valuation
        "adr_twd_price",
        "premarket_adr_premium_pct",
        "adr_premium_pct",
        # Taiwan Spot Market
        "TW2330_Open",
        "TW2330_High",
        "TW2330_Low",
        "TW2330_Close",
        "TW2330_Volume",
        "TWII_Open",
        "TWII_High",
        "TWII_Low",
        "TWII_Close",
        "TWII_Volume",
        "tw_overnight_gap_pct",
        "tw_intraday_return_pct",
        "tw_intraday_range_pct",
        # TAIFEX Futures & Options (Day-Session & Pre-market Shifted Positioning)
        "tx_open",
        "tx_high",
        "tx_low",
        "tx_close",
        "tx_volume",
        "tx_open_interest",
        "tx_overnight_gap_pct",
        "tx_intraday_return_pct",
        "tx_intraday_range_pct",
        "prev_tx_foreign_net_oi",
        "prev_txo_pc_volume_ratio",
        "prev_txo_pc_oi_ratio",
        "tx_foreign_net_oi",
        "txo_pc_volume_ratio",
        "txo_pc_oi_ratio",
        # Target Labels (NOT features)
        "tw_next_1d_return",
        "tw_next_2d_return",
    ]
    existing_cols = [c for c in preferred_order if c in aligned.columns]
    remaining_cols = [c for c in aligned.columns if c not in existing_cols]
    aligned = aligned[existing_cols + remaining_cols]

    logger.info("Aligned dataset built: %d rows, %d columns", len(aligned), len(aligned.columns))
    return aligned
