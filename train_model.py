"""
train_model.py
CLI training & evaluation pipeline for the Durg-Raipur Smart Traffic Engine.

Usage:
    # Train on the corridor CSV dataset (and auto-blend real_traffic_dataset.csv if present):
    python train_model.py

    # Train on a custom CSV dataset:
    python train_model.py --dataset path/to/your_dataset.csv

    # Train exclusively on collected real API data:
    python train_model.py --pure-real --real-dataset real_traffic_dataset.csv
"""

import sys
import argparse

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from ml_predictor import TrafficPredictorEngine, corridor_path_distance_km
from traffic_engine import CORRIDOR_NODES


def main():
    parser = argparse.ArgumentParser(description="Train Traffic & Parking Prediction Models from CSV Dataset")
    parser.add_argument(
        "--dataset",
        type=str,
        default="durg_raipur_corridor_travel.csv",
        help="Path to corridor travel CSV dataset",
    )
    parser.add_argument(
        "--real-dataset",
        type=str,
        default="real_traffic_dataset.csv",
        help="Path to collected real API traffic CSV dataset",
    )
    parser.add_argument(
        "--pure-real",
        action="store_true",
        help="Train ONLY on --real-dataset without baseline historical records",
    )
    parser.add_argument(
        "--model-dir",
        type=str,
        default="models",
        help="Directory to save trained model artifacts",
    )
    args = parser.parse_args()

    print("=" * 68)
    print("[TRAFFIC ENGINE] DURG-RAIPUR PREDICTOR: CSV DATASET TRAINING")
    print("=" * 68)
    print(f"Base Dataset  : {args.dataset}")
    print(f"Real Dataset  : {args.real_dataset} (pure_real={args.pure_real})")
    print(f"Model Output  : {args.model_dir}/")
    print("-" * 68)

    predictor = TrafficPredictorEngine(
        corridor_nodes=CORRIDOR_NODES,
        model_dir=args.model_dir,
        dataset_path=args.dataset,
        real_dataset_path=args.real_dataset,
    )
    predictor.train_models(
        dataset_path=args.dataset,
        real_dataset_path=args.real_dataset,
        pure_real=args.pure_real,
    )
    predictor.save()
    metrics = predictor.metrics

    print("\n" + "=" * 68)
    print("[METRICS REPORT] MODEL PERFORMANCE & ACCURACY EVALUATION")
    print("=" * 68)
    print(f"Total Records Processed   : {metrics['samples_total']:,}")
    print(f"Training Split (80%)      : {metrics['samples_train']:,} samples")
    print(f"Test Split (20%)          : {metrics['samples_test']:,} samples")
    print("-" * 68)
    print(f"Travel Time R2 Score      : {metrics['travel_r2_score']:.4f}  (> 0.95 = high precision)")
    print(f"Travel Time MAE (Minutes) : +/- {metrics['travel_mae_mins']:.2f} mins")
    print(f"Travel Time RMSE          : +/- {metrics['travel_rmse_mins']:.2f} mins")
    print(f"Mean Abs Percentage Error : {metrics['travel_mape_pct']:.2f}%")
    print("-" * 68)
    print(f"Parking Occupancy R2 Score: {metrics['parking_r2_score']:.4f}")
    print(f"Parking MAE               : +/- {metrics['parking_mae_pct']:.2f}%")
    print("=" * 68)

    print("\n[FEATURE IMPORTANCES] Random Forest Weights:")
    for feat, imp in sorted(metrics["feature_importances"].items(), key=lambda x: x[1], reverse=True):
        bar = "#" * max(1, int(imp * 40))
        print(f"  {feat:20s} | {imp*100:5.1f}% | {bar}")

    print("\n" + "=" * 68)
    print("[TEST SCENARIOS] Validation Predictions (Durg -> Raipur):")
    print("=" * 68)
    scenarios = [
        ("Monday Morning Peak", 9, "Monday", "Durg Railway Station", "Naya Raipur (Atal Nagar)"),
        ("Monday Afternoon", 14, "Monday", "Durg Railway Station", "Naya Raipur (Atal Nagar)"),
        ("Friday Evening Rush", 19, "Friday", "Durg Railway Station", "Raipur Railway Station"),
        ("Sunday Night Free Flow", 23, "Sunday", "Durg Railway Station", "Naya Raipur (Atal Nagar)"),
        ("Short Trip (Bhilai -> Tatibandh)", 10, "Wednesday", "Bhilai Steel Plant", "Tatibandh Chowk (Raipur Entry)"),
    ]

    for label, hour, day, orig, dest in scenarios:
        res = predictor.predict(hour=hour, day_of_week_str=day, origin=orig, destination=dest)
        dist_km = corridor_path_distance_km(CORRIDOR_NODES, orig, dest)
        print(f"\nScenario: {label}")
        print(f"  Route: {orig} -> {dest} ({dist_km:.1f} km)")
        print(f"  Predicted Travel Time : {res.predicted_travel_mins:.1f} min (90% CI: {res.travel_mins_low:.1f} - {res.travel_mins_high:.1f} min)")
        print(f"  Congestion Level      : {res.congestion_index:.2f}x ({res.status_label})")
        print(f"  Parking Occupancy     : {res.predicted_parking_pct:.1f}%")

    print("\n" + "=" * 68)
    print(f"[SUCCESS] Model training complete and saved to {args.model_dir}/")
    print("=" * 68)


if __name__ == "__main__":
    main()
