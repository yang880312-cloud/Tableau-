"""Generate daily pre-market signal JSON for the GAS mobile decision panel."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict

import pandas as pd

from src.fetchers.us_market import fetch_us_market_data

logger = logging.getLogger(__name__)

DATASET_PATH = Path("data/tableau_ready_dataset.csv")
SIGNAL_OUTPUT_PATH = Path("data/daily_signal.json")
TW_TZ = timezone(timedelta(hours=8))

STRATEGY_SPEC: Dict[str, Any] = {
    "name": "Strategy_B_BuyPut_Fade",
    "sox_threshold": 0.02,
    "foreign_net_oi_threshold": -20000,
    "gap_threshold": 0.003,
    "stop_loss_pct": 0.004,
    "tp_q50_pct": 0.0125,
    "tp_q75_pct": 0.0186,
    "oos_win_rate_pct": 32.14,
    "oos_payoff_ratio": 2.38,
    "oos_ev_pts": 6.17,
}


def build_daily_signal() -> Dict[str, Any]:
    """Build daily pre-market signal payload from latest TW dataset and US close."""
    if not DATASET_PATH.exists():
        raise FileNotFoundError(f"Missing dataset: {DATASET_PATH}. Run main.py first.")

    df = pd.read_csv(DATASET_PATH).sort_values("tw_date").reset_index(drop=True)
    last_row = df.iloc[-1]

    tw_prev_date = str(last_row["tw_date"])
    prev_tx_close = float(last_row["tx_close"])
    prev_tx_foreign_net_oi = float(last_row["tx_foreign_net_oi"])
    last_aligned_us_date = str(last_row["us_date"])
    last_aligned_sox_close = float(last_row["SOX_Close"])

    # Fetch latest 1-month US close so 08:15 TW run captures overnight US close
    us_date = last_aligned_us_date
    sox_return = float(last_row["SOX_Return"])
    sox_close = last_aligned_sox_close
    tsm_close = float(last_row["TSM_Close"])

    try:
        us_recent = fetch_us_market_data(period="1mo")
        if not us_recent.empty:
            us_last = us_recent.iloc[-1]
            latest_us_date = us_last["us_date"].strftime("%Y-%m-%d")
            latest_sox_close = float(us_last["SOX_Close"])
            latest_tsm_close = float(us_last["TSM_Close"])

            if latest_us_date > last_aligned_us_date:
                us_date = latest_us_date
                sox_close = latest_sox_close
                tsm_close = latest_tsm_close
                sox_return = (latest_sox_close - last_aligned_sox_close) / last_aligned_sox_close
            elif latest_us_date == last_aligned_us_date and len(us_recent) >= 2:
                prev_us_sox = float(us_recent.iloc[-2]["SOX_Close"])
                sox_return = (latest_sox_close - prev_us_sox) / prev_us_sox
    except Exception as exc:  # noqa: BLE001
        logger.warning("Fallback to CSV US close due to fetch error: %s", exc)

    premarket_alert = bool((sox_return > 0.02) and (prev_tx_foreign_net_oi < -20000))
    updated_at_tw = datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S")

    return {
        "updated_at_tw": updated_at_tw,
        "us_date": us_date,
        "tw_prev_date": tw_prev_date,
        "sox_close": round(sox_close, 2),
        "tsm_close": round(tsm_close, 2),
        "sox_return": round(sox_return, 6),
        "prev_tx_foreign_net_oi": int(round(prev_tx_foreign_net_oi)),
        "prev_tx_close": round(prev_tx_close, 2),
        "premarket_alert": premarket_alert,
        "strategy_spec": STRATEGY_SPEC,
    }


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    payload = build_daily_signal()
    SIGNAL_OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with SIGNAL_OUTPUT_PATH.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    logger.info("Saved daily signal to %s", SIGNAL_OUTPUT_PATH)
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
