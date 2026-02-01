"""Core decision engine: filters, strategy, risk, ML filter."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

import joblib

from .ml.dataset_logger import DatasetLogger
from .ml.features import build_features
from .risk import (
    clamp_volume,
    compute_loss_per_lot,
    has_correlated_exposure,
    margin_cap_volume,
)
from .strategy_ema_pullback import compute_indicators, generate_signal

logger = logging.getLogger("engine")


@dataclass
class Candidate:
    symbol: str
    action: str
    entry: float
    sl: float
    tp: float
    volume: float
    score: float
    features: Dict[str, float]
    reason: str
    ml_prob: Optional[float] = None
    timestamp: str = ""


class Engine:
    def __init__(self, config: Dict[str, Any], dataset_logger: DatasetLogger) -> None:
        self.config = config
        self.dataset_logger = dataset_logger
        self.last_bar_time: Dict[str, str] = {}
        self.day_date: Optional[str] = None
        self.day_start_equity: Optional[float] = None
        self.model = None
        self.model_features: List[str] = []
        if self.config.get("ml", {}).get("enabled", False):
            self._load_model()

    def _load_model(self) -> None:
        model_path = self.config.get("ml", {}).get("model_path")
        if not model_path:
            logger.warning("ml_enabled_but_no_model_path")
            return
        try:
            obj = joblib.load(model_path)
            self.model = obj.get("model")
            self.model_features = obj.get("features", [])
            logger.info("ml_model_loaded %s", model_path)
        except Exception as exc:
            logger.exception("ml_model_load_failed %s", exc)
            self.model = None
            self.model_features = []

    def _parse_tick_dt(self, tick_time: Any) -> Optional[datetime]:
        # MT5 EA may send tick.time as unix seconds (int) OR as a formatted string.
        if isinstance(tick_time, (int, float)):
            # Broker/server time is best approximated as local time of the MT5 terminal.
            # If you prefer UTC, use datetime.utcfromtimestamp(...)
            try:
                return datetime.fromtimestamp(int(tick_time))
            except Exception:
                return None

        if isinstance(tick_time, str) and tick_time:
            # Try the MT5 common formats
            for fmt in ("%Y.%m.%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
                try:
                    return datetime.strptime(tick_time, fmt)
                except Exception:
                    pass
        return None


    def _in_session(self, tick_time: Any) -> bool:
        filters = self.config.get("filters", {})
        start = filters.get("trade_start", "08:00")
        end = filters.get("trade_end", "16:00")

        dt = self._parse_tick_dt(tick_time)
        if dt is None:
            return False

        # Optional: block weekends unless explicitly allowed
        allow_weekend = bool(filters.get("allow_weekend_testing", False))
        if dt.weekday() >= 5 and not allow_weekend:
            return False

        time_str = dt.strftime("%H:%M")
        return start <= time_str <= end

    def _update_daily_equity(self, tick_time: Any, equity: float) -> None:
        dt = self._parse_tick_dt(tick_time)
        if dt is None:
            return
        d = dt.strftime("%Y.%m.%d")
        if self.day_date != d:
            self.day_date = d
            self.day_start_equity = equity

    def _daily_loss_exceeded(self, equity: float) -> bool:
        risk = self.config.get("risk", {})
        max_daily_loss_pct = float(risk.get("max_daily_loss_pct", 0.0))
        if self.day_start_equity is None:
            return False
        loss = self.day_start_equity - equity
        return loss >= (self.day_start_equity * max_daily_loss_pct)

    def process_scan(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        symbols_data = payload.get("snapshots") or payload.get("symbols") or []
        positions = payload.get("positions", [])
        account = payload.get("account", {})

        if not symbols_data:
            return {"action": "none", "comment": "no_symbols"}

        # Use first symbol tick time as broker time reference
        tick_time = symbols_data[0].get("tick", {}).get("time", 0)
        tick_time_str = str(tick_time)

        if not self._in_session(tick_time):
            for s in symbols_data:
                logger.debug("%s session_closed", s.get("symbol"))
            return {"action": "none", "comment": "session_closed"}

        equity = float(account.get("equity", 0))
        self._update_daily_equity(tick_time, equity)
        if self._daily_loss_exceeded(equity):
            logger.warning("daily_loss_limit_reached")
            return {"action": "none", "comment": "daily_loss_limit"}

        candidates: List[Candidate] = []
        reasons: Dict[str, str] = {}

        for s in symbols_data:
            symbol = s.get("symbol")
            bars = s.get("bars", [])
            if not bars:
                reasons[symbol] = "no_bars"
                logger.debug("%s no_bars", symbol)
                continue

            bar_time = str(bars[0].get("time"))
            if self.last_bar_time.get(symbol) == bar_time:
                reasons[symbol] = "already_processed"
                logger.debug("%s already_processed", symbol)
                continue
            self.last_bar_time[symbol] = bar_time

            tick = s.get("tick", {})
            bid = float(tick.get("bid", 0))
            ask = float(tick.get("ask", 0))
            info = s.get("symbol_info", {}) or s.get("info", {})
            digits = int(info.get("digits", 5))
            point = float(info.get("point", 0.00001))

            if bid <= 0 or ask <= 0:
                reasons[symbol] = "bad_tick"
                logger.debug("%s bad_tick", symbol)
                continue

            spread_price = ask - bid
            pip_size = point * 10 if digits in (5, 3) else point
            spread_pips = spread_price / pip_size if pip_size > 0 else 999.0

            max_spread = float(self.config.get("filters", {}).get("max_spread_pips", 3.0))
            if spread_pips > max_spread:
                reasons[symbol] = "spread_too_wide"
                logger.debug(
                    "%s spread_too_wide spread_pips=%.2f threshold=%.2f bid=%.5f ask=%.5f digits=%d point=%g",
                    symbol,
                    spread_pips,
                    max_spread,
                    bid,
                    ask,
                    digits,
                    point,
                )
                continue

            indicators = compute_indicators(bars, self.config)
            atr_pips = indicators.get("atr", 0.0) / (pip_size if pip_size > 0 else 1e-9)
            indicators["spread_penalty"] = spread_pips / (atr_pips if atr_pips > 0 else 1e-9)
            slope_threshold = float(self.config.get("filters", {}).get("trend_slope_threshold", 0.0))
            if abs(indicators.get("ema_slope", 0.0)) < slope_threshold:
                reasons[symbol] = "weak_trend"
                logger.debug("%s weak_trend", symbol)
                continue

            signal = generate_signal(bars, bid, ask, indicators, self.config)
            if signal.get("action") == "none":
                reasons[symbol] = signal.get("reason", "no_signal")
                logger.debug("%s %s", symbol, reasons[symbol])
                continue

            entry = signal["entry"]
            sl = signal["sl"]
            tp = signal["tp"]
            action = signal["action"]

            features = build_features(
                bars=bars,
                indicators=indicators,
                spread_pips=spread_pips,
                bid=bid,
                ask=ask,
                tick_time_str=tick_time_str,
            )
            ml_prob = None

            # Risk sizing
            tick_size = float(info.get("tick_size", 0))
            tick_value = float(info.get("tick_value", 0))
            min_lot = float(info.get("min_lot", 0.01))
            max_lot = float(info.get("max_lot", 100.0))
            lot_step = float(info.get("lot_step", 0.01))

            loss_per_lot = compute_loss_per_lot(entry, sl, tick_size, tick_value)
            if loss_per_lot <= 0:
                reasons[symbol] = "risk_blocked"
                logger.debug("%s risk_blocked", symbol)
                self.dataset_logger.log_candidate(
                    bar_time,
                    symbol,
                    action,
                    entry,
                    sl,
                    tp,
                    features,
                    ml_prob,
                    "rejected",
                    "risk_blocked",
                )
                continue

            risk_per_trade = float(self.config.get("risk", {}).get("risk_per_trade", 0.005))
            raw_lots = (equity * risk_per_trade) / loss_per_lot
            if raw_lots <= 0:
                reasons[symbol] = "risk_blocked"
                logger.debug("%s risk_blocked", symbol)
                self.dataset_logger.log_candidate(
                    bar_time,
                    symbol,
                    action,
                    entry,
                    sl,
                    tp,
                    features,
                    ml_prob,
                    "rejected",
                    "risk_blocked",
                )
                continue

            # Margin usage cap
            leverage = float(account.get("leverage", 100))
            contract_size = float(info.get("contract_size", 100000))
            max_margin_usage = float(self.config.get("risk", {}).get("max_margin_usage", 0.30))
            capped_lots = margin_cap_volume(entry, contract_size, leverage, max_margin_usage, equity)
            if capped_lots > 0:
                raw_lots = min(raw_lots, capped_lots)

            volume = clamp_volume(raw_lots, min_lot, max_lot, lot_step)
            if volume <= 0 or volume < min_lot:
                reasons[symbol] = "risk_blocked"
                logger.debug("%s risk_blocked", symbol)
                self.dataset_logger.log_candidate(
                    bar_time,
                    symbol,
                    action,
                    entry,
                    sl,
                    tp,
                    features,
                    ml_prob,
                    "rejected",
                    "risk_blocked",
                )
                continue

            # Portfolio checks
            max_open_trades = int(self.config.get("risk", {}).get("max_open_trades", 1))
            if len(positions) >= max_open_trades:
                reasons[symbol] = "risk_blocked"
                logger.debug("%s risk_blocked", symbol)
                self.dataset_logger.log_candidate(
                    bar_time,
                    symbol,
                    action,
                    entry,
                    sl,
                    tp,
                    features,
                    ml_prob,
                    "rejected",
                    "risk_blocked",
                )
                continue

            if self.config.get("risk", {}).get("correlation_block", True):
                if has_correlated_exposure(symbol, positions):
                    reasons[symbol] = "correlation_blocked"
                    logger.debug("%s correlation_blocked", symbol)
                    self.dataset_logger.log_candidate(
                        bar_time,
                        symbol,
                        action,
                        entry,
                        sl,
                        tp,
                        features,
                        ml_prob,
                        "rejected",
                        "correlation_blocked",
                    )
                    continue

            # ML filter (optional)
            if self.config.get("ml", {}).get("enabled", False) and self.model is not None:
                threshold = float(self.config.get("ml", {}).get("threshold", 0.6))
                ordered = [features.get(k, 0.0) for k in self.model_features]
                try:
                    ml_prob = float(self.model.predict_proba([ordered])[0][1])
                except Exception as exc:
                    logger.exception("ml_predict_failed %s", exc)
                    ml_prob = None
                if ml_prob is not None and ml_prob < threshold:
                    reasons[symbol] = "ml_rejected"
                    self.dataset_logger.log_candidate(
                        bar_time,
                        symbol,
                        action,
                        entry,
                        sl,
                        tp,
                        features,
                        ml_prob,
                        "rejected",
                        "ml_rejected",
                    )
                    continue

            score = indicators.get("trend_strength", 0.0) - indicators.get("spread_penalty", 0.0)

            candidates.append(
                Candidate(
                    symbol=symbol,
                    action=action,
                    entry=entry,
                    sl=sl,
                    tp=tp,
                    volume=volume,
                    score=score,
                    features=features,
                    reason="accepted",
                    ml_prob=ml_prob,
                    timestamp=bar_time,
                )
            )

        if not candidates:
            return {"action": "none", "comment": "no_candidates"}

        best = max(candidates, key=lambda c: c.score)
        for c in candidates:
            if c.symbol != best.symbol:
                self.dataset_logger.log_candidate(
                    c.timestamp,
                    c.symbol,
                    c.action,
                    c.entry,
                    c.sl,
                    c.tp,
                    c.features,
                    c.ml_prob,
                    "rejected",
                    "not_best",
                )
        self.dataset_logger.log_candidate(
            best.timestamp,
            best.symbol,
            best.action,
            best.entry,
            best.sl,
            best.tp,
            best.features,
            best.ml_prob,
            "accepted",
            "",
        )

        decision = {
            "action": best.action,
            "symbol": best.symbol,
            "volume": round(best.volume, 4),
            "sl": round(best.sl, 5),
            "tp": round(best.tp, 5),
            "comment": "ema_pullback",
        }
        logger.info("decision %s", decision)
        return decision
