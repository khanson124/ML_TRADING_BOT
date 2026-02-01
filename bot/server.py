"""Local HTTP server for MT5 scan requests."""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any, Dict

from flask import Flask, jsonify, request

from .engine import Engine
from .ml.dataset_logger import DatasetLogger

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib


app = Flask(__name__)
logger = logging.getLogger("server")
engine: Engine | None = None


def load_config(path: str) -> Dict[str, Any]:
    with open(path, "rb") as f:
        return tomllib.load(f)


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


@app.post("/scan")
def scan() -> Any:
    assert engine is not None

    raw = request.get_data(cache=False) or b""
    cleaned = raw.strip().rstrip(b"\x00")

    if not cleaned:
        logger.warning("invalid_json empty_body raw_len=%d", len(raw))
        return jsonify({"action": "none", "comment": "invalid_json"}), 200

    try:
        payload = json.loads(cleaned.decode("utf-8", errors="strict"))
    except Exception as e:
        logger.warning(
            "invalid_json %s raw_len=%d cleaned_len=%d head=%r tail=%r",
            e, len(raw), len(cleaned), cleaned[:50], cleaned[-50:]
        )
        return jsonify({"action": "none", "comment": "invalid_json"}), 200

    # ---- Schema handling (IMPORTANT) ----
    # Your EA (from earlier) sends: account, positions, snapshots
    # Your server currently expects: symbols
    # Accept either.
    if not isinstance(payload, dict):
        logger.warning("missing_fields payload_not_dict")
        return jsonify({"action": "none", "comment": "missing_fields"}), 200

    # If payload has snapshots (EA schema), use them as symbols data
    snaps = payload.get("snapshots", []) or []
    if "snapshots" in payload and "symbols" not in payload:
        payload["symbols"] = snaps
        payload["timeframe"] = snaps[0].get("timeframe") if snaps else payload.get("timeframe")
    elif "symbols" in payload:
        symbols_val = payload.get("symbols", [])
        if symbols_val and isinstance(symbols_val[0], str) and snaps:
            payload["symbols"] = snaps

    if "symbols" not in payload or not isinstance(payload.get("symbols"), list):
        logger.warning("missing_fields keys=%s", list(payload.keys()))
        return jsonify({"action": "none", "comment": "missing_fields"}), 200

    summary = {
        "symbols": len(payload.get("symbols", [])),
        "positions": len(payload.get("positions", [])) if isinstance(payload.get("positions"), list) else 0,
        "snapshots": len(payload.get("snapshots", [])) if isinstance(payload.get("snapshots"), list) else 0,
        "timeframe": payload.get("timeframe"),
    }
    logger.info("scan_request %s", summary)

    decision = engine.process_scan(payload)

    if engine.config.get("server", {}).get("dry_run", True):
        logger.info("dry_run decision=%s", decision)
        return jsonify(
            {
                "action": "none",
                "symbol": decision.get("symbol", ""),
                "volume": 0,
                "sl": 0,
                "tp": 0,
                "comment": "dry_run",
            }
        ), 200

    return jsonify(decision), 200


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config.toml")
    args = parser.parse_args()

    config = load_config(args.config)
    setup_logging(config.get("server", {}).get("log_level", "INFO"))

    data_path = config.get("data", {}).get("dataset_path", "data/trade_candidates.csv")
    Path(data_path).parent.mkdir(parents=True, exist_ok=True)

    dataset_logger = DatasetLogger(data_path)

    global engine
    engine = Engine(config=config, dataset_logger=dataset_logger)

    host = config.get("server", {}).get("host", "127.0.0.1")
    port = int(config.get("server", {}).get("port", 5001))

    logger.info("starting server on %s:%s", host, port)
    app.run(host=host, port=port)


if __name__ == "__main__":
    main()
