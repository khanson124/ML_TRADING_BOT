"""Risk helpers: sizing, margin caps, correlation checks."""
from __future__ import annotations

from typing import Any, Dict, List


def compute_loss_per_lot(entry: float, sl: float, tick_size: float, tick_value: float) -> float:
    if tick_size <= 0 or tick_value <= 0:
        return 0.0
    distance = abs(entry - sl)
    ticks = distance / tick_size
    return ticks * tick_value


def clamp_volume(volume: float, min_lot: float, max_lot: float, step: float) -> float:
    if step <= 0:
        return 0.0
    if volume <= 0:
        return 0.0
    stepped = int(volume / step) * step
    if stepped < min_lot:
        return min_lot
    return min(stepped, max_lot)


def margin_cap_volume(
    price: float, contract_size: float, leverage: float, max_margin_usage: float, equity: float
) -> float:
    if price <= 0 or contract_size <= 0 or leverage <= 0:
        return 0.0
    max_margin = equity * max_margin_usage
    return (max_margin * leverage) / (contract_size * price)


def _symbol_base_quote(symbol: str) -> tuple[str, str]:
    if len(symbol) >= 6:
        return symbol[:3], symbol[3:6]
    return symbol, ""


def has_correlated_exposure(symbol: str, positions: List[Dict[str, Any]]) -> bool:
    base, quote = _symbol_base_quote(symbol)
    for p in positions:
        sym = p.get("symbol", "")
        b2, q2 = _symbol_base_quote(sym)
        if base in (b2, q2) or quote in (b2, q2):
            return True
    return False
