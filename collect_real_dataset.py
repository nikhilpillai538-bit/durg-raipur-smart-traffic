"""
collect_real_dataset.py
Collects real-time corridor traffic observations using MapplsTrafficEngine
and appends them to `real_traffic_dataset.csv` for genuine ML model training.

Usage:
    # 1. Put MAPPLS_API_KEY=... in .env (or set $env:MAPPLS_API_KEY="...")
    # 2. Capture one live snapshot & train:
    python collect_real_dataset.py --once --require-api --auto-train

    # 3. Collect continuously every 15 minutes (900s) for 24 rounds (6 hours):
    python collect_real_dataset.py --interval 900 --loops 24 --require-api --auto-train

    # 4. Check collected real dataset status:
    python collect_real_dataset.py --status
"""

import os
import sys
import time
import argparse
import datetime
from pathlib import Path
from typing import Dict, Optional

import pandas as pd
import requests

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from traffic_engine import CORRIDOR_NODES, MapplsTrafficEngine, TrafficResult
from parking_spots import PARKING_HUBS
from parking_generator import ParkingMockGenerator
from generate_sample_data import corridor_distance_km, DAYS_LIST

DEFAULT_REAL_CSV = "real_traffic_dataset.csv"


def get_tracked_routes() -> list:
    names = list(CORRIDOR_NODES.keys())
    routes = [(names[i], names[i + 1]) for i in range(len(names) - 1)]
    routes.extend([
        ("Durg Railway Station", "Naya Raipur (Atal Nagar)"),
        ("Durg Railway Station", "Raipur Railway Station"),
        ("Durg Railway Station", "Tatibandh Chowk (Raipur Entry)"),
        ("Bhilai Steel Plant", "Raipur Railway Station"),
        ("Tatibandh Chowk (Raipur Entry)", "Telibandha Lake (VIP Road)"),
    ])
    return routes


def fetch_corridor_weather() -> str:
    """Best-effort live weather lookup for Durg-Raipur corridor via Open-Meteo."""
    try:
        resp = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={"latitude": 21.215, "longitude": 81.480, "current_weather": "true"},
            timeout=2.5,
        )
        if resp.ok:
            code = resp.json().get("current_weather", {}).get("weathercode", 0)
            if code in (0, 1):
                return "Clear"
            if code in (2, 3, 45, 48):
                return "Cloudy"
            if code >= 51:
                return "Rainy"
    except Exception:
        pass
    return "Unknown"


def log_snapshot_results_to_csv(
    results_by_route: Dict[str, TrafficResult],
    output_csv: str = DEFAULT_REAL_CSV,
    parking_pct: Optional[float] = None,
    weather: str = "Unknown",
    only_real_api: bool = True,
) -> int:
    """
    Saves a dictionary of {'Origin -> Destination': TrafficResult} into CSV.
    Used both by CLI collector and passively by app.py when Mappls API is active.
    """
    now = datetime.datetime.now()
    hour = now.hour
    day_num = now.weekday()
    day_name = DAYS_LIST[day_num]
    is_weekend = int(day_num >= 5)
    is_peak = int((8 <= hour <= 11) or (17 <= hour <= 20))

    names = list(CORRIDOR_NODES.keys())
    node_index = {name: idx for idx, name in enumerate(names)}

    if parking_pct is None:
        df_park = ParkingMockGenerator(PARKING_HUBS).fetch_snapshot(target_time=now)
        parking_pct = round(float(df_park["occupancy_pct"].mean()), 1)

    rows = []
    for seg_name, res in results_by_route.items():
        if only_real_api and res.source != "mappls_api":
            continue
        if "->" not in seg_name:
            continue
        orig, dest = [p.strip() for p in seg_name.split("->", 1)]
        if orig not in node_index or dest not in node_index:
            continue

        dist_km = corridor_distance_km(CORRIDOR_NODES, orig, dest)
        rows.append({
            "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
            "origin": orig,
            "destination": dest,
            "origin_idx": node_index[orig],
            "dest_idx": node_index[dest],
            "distance_km": dist_km,
            "hour": hour,
            "day_of_week": day_num,
            "day_name": day_name,
            "is_weekend": is_weekend,
            "is_peak_hour": is_peak,
            "weather": weather,
            "free_flow_mins": res.free_flow_mins,
            "travel_mins": res.live_mins,
            "congestion_index": res.congestion_index,
            "status_label": res.status_label,
            "parking_occupancy_pct": parking_pct,
            "source": res.source,
        })

    if not rows:
        return 0

    df_new = pd.DataFrame(rows)
    out_path = Path(output_csv)
    write_header = not out_path.exists() or out_path.stat().st_size == 0
    df_new.to_csv(out_path, mode="a", header=write_header, index=False)
    return len(rows)


