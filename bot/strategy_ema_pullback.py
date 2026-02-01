"""EMA pullback strategy and indicator helpers."""
from __future__ import annotations

from typing import Any, Dict, List


def _ema(values: List[float], period: int) -> List[float]:
    if not values or period <= 1:
        return values[:]
    k = 2 / (period + 1)
    ema_vals = [values[0]]
    for v in values[1:]:
        ema_vals.append((v * k) + (ema_vals[-1] * (1 - k)))
    return ema_vals


def _atr(bars: List[Dict[str, float]], period: int) -> float:
    if len(bars) < period + 1:
        return 0.0
    trs = []
    for i in range(1, len(bars)):
        high = bars[i]["high"]
        low = bars[i]["low"]
        prev_close = bars[i - 1]["close"]
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
    if len(trs) < period:
        return 0.0
    return sum(trs[-period:]) / period


def _ensure_chronological(bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    # EA sends newest-first; reverse for chronological
    if len(bars) >= 2 and bars[0]["time"] > bars[-1]["time"]:
        return list(reversed(bars))
    return bars


def compute_indicators(bars: List[Dict[str, Any]], config: Dict[str, Any]) -> Dict[str, float]:
    bars = _ensure_chronological(bars)
    closes = [b["close"] for b in bars]

    strat = config.get("strategy", {})
    fast = int(strat.get("fast_ema", 20))
    slow = int(strat.get("slow_ema", 50))
    atr_period = int(strat.get("atr_period", 14))

    ema_fast = _ema(closes, fast)
    ema_slow = _ema(closes, slow)
    atr_val = _atr(bars, atr_period)

    lookback = int(config.get("filters", {}).get("trend_lookback", 10))
    if len(ema_slow) > lookback:
        ema_slope = (ema_slow[-1] - ema_slow[-1 - lookback]) / lookback
    else:
        ema_slope = 0.0

    # Basic trend strength
    trend_strength = abs(ema_slope) / (atr_val if atr_val > 0 else 1e-9)

    return {
        "ema_fast": ema_fast[-1],
        "ema_slow": ema_slow[-1],
        "ema_slope": ema_slope,
        "atr": atr_val,
        "atr_period": atr_period,
        "trend_strength": trend_strength,
        "spread_penalty": 0.0,
    }


def generate_signal(
    bars: List[Dict[str, Any]],
    bid: float,
    ask: float,
    indicators: Dict[str, float],
    config: Dict[str, Any],
) -> Dict[str, Any]:
    bars = _ensure_chronological(bars)
    strat = config.get("strategy", {})
    atr_mult_sl = float(strat.get("atr_mult_sl", 1.5))
    rr = float(strat.get("rr", 2.0))
    min_atr = float(strat.get("min_atr", 0.0))
    pullback_tol = float(strat.get("pullback_tolerance_atr", 0.5))

    if indicators["atr"] < min_atr:
        return {"action": "none", "reason": "low_atr"}

    ema_fast = indicators["ema_fast"]
    ema_slow = indicators["ema_slow"]
    atr_val = indicators["atr"]

    last_close = bars[-1]["close"]

    # Uptrend pullback
    if ema_fast > ema_slow:
        dist = abs(last_close - ema_fast)
        if dist <= (atr_val * pullback_tol) and last_close >= ema_fast:
            entry = ask
            sl = entry - (atr_mult_sl * atr_val)
            tp = entry + (atr_mult_sl * rr * atr_val)
            return {"action": "buy", "entry": entry, "sl": sl, "tp": tp}

    # Downtrend pullback
    if ema_fast < ema_slow:
        dist = abs(last_close - ema_fast)
        if dist <= (atr_val * pullback_tol) and last_close <= ema_fast:
            entry = bid
            sl = entry + (atr_mult_sl * atr_val)
            tp = entry - (atr_mult_sl * rr * atr_val)
            return {"action": "sell", "entry": entry, "sl": sl, "tp": tp}

    return {"action": "none", "reason": "no_signal"}
