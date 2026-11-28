"""Pre-market causal trading strategies for TAIFEX day-session (09:00 -> 13:30)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List

import pandas as pd


@dataclass(frozen=True)
class StrategySpec:
    """Definition of a single day-session strategy."""

    name: str
    description: str
    direction: str  # "long", "short", or "straddle"
    signal_fn: Callable[[pd.DataFrame], pd.Series]


def _signal_a_buy_call_rebound(df: pd.DataFrame) -> pd.Series:
    """SOX drops > 2% while foreign investors hold net long TX OI."""
    return (df["SOX_Return"] < -0.02) & (df["prev_tx_foreign_net_oi"] > 0)


def _signal_b_buy_put_fade(df: pd.DataFrame) -> pd.Series:
    """SOX rallies > 2% while foreign investors hold heavy net short TX OI."""
    return (df["SOX_Return"] > 0.02) & (df["prev_tx_foreign_net_oi"] < -20000)


def _signal_c_buy_call_trend(df: pd.DataFrame) -> pd.Series:
    """Mild SOX rally (+0.5% to +2%), foreign net long, and TX open gap < 1%."""
    return (
        (df["SOX_Return"] > 0.005)
        & (df["SOX_Return"] <= 0.02)
        & (df["prev_tx_foreign_net_oi"] > 0)
        & (df["tx_overnight_gap_pct"] < 0.01)
    )


def _signal_d_straddle_vol(df: pd.DataFrame) -> pd.Series:
    """Extreme SOX move (|SOX_Return| > 3%) -> buy straddle (Call + Put)."""
    return df["SOX_Return"].abs() > 0.03


def get_core_strategies() -> List[StrategySpec]:
    """Return the 4 core Phase 2 strategies."""
    return [
        StrategySpec(
            name="Strategy_A_BuyCall_Rebound",
            description="外資護盤做多: SOX_Return < -2% 且 prev_tx_foreign_net_oi > 0",
            direction="long",
            signal_fn=_signal_a_buy_call_rebound,
        ),
        StrategySpec(
            name="Strategy_B_BuyPut_Fade",
            description="外資倒貨做空: SOX_Return > +2% 且 prev_tx_foreign_net_oi < -20,000",
            direction="short",
            signal_fn=_signal_b_buy_put_fade,
        ),
        StrategySpec(
            name="Strategy_C_BuyCall_Trend",
            description="溫和順勢做多: 0.5% < SOX_Return <= 2%, 外資淨多且開盤跳空 < 1%",
            direction="long",
            signal_fn=_signal_c_buy_call_trend,
        ),
        StrategySpec(
            name="Strategy_D_Straddle_Vol",
            description="極端波動雙買對沖: |SOX_Return| > 3% (Buy Call + Buy Put)",
            direction="straddle",
            signal_fn=_signal_d_straddle_vol,
        ),
    ]
