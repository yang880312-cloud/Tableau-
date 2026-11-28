"""Entry point for Phase 2 option/futures strategy backtesting."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from src.backtest.engine import BacktestConfig, run_backtest_suite
from src.backtest.strategies import get_core_strategies

INPUT_CSV = Path("data/tableau_ready_dataset.csv")
TRADES_OUT = Path("data/backtest_trades.csv")
SUMMARY_OUT = Path("data/strategy_summary.json")


def _format_summary_table(summaries: List[Dict[str, Any]], key: str) -> pd.DataFrame:
    """Flatten summary metrics for clean console table display."""
    rows = []
    for item in summaries:
        m = item[key]
        status = "PASS (小輸大贏)" if m["meets_small_loss_big_win"] else "REJECT (淘汰)"
        rows.append(
            {
                "strategy": item["strategy"],
                "trades": m["total_trades"],
                "win_rate%": m["win_rate_pct"],
                "avg_win": m["avg_win_pts"],
                "avg_loss": m["avg_loss_pts"],
                "payoff_ratio": m["payoff_ratio"],
                "ev_pts": m["ev_pts"],
                "total_pts": m["total_pts"],
                "mdd_pts": m["mdd_pts"],
                "verdict": status,
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    if not INPUT_CSV.exists():
        raise FileNotFoundError(f"Missing dataset: {INPUT_CSV}. Run main.py first.")

    df = pd.read_csv(INPUT_CSV)
    cfg = BacktestConfig(
        round_trip_cost_pts=12.0,
        option_delta=0.5,
        stop_loss_pct=0.008,
        straddle_breakeven_pct=0.015,
    )
    strategies = get_core_strategies()
    trades_df, summaries = run_backtest_suite(df, strategies, cfg)

    TRADES_OUT.parent.mkdir(parents=True, exist_ok=True)
    trades_df.to_csv(TRADES_OUT, index=False, encoding="utf-8")
    with SUMMARY_OUT.open("w", encoding="utf-8") as f:
        json.dump(summaries, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 96)
    print("PHASE 2 BACKTEST REPORT — OPTION BUYER ASYMMETRIC SIM (Delta=0.5, StopLoss=-0.8%, Cost=12 idx pts)")
    print("=" * 96)
    print(_format_summary_table(summaries, "option_buyer_sim").to_string(index=False))

    print("\n" + "=" * 96)
    print("PHASE 2 BACKTEST REPORT — PURE INDEX POINTS SIM (No StopLoss, Cost=12 idx pts)")
    print("=" * 96)
    print(_format_summary_table(summaries, "pure_index_sim").to_string(index=False))
    print("=" * 96 + "\n")

    logging.info("Saved %d trade records to %s", len(trades_df), TRADES_OUT)
    logging.info("Saved strategy summary to %s", SUMMARY_OUT)


if __name__ == "__main__":
    main()
