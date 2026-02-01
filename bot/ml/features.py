"""Feature extraction for ML trade-quality filter."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List


def _atr_series(bars: List[Dict[str, Any]], period: int) -> List[float]:
    if len(bars) < period + 1:
        return []
    trs: List[float] = []
    for i in range(1, len(bars)):
        high = bars[i]["high"]
        low = bars[i]["low"]
        prev_close = bars[i - 1]["close"]
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
    atrs: List[float] = []
    for i in range(period, len(trs) + 1):
        atrs.append(sum(trs[i - period : i]) / period)
    return atrs


def _ensure_chronological(bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if len(bars) >= 2 and bars[0]["time"] > bars[-1]["time"]:
        return list(reversed(bars))
    return bars


def build_features(
    bars: List[Dict[str, Any]],
    indicators: Dict[str, float],
    spread_pips: float,
    bid: float,
    ask: float,
    tick_time_str: str,
) -> Dict[str, float]:
    bars = _ensure_chronological(bars)
    last = bars[-1]

    open_p = last["open"]
    close = last["close"]
    high = last["high"]
    low = last["low"]

    body = abs(close - open_p)
    upper_wick = max(0.0, high - max(open_p, close))
    lower_wick = max(0.0, min(open_p, close) - low)
    range_p = max(high - low, 1e-9)

    try:
        t = datetime.strptime(tick_time_str, "%Y.%m.%d %H:%M:%S")
        hour = float(t.hour)
    except Exception:
        hour = 0.0

    atr = indicators.get("atr", 0.0)
    atr_period = int(indicators.get("atr_period", 14))
    atrs = _atr_series(bars, atr_period)
    if atrs:
        median = sorted(atrs)[len(atrs) // 2]
        atr_percentile = sum(1 for v in atrs if v <= atr) / len(atrs)
    else:
        median = 0.0
        atr_percentile = 0.0

    session_london = 1.0 if 8 <= hour < 12 else 0.0
    session_ny = 1.0 if 13 <= hour < 17 else 0.0

    return {
        "atr": atr,
        "atr_median": median,
        "atr_percentile": atr_percentile,
        "ema_slope": indicators.get("ema_slope", 0.0),
        "spread_pips": spread_pips,
        "spread_to_atr": spread_pips / (atr if atr > 0 else 1e-9),
        "distance_from_ema_fast": abs(close - indicators.get("ema_fast", close)),
        "candle_body": body,
        "candle_upper_wick": upper_wick,
        "candle_lower_wick": lower_wick,
        "candle_body_ratio": body / range_p,
        "hour": hour,
        "session_london": session_london,
        "session_ny": session_ny,
        "mid_price": (bid + ask) / 2.0,
    }
