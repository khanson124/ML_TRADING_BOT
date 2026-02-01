# ML Trading Bot (MT5 ↔ Python)

This repo provides a minimal, complete algorithmic trading system that runs entirely on one machine:

**MT5 Expert Advisor (MQL5) → HTTP POST → Local Python server → Strategy/Risk/ML decision → JSON response → EA executes**

The system is designed for small accounts and demos with conservative, high-selectivity defaults.

---

## 1) Quick Start

### 1.1 Create venv + install
```bash
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 1.2 Configure
Edit `config.toml`:
- Symbols, timeframe, bars
- Session hours
- Spread cap
- Risk limits
- `dry_run=true` for safe testing

### 1.3 Run the server
```bash
python -m bot.server --config config.toml
```

### 1.4 MT5 setup
1. Open MT5 → **Tools → Options → Expert Advisors**
2. Add to **Allow WebRequest for listed URL**:
   - `http://127.0.0.1:5001`
3. Open **MetaEditor**, compile `mt5/ForexBotBridge.mq5`
4. Attach EA to one chart (any symbol)
5. Set EA inputs (symbols, timeframe, bars)

### 1.5 Verify dry-run
- Logs should show scans and decisions.
- EA should **not** trade if `dry_run=true`.
- Check `data/trade_candidates.csv` for logged candidates.

---

## 2) Enable Live Trading (after testing)
1. In `config.toml` set:
   ```toml
   [server]
   dry_run = false
   ```
2. Restart the server.
3. Monitor logs carefully.

---

## 3) ML Workflow (optional)
1. Collect data with dry-run or live (safe) trading.
2. Label trades:
   ```bash
   python -m bot.ml.labeler --dataset data/trade_candidates.csv --bars data/bars --out data/labeled_trades.csv
   ```
   - The `data/bars` folder should contain per-symbol CSVs exported from MT5 with columns:
     `time,open,high,low,close` (time format: `YYYY.MM.DD HH:MM:SS`).
3. Train baseline filter model:
   ```bash
   python -m bot.ml.train_filter_model --config config.toml --dataset data/labeled_trades.csv
   ```
4. Enable ML in `config.toml`:
   ```toml
   [ml]
   enabled = true
   threshold = 0.60
   model_path = "models/filter_model.pkl"
   ```

---

## 4) Files
- `bot/server.py` — Flask server + request handling
- `bot/engine.py` — core logic, filters, selection, ML filter
- `bot/strategy_ema_pullback.py` — EMA pullback logic
- `bot/risk.py` — sizing, margin, correlation, daily loss guard
- `bot/ml/features.py` — feature extraction
- `bot/ml/dataset_logger.py` — CSV logging
- `bot/ml/labeler.py` — labeler (TP hit before SL within N bars)
- `bot/ml/train_filter_model.py` — baseline ML filter
- `mt5/ForexBotBridge.mq5` — MT5 EA

---

## 5) Notes & Safety
- Session gate, spread filter, margin cap, and risk checks are **always enforced**.
- ML is **only** a trade-quality filter (accept/reject), never a primary decision engine.
- No martingale, grid, or doubling strategies.

---

## 6) Troubleshooting
- If MT5 cannot reach the server, check WebRequest allowlist and that the server is running.
- If you see “spread_too_wide” or “session_closed”, the filters are working as intended.
- Use `dry_run=true` until you are confident in end-to-end behavior.
