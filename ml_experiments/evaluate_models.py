"""Unified evaluation of all 5 regression models (with and without G1/G2 leakage)."""

import argparse
import os
import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from ml_experiments.inspect_dataset import DEFAULT_CSV, load_uci_dataset
from ml_experiments.train_models import OUTPUT_DIR, train_experiment


def evaluate_models_for_dataframe(df: pd.DataFrame, output_dir: str = OUTPUT_DIR) -> dict:
    """Run both experiments (with_g1_g2 and without_g1_g2) and save comparison tables."""
    os.makedirs(output_dir, exist_ok=True)
    all_results = {}

    for include_flag in (True, False):
        exp_tag = "with_g1_g2" if include_flag else "without_g1_g2"
        scenario = (
            "Late-term prediction using prior term grades G1 and G2"
            if include_flag
            else "Early-semester prediction WITHOUT G1 and G2 (no prior-grade leakage)"
        )
        trained, _, X_test, _, y_test = train_experiment(df, include_g1_g2=include_flag, output_dir=output_dir)

        rows = []
        for model_name, pipe in trained.items():
            preds = pipe.predict(X_test)
            mae = float(mean_absolute_error(y_test, preds))
            rmse = float(np.sqrt(mean_squared_error(y_test, preds)))
            r2 = float(r2_score(y_test, preds))
            rows.append(
                {
                    "Experiment": exp_tag,
                    "Model": model_name,
                    "MAE": round(mae, 4),
                    "RMSE": round(rmse, 4),
                    "R2": round(r2, 4),
                }
            )

        table = pd.DataFrame(rows).sort_values(by="RMSE", ascending=True).reset_index(drop=True)
        csv_out = os.path.join(output_dir, f"comparison_{exp_tag}.csv")
        table.to_csv(csv_out, index=False)

        best_model_name = table.iloc[0]["Model"]
        best_pipe = trained[best_model_name]
        best_path = os.path.join(output_dir, f"best_model_{exp_tag}.joblib")
        joblib.dump(best_pipe, best_path)

        all_results[exp_tag] = {
            "scenario": scenario,
            "table": table,
            "best_model_name": best_model_name,
            "best_model_path": best_path,
            "csv_path": csv_out,
        }

    return all_results


def main():
    parser = argparse.ArgumentParser(description="Evaluate 5 regression models on UCI Student Performance Dataset")
    parser.add_argument("--csv", default=DEFAULT_CSV)
    args = parser.parse_args()

    df = load_uci_dataset(args.csv)
    results = evaluate_models_for_dataframe(df)

    for tag, info in results.items():
        print(f"\n=== Experiment: {tag} ===")
        print(f"Scenario: {info['scenario']}")
        print(info["table"].to_string(index=False))
        print(f"Selected Best Model (lowest RMSE): {info['best_model_name']}")
        print(f"Saved comparison table to: {info['csv_path']}")


if __name__ == "__main__":
    main()