def collect_snapshot(
    engine: MapplsTrafficEngine,
    parking_gen: ParkingMockGenerator,
    output_csv: str,
    require_api: bool = False,
    verbose: bool = True,
) -> int:
    now = datetime.datetime.now()
    df_park = parking_gen.fetch_snapshot(target_time=now)
    avg_parking_pct = round(float(df_park["occupancy_pct"].mean()), 1)
    weather = fetch_corridor_weather()

    results_by_route: Dict[str, TrafficResult] = {}
    for orig, dest in get_tracked_routes():
        o_c, d_c = CORRIDOR_NODES[orig], CORRIDOR_NODES[dest]
        res = engine.fetch_live_travel_time(o_c["lat"], o_c["lon"], d_c["lat"], d_c["lon"], use_cache=False)

        if require_api and res.source != "mappls_api":
            if verbose:
                print(f"[SKIP] {orig} -> {dest}: source={res.source} (strict --require-api enabled)")
            continue

        if verbose:
            print(
                f"  {orig:32s} -> {dest:32s} | "
                f"{res.live_mins:5.1f}m (FF: {res.free_flow_mins:5.1f}m) | "
                f"{res.congestion_index:.2f}x | {res.source}"
            )
        results_by_route[f"{orig} -> {dest}"] = res

    return log_snapshot_results_to_csv(
        results_by_route,
        output_csv=output_csv,
        parking_pct=avg_parking_pct,
        weather=weather,
        only_real_api=require_api,
    )


def auto_retrain_from_real(
    real_csv: str,
    pure_real_threshold: int = 360,
    min_unique_hours: int = 18,
) -> None:
    from ml_predictor import TrafficPredictorEngine

    p = Path(real_csv)
    if not p.exists():
        return
    df_real = pd.read_csv(p)
    unique_hours = int(df_real["hour"].nunique()) if "hour" in df_real.columns else 0
    use_pure = len(df_real) >= pure_real_threshold and unique_hours >= min_unique_hours

    predictor = TrafficPredictorEngine(
        corridor_nodes=CORRIDOR_NODES,
        real_dataset_path=real_csv,
    )
    predictor.train_models(real_dataset_path=real_csv, pure_real=use_pure)
    predictor.save()
    mode_label = "PURE REAL" if use_pure else f"BLENDED (Baseline + {len(df_real)} Real rows, {unique_hours}/24 hrs)"
    print(
        f"[AUTO-TRAIN:{mode_label}] R2={predictor.metrics['travel_r2_score']:.4f}, "
        f"MAE=+/-{predictor.metrics['travel_mae_mins']:.2f} min "
        f"(total training samples={predictor.metrics['samples_total']:,})"
    )


def print_status(csv_path: str) -> None:
    p = Path(csv_path)
    if not p.exists():
        print(f"[INFO] No real dataset file found at: {csv_path}")
        print("1) Set MAPPLS_API_KEY in .env")
        print("2) Run: python collect_real_dataset.py --once --require-api --auto-train")
        return

    df = pd.read_csv(p)
    print("=" * 65)
    print(f"REAL DATASET STATUS: {csv_path}")
    print("=" * 65)
    print(f"Total rows collected : {len(df):,}")
    if "source" in df.columns:
        print("Rows by source:")
        for src, cnt in df["source"].value_counts().items():
            print(f"  - {src}: {cnt:,}")
    if "hour" in df.columns:
        print(f"Unique hours covered : {df['hour'].nunique()} / 24")
    if "day_name" in df.columns:
        print(f"Days covered         : {', '.join(df['day_name'].astype(str).unique())}")
    if "timestamp" in df.columns and len(df) > 0:
        print(f"First record         : {df['timestamp'].iloc[0]}")
        print(f"Latest record        : {df['timestamp'].iloc[-1]}")
    print("=" * 65)


def main():
    parser = argparse.ArgumentParser(description="Collect real corridor traffic data into CSV")
    parser.add_argument("--output", type=str, default=DEFAULT_REAL_CSV, help="Output CSV file")
    parser.add_argument("--api-key", type=str, default=None, help="Mappls REST API key (or set in .env)")
    parser.add_argument("--once", action="store_true", help="Collect a single snapshot and exit")
    parser.add_argument("--interval", type=int, default=900, help="Seconds between polls (default: 900s = 15m)")
    parser.add_argument("--loops", type=int, default=1, help="Number of polling rounds (0 = infinite)")
    parser.add_argument("--require-api", action="store_true", help="Only save rows when live Mappls API succeeds")
    parser.add_argument("--auto-train", action="store_true", help="Retrain ML models after collecting real data")
    parser.add_argument("--status", action="store_true", help="Print dataset summary and exit")
    args = parser.parse_args()

    if args.status:
        print_status(args.output)
        return

    engine = MapplsTrafficEngine(api_key=args.api_key or os.environ.get("MAPPLS_API_KEY"))
    parking_gen = ParkingMockGenerator(PARKING_HUBS)

    if args.require_api and not engine._has_valid_key():
        print("[ERROR] --require-api specified, but no valid MAPPLS_API_KEY was found.")
        print("Open .env in this folder and set: MAPPLS_API_KEY=your_actual_mappls_key")
        print("Or run in PowerShell: $env:MAPPLS_API_KEY='your_actual_mappls_key'")
        sys.exit(1)

    rounds = 1 if args.once else args.loops
    iteration = 0
    while rounds == 0 or iteration < rounds:
        iteration += 1
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"\n[{ts}] Polling corridor routes (Round {iteration})...")
        saved = collect_snapshot(engine, parking_gen, args.output, require_api=args.require_api)
        print(f"[{ts}] Saved {saved} observations -> {args.output}")

        if args.auto_train and saved > 0:
            auto_retrain_from_real(args.output)

        if rounds == 0 or iteration < rounds:
            print(f"Waiting {args.interval}s before next poll...")
            time.sleep(args.interval)

    print_status(args.output)


if __name__ == "__main__":
    main()
