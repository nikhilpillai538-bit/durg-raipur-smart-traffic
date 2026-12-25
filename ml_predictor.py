# ml_predictor.py
"""
Random Forest based travel-time / parking-occupancy forecaster for the
Durg-Bhilai-Raipur corridor (NH-49 / GE Road).

Trains directly from structured CSV datasets (`durg_raipur_corridor_travel.csv`
and/or real collected observations in `real_traffic_dataset.csv`).
"""

import json
import math
import logging
import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, List, Tuple, Dict, Any

import numpy as np
import pandas as pd
import joblib
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score

from traffic_engine import CORRIDOR_NODES, MapplsTrafficEngine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("ml_predictor")

DAYS_MAP = {
    "Monday": 0, "Tuesday": 1, "Wednesday": 2, "Thursday": 3,
    "Friday": 4, "Saturday": 5, "Sunday": 6,
}
DAYS_LIST = list(DAYS_MAP.keys())


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two lat/lon points, in km."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def corridor_path_distance_km(nodes: dict, origin: str, destination: str) -> float:
    """
    Distance along the corridor between two named nodes, summing consecutive
    segment distances if both nodes exist in the ordered corridor.
    """
    merged_nodes = {**nodes, **CORRIDOR_NODES}
    names = list(merged_nodes.keys())
    if origin in names and destination in names:
        i, j = names.index(origin), names.index(destination)
        lo, hi = min(i, j), max(i, j)
        if lo == hi:
            return 1.5
        dist = 0.0
        for k in range(lo, hi):
            a, b = merged_nodes[names[k]], merged_nodes[names[k + 1]]
            dist += haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
        return max(dist, 1.0)

    o, d = merged_nodes.get(origin), merged_nodes.get(destination)
    if o and d:
        return max(haversine_km(o["lat"], o["lon"], d["lat"], d["lon"]) * 1.35, 1.0)
    return 15.0


@dataclass
class TrafficForecast:
    """Mirrors TrafficResult from traffic_engine.py for downstream consumers."""
    origin: str
    destination: str
    target_datetime: str
    predicted_travel_mins: float
    travel_mins_low: float
    travel_mins_high: float
    predicted_parking_pct: float
    congestion_index: float
    status_label: str
    status_color: str
    source: str = "ml_prediction"


