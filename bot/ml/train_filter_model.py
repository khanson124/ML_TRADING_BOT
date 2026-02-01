"""Train baseline ML filter model with walk-forward split."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import List

import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib


def load_config(path: str) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def walk_forward_split(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    df = df.sort_values("timestamp")
    n = len(df)
    train_end = int(n * 0.6)
    val_end = int(n * 0.8)
    return df.iloc[:train_end], df.iloc[train_end:val_end], df.iloc[val_end:]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--dataset", required=True)
    args = parser.parse_args()

    config = load_config(args.config)
    df = pd.read_csv(args.dataset)
    df = df.dropna(subset=["label"])

    feature_cols: List[str] = [c for c in df.columns if c.startswith("f_")]

    train_df, val_df, test_df = walk_forward_split(df)

    X_train, y_train = train_df[feature_cols], train_df["label"]
    X_val, y_val = val_df[feature_cols], val_df["label"]
    X_test, y_test = test_df[feature_cols], test_df["label"]

    models = {
        "logreg": LogisticRegression(max_iter=1000),
        "rf": RandomForestClassifier(n_estimators=200, random_state=42),
    }

    best_model = None
    best_name = None
    best_score = -1

    for name, model in models.items():
        model.fit(X_train, y_train)
        score = model.score(X_val, y_val)
        if score > best_score:
            best_score = score
            best_model = model
            best_name = name

    print(f"best model: {best_name} (val acc={best_score:.3f})")
    print("test report:")
    print(classification_report(y_test, best_model.predict(X_test)))

    # Expected value proxy using model probabilities and strategy RR
    rr = float(config.get("strategy", {}).get("rr", 2.0))
    probs = best_model.predict_proba(X_test)[:, 1]
    ev_proxy = (probs * rr - (1 - probs)).mean()
    print(f"expected_value_proxy={ev_proxy:.4f}")

    model_path = config.get("ml", {}).get("model_path", "models/filter_model.pkl")
    Path(model_path).parent.mkdir(parents=True, exist_ok=True)

    joblib.dump({"model": best_model, "features": feature_cols}, model_path)
    print(f"saved model: {model_path}")


if __name__ == "__main__":
    main()
