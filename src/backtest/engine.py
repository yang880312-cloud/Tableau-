"""Core backtest engine with transaction costs, stop-loss, and option buyer simulation."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

from src.backtest.strategies import StrategySpec


@dataclass(frozen=True)
class BacktestConfig:
    """Tunable parameters for cost and option-buyer payoff simulation."""

    round_trip_cost_pts: float = 12.0  # Conservative index-equivalent slippage + fee + tax
    option_delta: float = 0.5  # ATM Call/Put delta approximation
    stop_loss_pct: float = 0.008  # -0.8% intraday hard stop-loss on underlying
    straddle_breakeven_pct: float = 0.015  # 1.5% combined Call+Put premium threshold


def _simulate_single_row(row: pd.Series, direction: str, cfg: BacktestConfig) -> Dict[str, Any]:
    """Simulate pure index points and option-buyer asymmetric payoff for one day."""
    tx_o = float(row["tx_open"])
    tx_h = float(row["tx_high"])
    tx_l = float(row["tx_low"])
    tx_c = float(row["tx_close"])

    stop_triggered = False

    if direction == "long":
        raw_gross = tx_c - tx_o
        worst_adverse_pct = (tx_l - tx_o) / tx_o
        if worst_adverse_pct <= -cfg.stop_loss_pct:
            stop_triggered = True
            capped_move = -cfg.stop_loss_pct * tx_o
        else:
            capped_move = raw_gross
        opt_gross = capped_move * cfg.option_delta
        raw_cost = cfg.round_trip_cost_pts
        opt_cost = cfg.round_trip_cost_pts * cfg.option_delta

    elif direction == "short":
        raw_gross = tx_o - tx_c
        worst_adverse_pct = (tx_o - tx_h) / tx_o
        if worst_adverse_pct <= -cfg.stop_loss_pct:
            stop_triggered = True
            capped_move = -cfg.stop_loss_pct * tx_o
        else:
            capped_move = raw_gross
        opt_gross = capped_move * cfg.option_delta
        raw_cost = cfg.round_trip_cost_pts
        opt_cost = cfg.round_trip_cost_pts * cfg.option_delta

    elif direction == "straddle":
        # Conservative OHLC straddle estimate:
        # 50% of |close - open| + 25% of intraday high-low range, minus 1.5% premium
        premium_pts = tx_o * cfg.straddle_breakeven_pct
        conservative_move = 0.5 * abs(tx_c - tx_o) + 0.25 * (tx_h - tx_l)
        raw_gross = conservative_move - premium_pts
        # Option buyer max loss is capped at -premium_pts (if range <= 1.5%, loss <= premium)
        capped_straddle = max(raw_gross, -premium_pts)
        opt_gross = capped_straddle * cfg.option_delta
        raw_cost = cfg.round_trip_cost_pts * 2.0  # 2 legs
        opt_cost = cfg.round_trip_cost_pts * cfg.option_delta * 2.0

    else:
        raise ValueError(f"Unsupported strategy direction: {direction}")

    return {
        "raw_gross_pts": round(raw_gross, 2),
        "raw_net_pts": round(raw_gross - raw_cost, 2),
        "opt_gross_pts": round(opt_gross, 2),
        "opt_net_pts": round(opt_gross - opt_cost, 2),
        "stop_triggered": stop_triggered,
    }


def _compute_metrics(pnl_series: pd.Series) -> Dict[str, Any]:
    """Compute win rate, payoff ratio, EV, total points, and MDD."""
    n = int(len(pnl_series))
    if n == 0:
        return {
            "total_trades": 0,
            "win_rate_pct": 0.0,
            "avg_win_pts": 0.0,
            "avg_loss_pts": 0.0,
            "payoff_ratio": 0.0,
            "ev_pts": 0.0,
            "total_pts": 0.0,
            "mdd_pts": 0.0,
            "meets_small_loss_big_win": False,
        }

    wins = pnl_series[pnl_series > 0]
    losses = pnl_series[pnl_series <= 0]

    win_rate = (len(wins) / n) * 100.0
    avg_win = float(wins.mean()) if len(wins) > 0 else 0.0
    avg_loss = float(losses.abs().mean()) if len(losses) > 0 else 0.0
    payoff_ratio = (avg_win / avg_loss) if avg_loss > 0 else (float("inf") if avg_win > 0 else 0.0)
    ev = float(pnl_series.mean())
    total_pts = float(pnl_series.sum())

    equity = pnl_series.cumsum()
    running_peak = np.maximum(0.0, equity.cummax())
    drawdown = equity - running_peak
    mdd = float(drawdown.min()) if len(drawdown) > 0 else 0.0

    meets_criteria = bool((payoff_ratio > 1.5) and (ev > 0))
    return {
        "total_trades": n,
        "win_rate_pct": round(win_rate, 2),
        "avg_win_pts": round(avg_win, 2),
        "avg_loss_pts": round(avg_loss, 2),
        "payoff_ratio": round(payoff_ratio, 2) if np.isfinite(payoff_ratio) else 999.0,
        "ev_pts": round(ev, 2),
        "total_pts": round(total_pts, 2),
        "mdd_pts": round(mdd, 2),
        "meets_small_loss_big_win": meets_criteria,
    }


def run_backtest_suite(
    df: pd.DataFrame,
    strategies: List[StrategySpec],
    cfg: BacktestConfig | None = None,
) -> Tuple[pd.DataFrame, List[Dict[str, Any]]]:
    """Execute all strategies over dataset and return (trades_df, summary_list)."""
    if cfg is None:
        cfg = BacktestConfig()

    work = df.copy().sort_values("tw_date").reset_index(drop=True)
    all_trades: List[Dict[str, Any]] = []
    summaries: List[Dict[str, Any]] = []

    for spec in strategies:
        mask = spec.signal_fn(work).fillna(False)
        triggered = work[mask].copy()

        strat_rows: List[Dict[str, Any]] = []
        for _, row in triggered.iterrows():
            sim = _simulate_single_row(row, spec.direction, cfg)
            trade_rec = {
                "strategy": spec.name,
                "direction": spec.direction,
                "tw_date": row["tw_date"],
                "us_date": row["us_date"],
                "SOX_Return": round(float(row["SOX_Return"]), 6),
                "prev_tx_foreign_net_oi": float(row["prev_tx_foreign_net_oi"]),
                "tx_overnight_gap_pct": round(float(row["tx_overnight_gap_pct"]), 6),
                "tx_intraday_range_pct": round(float(row["tx_intraday_range_pct"]), 6),
                "tx_open": float(row["tx_open"]),
                "tx_high": float(row["tx_high"]),
                "tx_low": float(row["tx_low"]),
                "tx_close": float(row["tx_close"]),
                **sim,
            }
            strat_rows.append(trade_rec)

        strat_df = pd.DataFrame(strat_rows)
        if not strat_df.empty:
            strat_df["cum_raw_net_pts"] = strat_df["raw_net_pts"].cumsum().round(2)
            strat_df["cum_opt_net_pts"] = strat_df["opt_net_pts"].cumsum().round(2)
            all_trades.extend(strat_df.to_dict(orient="records"))
            raw_metrics = _compute_metrics(strat_df["raw_net_pts"])
            opt_metrics = _compute_metrics(strat_df["opt_net_pts"])
            stop_count = int(strat_df["stop_triggered"].sum())
        else:
            raw_metrics = _compute_metrics(pd.Series(dtype=float))
            opt_metrics = _compute_metrics(pd.Series(dtype=float))
            stop_count = 0

        summaries.append(
            {
                "strategy": spec.name,
                "description": spec.description,
                "direction": spec.direction,
                "stop_triggered_count": stop_count,
                "config": asdict(cfg),
                "option_buyer_sim": opt_metrics,
                "pure_index_sim": raw_metrics,
            }
        )

    trades_df = pd.DataFrame(all_trades)
    return trades_df, summaries