class TrafficPredictorEngine:
    FEATURE_COLS = [
        "hour",
        "day_of_week",
        "is_weekend",
        "distance_km",
        "origin_idx",
        "dest_idx",
    ]
    FEATURE_LABELS = [
        "Hour of Day",
        "Day of Week",
        "Is Weekend",
        "Segment Distance (km)",
        "Origin Node",
        "Destination Node",
    ]
    PARKING_COLS = ["hour", "day_of_week", "is_weekend"]

    def __init__(
        self,
        corridor_nodes: dict = CORRIDOR_NODES,
        reference_route: Tuple[str, str] = ("Durg Railway Station", "Naya Raipur (Atal Nagar)"),
        model_dir: str = "models",
        dataset_path: str = "durg_raipur_corridor_travel.csv",
        real_dataset_path: str = "real_traffic_dataset.csv",
    ):
        self.corridor_nodes = corridor_nodes
        self.reference_origin, self.reference_destination = reference_route
        self.reference_distance_km = corridor_path_distance_km(
            corridor_nodes, self.reference_origin, self.reference_destination
        )

        self.model_travel = RandomForestRegressor(
            n_estimators=200,
            max_depth=18,
            min_samples_split=4,
            min_samples_leaf=2,
            random_state=42,
            n_jobs=-1,
        )
        self.model_parking = RandomForestRegressor(
            n_estimators=120,
            max_depth=12,
            min_samples_split=4,
            random_state=42,
            n_jobs=-1,
        )
        self.is_trained = False

        self.model_dir = Path(model_dir)
        self.dataset_path = Path(dataset_path)
        self.real_dataset_path = Path(real_dataset_path)
        self.live_history: List[dict] = []
        self.metrics: Dict[str, Any] = {}
        self.feature_labels = list(self.FEATURE_LABELS)

    def _node_index(self, name: str) -> int:
        names = list(self.corridor_nodes.keys())
        return names.index(name) if name in names else -1

    def _normalize_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Ensures any CSV dataset (generated, real API collected, or user-provided)
        has all required numeric training columns derived cleanly.
        """
        out = df.copy()

        # Parse hour / day_of_week from timestamp if missing
        if "timestamp" in out.columns and ("hour" not in out.columns or "day_of_week" not in out.columns):
            ts = pd.to_datetime(out["timestamp"], errors="coerce")
            if "hour" not in out.columns:
                out["hour"] = ts.dt.hour.fillna(12).astype(int)
            if "day_of_week" not in out.columns:
                out["day_of_week"] = ts.dt.weekday.fillna(0).astype(int)

        if "is_weekend" not in out.columns:
            out["is_weekend"] = (out["day_of_week"].astype(int) >= 5).astype(int)

        if "origin_idx" not in out.columns:
            if "origin" in out.columns:
                out["origin_idx"] = out["origin"].map(self._node_index).fillna(-1).astype(int)
            else:
                out["origin_idx"] = 0

        if "dest_idx" not in out.columns:
            if "destination" in out.columns:
                out["dest_idx"] = out["destination"].map(self._node_index).fillna(-1).astype(int)
            else:
                out["dest_idx"] = len(self.corridor_nodes) - 1

        if "distance_km" not in out.columns:
            if "origin" in out.columns and "destination" in out.columns:
                out["distance_km"] = [
                    round(corridor_path_distance_km(self.corridor_nodes, str(o), str(d)), 2)
                    for o, d in zip(out["origin"], out["destination"])
                ]
            else:
                out["distance_km"] = self.reference_distance_km

        if "parking_occupancy_pct" not in out.columns:
            hours_all = out["hour"].astype(float).values
            out["parking_occupancy_pct"] = np.clip(
                25.0 + (np.sin((hours_all - 12.0) / 3.5) ** 2) * 55.0, 10.0, 96.0
            )

        out = out.dropna(subset=["hour", "day_of_week", "distance_km", "travel_mins"]).reset_index(drop=True)
        return out

    def load_training_dataset(
        self,
        dataset_path: Optional[str] = None,
        real_dataset_path: Optional[str] = None,
        pure_real: bool = False,
    ) -> pd.DataFrame:
        """
        Loads training data from CSV on disk.
        If `pure_real=True`, trains exclusively on `real_dataset_path`.
        Otherwise, loads `dataset_path` (generating it via `generate_sample_data.py`
        if missing) and blends in `real_dataset_path` if available.
        """
        base_csv = Path(dataset_path) if dataset_path else self.dataset_path
        real_csv = Path(real_dataset_path) if real_dataset_path else self.real_dataset_path

        if pure_real:
            if not real_csv.exists():
                raise FileNotFoundError(
                    f"Real dataset not found at {real_csv}. Run collect_real_dataset.py first."
                )
            df_real = self._normalize_dataframe(pd.read_csv(real_csv))
            logger.info("Loaded %d pure real records from %s", len(df_real), real_csv)
            return df_real

        if not base_csv.exists():
            logger.info("Base dataset %s not found. Generating corridor dataset...", base_csv)
            from generate_sample_data import generate_corridor_datasets
            generate_corridor_datasets(output_dir=str(base_csv.parent if str(base_csv.parent) else "."))

        df_base = self._normalize_dataframe(pd.read_csv(base_csv))
        logger.info("Loaded %d corridor dataset records from %s", len(df_base), base_csv)

        if real_csv.exists():
            df_real_raw = pd.read_csv(real_csv)
            if len(df_real_raw) > 0:
                df_real = self._normalize_dataframe(df_real_raw)
                # Give real-world observations extra weight when blending with baseline
                repeat = max(1, min(15, len(df_base) // max(len(df_real), 1) // 10))
                df_base = pd.concat([df_base] + [df_real] * repeat, ignore_index=True)
                logger.info("Blended %d real rows (x%d weight) from %s", len(df_real), repeat, real_csv)

        return df_base

    def train_models(
        self,
        extra_X: Optional[pd.DataFrame] = None,
        extra_y_travel: Optional[np.ndarray] = None,
        dataset_path: Optional[str] = None,
        real_dataset_path: Optional[str] = None,
        pure_real: bool = False,
    ) -> Tuple[float, float]:
        """Trains both Travel Time and Parking Random Forest models from CSV dataset."""
        df = self.load_training_dataset(
            dataset_path=dataset_path,
            real_dataset_path=real_dataset_path,
            pure_real=pure_real,
        )

        X = df[self.FEATURE_COLS].copy()
        y_travel = df["travel_mins"].astype(float).values
        y_parking = df["parking_occupancy_pct"].astype(float).values

        if extra_X is not None and extra_y_travel is not None and len(extra_X) > 0:
            extra_norm = extra_X.copy()
            for col in self.FEATURE_COLS:
                if col not in extra_norm.columns:
                    extra_norm[col] = -1
            extra_norm = extra_norm[self.FEATURE_COLS]
            repeat = max(1, len(X) // max(len(extra_norm), 1) // 20)
            X = pd.concat([X] + [extra_norm] * repeat, ignore_index=True)
            y_travel = np.concatenate([y_travel] + [extra_y_travel] * repeat)

        X_train, X_test, y_tr_train, y_tr_test = train_test_split(
            X, y_travel, test_size=0.2, random_state=42
        )
        self.model_travel.fit(X_train, y_tr_train)
        preds_tr = self.model_travel.predict(X_test)

        mae_travel = round(float(mean_absolute_error(y_tr_test, preds_tr)), 2)
        rmse_travel = round(float(root_mean_squared_error(y_tr_test, preds_tr)), 2)
        r2_travel = round(float(r2_score(y_tr_test, preds_tr)), 4)
        mape_travel = round(
            float(np.mean(np.abs((y_tr_test - preds_tr) / np.maximum(y_tr_test, 1.0))) * 100), 2
        )

        X_park = df[self.PARKING_COLS]
        Xp_train, Xp_test, yp_train, yp_test = train_test_split(
            X_park, y_parking, test_size=0.2, random_state=42
        )
        self.model_parking.fit(Xp_train, yp_train)
        preds_pk = self.model_parking.predict(Xp_test)
        mae_parking = round(float(mean_absolute_error(yp_test, preds_pk)), 2)
        r2_parking = round(float(r2_score(yp_test, preds_pk)), 4)

        importances = {
            col: round(float(val), 4)
            for col, val in zip(self.FEATURE_COLS, self.model_travel.feature_importances_)
        }

        self.is_trained = True
        self.metrics = {
            "samples_total": int(len(X)),
            "samples_train": int(len(X_train)),
            "samples_test": int(len(X_test)),
            "travel_mae_mins": mae_travel,
            "travel_rmse_mins": rmse_travel,
            "travel_r2_score": r2_travel,
            "travel_mape_pct": mape_travel,
            "parking_mae_pct": mae_parking,
            "parking_r2_score": r2_parking,
            "feature_importances": importances,
        }
        logger.info(
            "Training complete (%d samples). Travel R2=%.4f, MAE=±%.2f min | Parking R2=%.4f, MAE=±%.2f%%",
            len(X), r2_travel, mae_travel, r2_parking, mae_parking,
        )
        return mae_travel, mae_parking

    def save(self, name: str = "traffic_predictor") -> None:
        self.model_dir.mkdir(parents=True, exist_ok=True)
        joblib.dump(self.model_travel, self.model_dir / f"{name}_travel.joblib", compress=3)
        joblib.dump(self.model_parking, self.model_dir / f"{name}_parking.joblib", compress=3)
        with open(self.model_dir / "model_metrics.json", "w", encoding="utf-8") as f:
            json.dump(self.metrics, f, indent=2)
        logger.info("Models & metrics saved to %s/", self.model_dir)

    def load(self, name: str = "traffic_predictor") -> bool:
        travel_path = self.model_dir / f"{name}_travel.joblib"
        parking_path = self.model_dir / f"{name}_parking.joblib"
        metrics_path = self.model_dir / "model_metrics.json"
        if travel_path.exists() and parking_path.exists():
            try:
                loaded_travel = joblib.load(travel_path)
                # Ensure loaded model feature count matches current schema
                if getattr(loaded_travel, "n_features_in_", len(self.FEATURE_COLS)) != len(self.FEATURE_COLS):
                    logger.info("Saved model feature schema differs; triggering fresh retrain.")
                    return False
                self.model_travel = loaded_travel
                self.model_parking = joblib.load(parking_path)
                if metrics_path.exists():
                    with open(metrics_path, "r", encoding="utf-8") as f:
                        self.metrics = json.load(f)
                self.is_trained = True
                logger.info("Loaded existing models from %s/", self.model_dir)
                return True
            except Exception as e:
                logger.warning("Failed to load models: %s", e)
        return False

    def sync_with_live_engine(self, engine: MapplsTrafficEngine, retrain: bool = True) -> int:
        snapshot = engine.fetch_corridor_snapshot(self.corridor_nodes)
        now = datetime.datetime.now()

        new_samples = 0
        for seg_name, result in snapshot.items():
            origin, destination = [s.strip() for s in seg_name.split("->")]
            dist_km = corridor_path_distance_km(self.corridor_nodes, origin, destination)
            self.live_history.append({
                "hour": now.hour,
                "day_of_week": now.weekday(),
                "is_weekend": int(now.weekday() >= 5),
                "distance_km": round(dist_km, 2),
                "origin_idx": self._node_index(origin),
                "dest_idx": self._node_index(destination),
                "travel_mins": result.live_mins,
            })
            new_samples += 1

        if retrain and self.live_history:
            live_df = pd.DataFrame(self.live_history)
            self.train_models(
                extra_X=live_df[self.FEATURE_COLS],
                extra_y_travel=live_df["travel_mins"].values,
            )
        return new_samples

    def _predict_with_confidence(self, model: RandomForestRegressor, input_row: pd.DataFrame) -> Tuple[float, float, float]:
        row_values = input_row.values
        tree_preds = np.array([tree.predict(row_values)[0] for tree in model.estimators_])
        mean = float(tree_preds.mean())
        low = float(np.percentile(tree_preds, 5))
        high = float(np.percentile(tree_preds, 95))
        return round(mean, 1), round(low, 1), round(high, 1)

    def predict(
        self,
        hour: int,
        day_of_week_str: str = "Monday",
        origin: Optional[str] = None,
        destination: Optional[str] = None,
    ) -> TrafficForecast:
        if not self.is_trained:
            if not self.load():
                self.train_models()
                self.save()

        origin = origin or self.reference_origin
        destination = destination or self.reference_destination
        dist_km = round(corridor_path_distance_km(self.corridor_nodes, origin, destination), 2)
        avg_speed_kmh = 46.0 if dist_km >= 15.0 else 42.0
        free_flow_mins = max(round((dist_km / avg_speed_kmh) * 60.0, 1), 3.0)

        day_num = DAYS_MAP.get(day_of_week_str, 0)
        is_wknd = int(day_num >= 5)
        o_idx = self._node_index(origin)
        d_idx = self._node_index(destination)

        travel_input = pd.DataFrame(
            [[hour, day_num, is_wknd, dist_km, o_idx, d_idx]],
            columns=self.FEATURE_COLS,
        )
        parking_input = pd.DataFrame(
            [[hour, day_num, is_wknd]], columns=self.PARKING_COLS
        )

        pred_travel, low, high = self._predict_with_confidence(self.model_travel, travel_input)
        pred_parking = round(float(self.model_parking.predict(parking_input)[0]), 1)

        congestion_index = round(pred_travel / max(free_flow_mins, 1.0), 2)
        status_label, status_color = MapplsTrafficEngine.classify_congestion(congestion_index)

        target_repr = f"{day_of_week_str} @ {hour:02d}:00"
        return TrafficForecast(
            origin=origin,
            destination=destination,
            target_datetime=target_repr,
            predicted_travel_mins=pred_travel,
            travel_mins_low=low,
            travel_mins_high=high,
            predicted_parking_pct=pred_parking,
            congestion_index=congestion_index,
            status_label=status_label,
            status_color=status_color,
            source="ml_prediction",
        )

    def predict_for_future_datetime(
        self,
        target_dt: datetime.datetime,
        origin: Optional[str] = None,
        destination: Optional[str] = None,
    ) -> TrafficForecast:
        day_name = DAYS_LIST[target_dt.weekday()]
        forecast = self.predict(target_dt.hour, day_name, origin, destination)
        forecast.target_datetime = target_dt.strftime("%A, %d %b %Y @ %H:%M")
        return forecast

    def predict_next_weekday(
        self,
        weekday_name: str,
        hour: int,
        minute: int = 0,
        origin: Optional[str] = None,
        destination: Optional[str] = None,
        from_dt: Optional[datetime.datetime] = None,
    ) -> TrafficForecast:
        if weekday_name not in DAYS_MAP:
            raise ValueError(f"Unknown weekday: {weekday_name!r}")

        now = from_dt or datetime.datetime.now()
        target_weekday = DAYS_MAP[weekday_name]
        days_ahead = (target_weekday - now.weekday()) % 7
        candidate = (now + datetime.timedelta(days=days_ahead)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        if candidate <= now:
            candidate += datetime.timedelta(days=7)

        return self.predict_for_future_datetime(candidate, origin, destination)

    def predict_full_corridor(
        self, hour: int, day_of_week_str: str
    ) -> List[TrafficForecast]:
        names = list(self.corridor_nodes.keys())
        return [
            self.predict(hour, day_of_week_str, o, d)
            for o, d in zip(names[:-1], names[1:])
        ]


if __name__ == "__main__":
    predictor = TrafficPredictorEngine()
    mae_t, mae_p = predictor.train_models()
    predictor.save()
    print("=== MODEL TRAINING COMPLETE ===")
    print(f"Travel Time R2: {predictor.metrics['travel_r2_score']} | MAE: ±{mae_t} mins | Parking MAE: ±{mae_p}%")
    f = predictor.predict(hour=9, day_of_week_str="Monday")
    print(f"Sample Prediction (Mon 9AM): {f.predicted_travel_mins}m ({f.status_label})")
