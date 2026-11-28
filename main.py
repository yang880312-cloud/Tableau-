"""Main entry point for the US-TW quantitative data pipeline."""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

from src.fetchers.tw_market import fetch_tw_market_data
from src.fetchers.us_market import fetch_us_market_data
from src.processors.aligner import align_and_build_dataset

OUTPUT_PATH = Path("data/tableau_ready_dataset.csv")


def print_verification_report(df: pd.DataFrame) -> None:
    """Print dataset summary, latest 5 rows, and null statistics for review."""
    print("\n" + "=" * 72)
    print("PIPELINE VERIFICATION SUMMARY")
    print("=" * 72)
    print(f"Total rows      : {len(df)}")
    print(f"Total columns   : {len(df.columns)}")
    print(f"tw_date range   : {df['tw_date'].min()} -> {df['tw_date'].max()}")
    print(f"us_date range   : {df['us_date'].min()} -> {df['us_date'].max()}")

    print("\n--- Latest 5 Rows (Causal Alignment Check) ---")
    check_cols = [
        "tw_date",
        "us_date",
        "SOX_Return",
        "tw_overnight_gap_pct",
        "tw_intraday_return_pct",
    ]
    print(df[check_cols].tail(5).to_string(index=False))

    print("\n--- Null Count & Null Rate (%) per Column ---")
    null_df = pd.DataFrame(
        {
            "null_count": df.isna().sum(),
            "null_pct": (df.isna().mean() * 100.0).round(2),
        }
    )
    print(null_df.to_string())
    print("=" * 72 + "\n")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    us_df = fetch_us_market_data(period="5y")
    tw_df = fetch_tw_market_data(period="5y")
    final_df = align_and_build_dataset(us_df, tw_df)

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    final_df.to_csv(OUTPUT_PATH, index=False, encoding="utf-8")
    logging.info("Saved final dataset to %s (%d rows)", OUTPUT_PATH, len(final_df))

    print_verification_report(final_df)


if __name__ == "__main__":
    main()
