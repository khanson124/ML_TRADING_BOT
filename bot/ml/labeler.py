"""Label trades as 1 if TP hit before SL within N bars, else 0.

This is a runnable prototype and outline for production labeling.
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Dict

import pandas as pd


def load_bars(bars_dir: Path) -> Dict[str, pd.DataFrame]:
    data: Dict[str, pd.DataFrame] = {}
    for path in bars_dir.glob("*.csv"):
        symbol = path.stem.upper()
        df = pd.read_csv(path)
        df = df.sort_values("time").reset_index(drop=True)
        data[symbol] = df
    return data


def label_trade(row: pd.Series, bars: pd.DataFrame, horizon: int) -> int:
    # Find index of the trade time
    try:
        idx = bars.index[bars["time"] == row["timestamp"]][0]
    except Exception:
        return 0

    entry = row.get("entry", None)
    action = row["action"]
    sl = row.get("sl", None)
    tp = row.get("tp", None)

    if entry is None or sl is None or tp is None:
        return 0
    try:
        entry = float(entry)
        sl = float(sl)
        tp = float(tp)
    except Exception:
        return 0

    future = bars.iloc[idx + 1 : idx + 1 + horizon]
    if future.empty:
        return 0

    if action == "buy":
        for _, bar in future.iterrows():
            if bar["low"] <= sl:
                return 0
            if bar["high"] >= tp:
                return 1
    elif action == "sell":
        for _, bar in future.iterrows():
            if bar["high"] >= sl:
                return 0
            if bar["low"] <= tp:
                return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--bars", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--horizon", type=int, default=20)
    args = parser.parse_args()

    df = pd.read_csv(args.dataset)
    bars_data = load_bars(Path(args.bars))

    labels = []
    for _, row in df.iterrows():
        symbol = str(row["symbol"]).upper()
        bars = bars_data.get(symbol)
        if bars is None:
            labels.append(0)
            continue
        labels.append(label_trade(row, bars, args.horizon))

    df["label"] = labels
    df.to_csv(args.out, index=False)
    print(f"labeled dataset saved: {args.out}")


if __name__ == "__main__":
    main()
