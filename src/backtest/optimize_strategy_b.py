"""In-Sample / Out-of-Sample grid optimization and MFE analysis for Strategy_B_BuyPut_Fade."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from src.backtest.engine import BacktestConfig, _compute_metrics, _simulate_single_row

INPUT_CSV = Path("data/tableau_ready_dataset.csv")
OPT_SUMMARY_OUT = Path("data/strategy_b_optimization.json")

IS_START = "2021-11-30"
IS_END = "2024-12-31"
OOS_START = "2025-01-01"
OOS_END = "2026-11-27"

STOP_LOSS_GRID = [0.004, 0.005, 0.006, 0.008]
GAP_FILTER_GRID: List[Optional[float]] = [None, 0.003, 0.005, 0.008]


def _evaluate_subset(
    df: pd.DataFrame,
    stop_loss_pct: float,
    min_gap_pct: Optional[float],
) -> tuple[Dict[str, Any], pd.DataFrame]:
    """Run Strategy_B_BuyPut_Fade on a date-sliced DataFrame."""
    cond = (df["SOX_Return"] > 0.02) & (df["prev_tx_foreign_net_oi"] < -20000)
    if min_gap_pct is not None:
        cond = cond & (df["tx_overnight_gap_pct"] > min_gap_pct)

    triggered = df[cond.fillna(False)].copy()
    cfg = BacktestConfig(
        round_trip_cost_pts=12.0,
        option_delta=0.5,
        stop_loss_pct=stop_loss_pct,
    )

    records: List[Dict[str, Any]] = []
    for _, row in triggered.iterrows():
        sim = _simulate_single_row(row, "short", cfg)
        tx_o = float(row["tx_open"])
        tx_l = float(row["tx_low"])
        mfe_idx_pts = max(0.0, tx_o - tx_l)
        records.append(
            {
                "tw_date": row["tw_date"],
                "tx_open": tx_o,
                "tx_low": tx_l,
                "mfe_idx_pts": round(mfe_idx_pts, 2),
                "mfe_pct": round(mfe_idx_pts / tx_o, 6),
                "mfe_opt_pts": round(mfe_idx_pts * cfg.option_delta, 2),
                **sim,
            }
        )

    trades = pd.DataFrame(records)
    if trades.empty:
        return _compute_metrics(pd.Series(dtype=float)), trades
    return _compute_metrics(trades["opt_net_pts"]), trades


def _compute_mfe_quantiles(trades: pd.DataFrame) -> Dict[str, Any]:
    """Compute 25th, 50th, 75th MFE percentiles on winning trades."""
    if trades.empty:
        return {}
    wins = trades[trades["opt_net_pts"] > 0]
    if wins.empty:
        return {"winning_trades": 0}

    q_idx = np.percentile(wins["mfe_idx_pts"], [25, 50, 75])
    q_pct = np.percentile(wins["mfe_pct"] * 100.0, [25, 50, 75])
    q_opt = np.percentile(wins["mfe_opt_pts"], [25, 50, 75])

    return {
        "winning_trades": int(len(wins)),
        "mfe_idx_pts_q25_q50_q75": [round(float(x), 2) for x in q_idx],
        "mfe_pct_q25_q50_q75": [round(float(x), 3) for x in q_pct],
        "mfe_opt_pts_q25_q50_q75": [round(float(x), 2) for x in q_opt],
    }


def main() -> None:
    if not INPUT_CSV.exists():
        raise FileNotFoundError(f"Missing {INPUT_CSV}. Run main.py first.")

    df = pd.read_csv(INPUT_CSV).sort_values("tw_date").reset_index(drop=True)
    is_df = df[(df["tw_date"] >= IS_START) & (df["tw_date"] <= IS_END)].copy()
    oos_df = df[(df["tw_date"] >= OOS_START) & (df["tw_date"] <= OOS_END)].copy()

    grid_results: List[Dict[str, Any]] = []
    for sl in STOP_LOSS_GRID:
        for gap in GAP_FILTER_GRID:
            is_m, is_trades = _evaluate_subset(is_df, sl, gap)
            oos_m, oos_trades = _evaluate_subset(oos_df, sl, gap)
            _, full_trades = _evaluate_subset(df, sl, gap)

            gap_label = "None" if gap is None else f">{gap*100:.1f}%"
            grid_results.append(
                {
                    "stop_loss_pct": f"-{sl*100:.1f}%",
                    "gap_filter": gap_label,
                    "_sl": sl,
                    "_gap": gap,
                    # IS metrics
                    "is_trades": is_m["total_trades"],
                    "is_win%": is_m["win_rate_pct"],
                    "is_payoff": is_m["payoff_ratio"],
                    "is_ev": is_m["ev_pts"],
                    "is_total": is_m["total_pts"],
                    "is_mdd": is_m["mdd_pts"],
                    "is_pass": is_m["meets_small_loss_big_win"],
                    # OOS metrics
                    "oos_trades": oos_m["total_trades"],
                    "oos_win%": oos_m["win_rate_pct"],
                    "oos_payoff": oos_m["payoff_ratio"],
                    "oos_ev": oos_m["ev_pts"],
                    "oos_total": oos_m["total_pts"],
                    "oos_mdd": oos_m["mdd_pts"],
                    "oos_pass": oos_m["meets_small_loss_big_win"],
                    "mfe_full": _compute_mfe_quantiles(full_trades),
                    "mfe_oos": _compute_mfe_quantiles(oos_trades),
                }
            )

    # Select Top 5 strictly by In-Sample criteria (pass small-loss-big-win, then IS total pts)
    ranked = sorted(
        grid_results,
        key=lambda r: (r["is_pass"], r["is_ev"], r["is_total"]),
        reverse=True,
    )
    top5 = ranked[:5]
    best = top5[0]

    display_cols = [
        "stop_loss_pct",
        "gap_filter",
        "is_trades",
        "is_win%",
        "is_payoff",
        "is_ev",
        "is_total",
        "is_mdd",
        "oos_trades",
        "oos_win%",
        "oos_payoff",
        "oos_ev",
        "oos_total",
        "oos_mdd",
    ]
    top5_df = pd.DataFrame(top5)[display_cols]

    print("\n" + "=" * 118)
    print("STRATEGY_B_BUYPUT_FADE — TOP 5 GRID RESULTS (Ranked Strictly by In-Sample 2021-2024)")
    print("=" * 118)
    print(top5_df.to_string(index=False))

    mfe_full = best["mfe_full"]
    mfe_oos = best["mfe_oos"]
    print("\n" + "=" * 118)
    print("BEST PARAMETER SPEC & TAKE-PROFIT MFE REFERENCE")
    print("=" * 118)
    print(f"Best Params (selected on IS) : StopLoss = {best['stop_loss_pct']}, GapFilter = {best['gap_filter']}")
    print(
        f"IS  (2021-11-30 ~ 2024-12-31): Trades={best['is_trades']}, WinRate={best['is_win%']}%, "
        f"Payoff={best['is_payoff']}, EV={best['is_ev']}, Total={best['is_total']}, MDD={best['is_mdd']}, "
        f"PASS={best['is_pass']}"
    )
    print(
        f"OOS (2025-01-01 ~ 2026-11-27): Trades={best['oos_trades']}, WinRate={best['oos_win%']}%, "
        f"Payoff={best['oos_payoff']}, EV={best['oos_ev']}, Total={best['oos_total']}, MDD={best['oos_mdd']}, "
        f"PASS={best['oos_pass']}"
    )
    print(f"Full Winning Trades MFE (n={mfe_full.get('winning_trades', 0)}):")
    print(f"  - Underlying Drop (pts) [Q25, Q50, Q75] : {mfe_full.get('mfe_idx_pts_q25_q50_q75')}")
    print(f"  - Underlying Drop (%)   [Q25, Q50, Q75] : {mfe_full.get('mfe_pct_q25_q50_q75')}")
    print(f"  - Option Equivalent pts [Q25, Q50, Q75] : {mfe_full.get('mfe_opt_pts_q25_q50_q75')}")
    print(f"OOS Winning Trades MFE  (n={mfe_oos.get('winning_trades', 0)}):")
    print(f"  - Underlying Drop (pts) [Q25, Q50, Q75] : {mfe_oos.get('mfe_idx_pts_q25_q50_q75')}")
    print(f"  - Underlying Drop (%)   [Q25, Q50, Q75] : {mfe_oos.get('mfe_pct_q25_q50_q75')}")
    print("=" * 118 + "\n")

    # Export clean JSON (strip internal underscore keys)
    clean_export = [{k: v for k, v in r.items() if not k.startswith("_")} for r in ranked]
    OPT_SUMMARY_OUT.parent.mkdir(parents=True, exist_ok=True)
    with OPT_SUMMARY_OUT.open("w", encoding="utf-8") as f:
        json.dump(clean_export, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
