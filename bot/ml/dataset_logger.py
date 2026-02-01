"""Append-only CSV logger for candidate trades."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, Optional


class DatasetLogger:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._header_written = self.path.exists()

    def _write_header(self, fieldnames: list[str]) -> None:
        with self.path.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
        self._header_written = True

    def log_candidate(
        self,
        timestamp: str,
        symbol: str,
        action: str,
        entry: float,
        sl: float,
        tp: float,
        features: Dict[str, float],
        ml_prob: Optional[float],
        decision: str,
        reason: str,
    ) -> None:
        row = {
            "timestamp": timestamp,
            "symbol": symbol,
            "action": action,
            "entry": entry,
            "sl": sl,
            "tp": tp,
            "ml_prob": ml_prob if ml_prob is not None else "",
            "decision": decision,
            "reason": reason,
        }
        for k, v in features.items():
            row[f"f_{k}"] = v

        fieldnames = list(row.keys())
        if not self._header_written:
            self._write_header(fieldnames)

        with self.path.open("a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writerow(row)
