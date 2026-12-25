"""
generate_sample_data.py
Generates structured, corridor-aligned historical traffic and travel-time CSV datasets
for the Durg-Bhilai-Raipur corridor (NH-49 / GE Road) using the exact CORRIDOR_NODES
defined in traffic_engine.py.
"""

import math
import os
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
from traffic_engine import CORRIDOR_NODES

DAYS_MAP = {
    "Monday": 0, "Tuesday": 1, "Wednesday": 2, "Thursday": 3,
    "Friday": 4, "Saturday": 5, "Sunday": 6,
}
DAYS_LIST = list(DAYS_MAP.keys())


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two coordinates in kilometers."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def corridor_distance_km(nodes: dict, origin: str, destination: str) -> float:
    """Calculates route distance along the ordered corridor nodes."""
    names = list(nodes.keys())
    if origin in names and destination in names:
        i, j = names.index(origin), names.index(destination)
        lo, hi = min(i, j), max(i, j)
        if lo == hi:
            return 1.5
        total = 0.0
        for k in range(lo, hi):
            a, b = nodes[names[k]], nodes[names[k + 1]]
            total += haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
        return round(max(total, 1.2), 2)

    o, d = nodes.get(origin), nodes.get(destination)
    if o and d:
        return round(max(haversine_km(o["lat"], o["lon"], d["lat"], d["lon"]) * 1.35, 1.2), 2)
    return 15.0


def generate_corridor_datasets(output_dir: str = ".", days_count: int = 60) -> None:
    np.random.seed(42)
    start_date = datetime(2026, 6, 1, 0, 0)
    total_hours = 24 * days_count

    node_names = list(CORRIDOR_NODES.keys())
    node_index = {name: idx for idx, name in enumerate(node_names)}

    # Key bottleneck weights along NH-49 / GE Road
    bottleneck_weights = {
        "Tatibandh Chowk (Raipur Entry)": 1.32,
        "Amanaka Flyover Raipur": 1.24,
        "GE Road Charoda": 1.18,
        "Raipur Clock Tower": 1.22,
        "AIIMS Raipur": 1.16,
        "Raipur Railway Station": 1.20,
    }

    # All consecutive segments + key multi-segment commuter routes
    route_pairs = [(node_names[i], node_names[i + 1]) for i in range(len(node_names) - 1)]
    route_pairs.extend([
        ("Durg Railway Station", "Naya Raipur (Atal Nagar)"),
        ("Durg Railway Station", "Raipur Railway Station"),
        ("Durg Railway Station", "Tatibandh Chowk (Raipur Entry)"),
        ("Durg Railway Station", "Raipur Airport (Swami Vivekananda)"),
        ("Bhilai Steel Plant", "Raipur Railway Station"),
        ("Bhilai Steel Plant", "Telibandha Lake (VIP Road)"),
        ("GE Road Charoda", "Raipur Clock Tower"),
        ("Tatibandh Chowk (Raipur Entry)", "Telibandha Lake (VIP Road)"),
        ("Tatibandh Chowk (Raipur Entry)", "Naya Raipur (Atal Nagar)"),
        ("Raipur Railway Station", "Raipur Airport (Swami Vivekananda)"),
    ])

    # Precompute static route geometry & bottleneck multiplier
    route_meta = []
    for orig, dest in route_pairs:
        dist_km = corridor_distance_km(CORRIDOR_NODES, orig, dest)
        i, j = node_index[orig], node_index[dest]
        lo, hi = min(i, j), max(i, j)
        passed_nodes = node_names[lo : hi + 1]
        bn_factor = max([bottleneck_weights.get(n, 1.0) for n in passed_nodes])
        # Multi-segment highway stretches average slightly higher speed than pure city segments
        avg_speed_kmh = 46.0 if dist_km >= 15.0 else 42.0
        free_flow_mins = round(max((dist_km / avg_speed_kmh) * 60.0, 3.0), 1)
        route_meta.append((orig, dest, i, j, dist_km, free_flow_mins, bn_factor))

    weather_options = ["Clear", "Rainy", "Cloudy"]
    weather_probs = [0.75, 0.15, 0.10]

    travel_records = []
    for h in range(total_hours):
        current_time = start_date + timedelta(hours=h)
        hour = current_time.hour
        day_num = current_time.weekday()
        day_name = DAYS_LIST[day_num]
        is_weekend = int(day_num >= 5)
        is_peak = int((8 <= hour <= 11) or (17 <= hour <= 20))

        weather = np.random.choice(weather_options, p=weather_probs)
        weather_mult = 1.18 if weather == "Rainy" else (1.04 if weather == "Cloudy" else 1.0)

        # Continuous diurnal congestion curve
        morning_bump = math.exp(-((hour - 9.5) ** 2) / 4.5) * (0.48 if not is_weekend else 0.18)
        evening_bump = math.exp(-((hour - 18.5) ** 2) / 5.5) * (0.58 if not is_weekend else 0.30)
        midday_bump = 0.12 if 12 <= hour <= 16 else 0.0
        weekend_relief = -0.10 if (is_weekend and not (17 <= hour <= 21)) else 0.0

        # Parking occupancy curve
        parking_base = 25.0 + (math.sin((hour - 12) / 3.5) ** 2) * 55.0
        if is_weekend and 16 <= hour <= 21:
            parking_base += 12.0

        for orig, dest, o_idx, d_idx, dist_km, free_flow_mins, bn_factor in route_meta:
            # Directional morning bias towards Raipur, evening bias back towards Bhilai/Durg
            dir_factor = 1.0
            if 8 <= hour <= 11 and d_idx > o_idx:
                dir_factor = 1.06
            elif 17 <= hour <= 20 and d_idx < o_idx:
                dir_factor = 1.06

            congestion_mult = (1.0 + morning_bump + evening_bump + midday_bump + weekend_relief)
            congestion_mult = max(0.95, congestion_mult)
            # Bottlenecks amplify mostly during peak/midday hours
            effective_bn = 1.0 + (bn_factor - 1.0) * min(1.0, (morning_bump + evening_bump + midday_bump) * 1.4)

            noise = float(np.random.normal(0, free_flow_mins * 0.035))
            travel_mins = round(
                max(free_flow_mins * 0.92, free_flow_mins * congestion_mult * effective_bn * dir_factor * weather_mult + noise),
                1,
            )
            cong_index = round(travel_mins / max(free_flow_mins, 1.0), 2)

            if cong_index >= 1.35:
                status_label = "PEAK / HEAVY TRAFFIC"
            elif cong_index >= 1.15:
                status_label = "MODERATE TRAFFIC"
            else:
                status_label = "NORMAL / SMOOTH FLOW"

            parking_occ = round(float(np.clip(parking_base + np.random.normal(0, 2.8), 10.0, 96.0)), 1)

            travel_records.append({
                "timestamp": current_time.strftime("%Y-%m-%d %H:00"),
                "origin": orig,
                "destination": dest,
                "origin_idx": o_idx,
                "dest_idx": d_idx,
                "distance_km": dist_km,
                "hour": hour,
                "day_of_week": day_num,
                "day_name": day_name,
                "is_weekend": is_weekend,
                "is_peak_hour": is_peak,
                "weather": weather,
                "free_flow_mins": free_flow_mins,
                "travel_mins": travel_mins,
                "congestion_index": cong_index,
                "status_label": status_label,
                "parking_occupancy_pct": parking_occ,
                "source": "corridor_historical_sim",
            })

    df_travel = pd.DataFrame(travel_records)
    travel_csv_path = os.path.join(output_dir, "durg_raipur_corridor_travel.csv")
    df_travel.to_csv(travel_csv_path, index=False)
    print(f"[OK] Generated {len(df_travel)} corridor travel records -> {travel_csv_path}")

    # 2. Junction-level sensor dataset
    junction_records = []
    for h in range(24 * 14):
        current_time = start_date + timedelta(hours=h)
        hour = current_time.hour
        is_weekend = current_time.weekday() >= 5

        if 8 <= hour <= 11 or 17 <= hour <= 20:
            vol_mult = 1.75 if not is_weekend else 1.25
        elif 12 <= hour <= 16:
            vol_mult = 1.20
        elif 22 <= hour or hour <= 5:
            vol_mult = 0.35
        else:
            vol_mult = 0.90

        weather = np.random.choice(weather_options, p=weather_probs)

        for name, coords in CORRIDOR_NODES.items():
            city = "Raipur" if ("Raipur" in name or "Telibandha" in name or "Tatibandh" in name) else "Durg / Bhilai"
            base_count = np.random.randint(180, 420)
            if name in bottleneck_weights:
                base_count = int(base_count * bottleneck_weights[name])

            vehicle_count = max(30, int(base_count * vol_mult + np.random.randint(-20, 20)))
            avg_speed = max(14, int(65 - (vehicle_count / 16) + np.random.normal(0, 3)))
            congestion_pct = min(100, max(10, int((vehicle_count / 550) * 100)))

            two_w = int(vehicle_count * np.random.uniform(0.48, 0.62))
            four_w = int(vehicle_count * np.random.uniform(0.24, 0.34))
            heavy_v = int(vehicle_count * np.random.uniform(0.06, 0.14))
            buses = max(0, vehicle_count - (two_w + four_w + heavy_v))

            junction_records.append({
                "timestamp": current_time.strftime("%Y-%m-%d %H:00"),
                "city": city,
                "junction_name": name,
                "latitude": coords["lat"],
                "longitude": coords["lon"],
                "hour": hour,
                "day_of_week": current_time.weekday(),
                "vehicle_count": vehicle_count,
                "average_speed_kmh": avg_speed,
                "congestion_pct": congestion_pct,
                "congestion_level": "High" if congestion_pct >= 75 else ("Moderate" if congestion_pct >= 40 else "Low"),
                "two_wheelers": two_w,
                "four_wheelers": four_w,
                "heavy_vehicles": heavy_v,
                "buses": buses,
                "weather": weather,
            })

    df_junctions = pd.DataFrame(junction_records)
    junction_csv_path = os.path.join(output_dir, "durg_raipur_traffic.csv")
    df_junctions.to_csv(junction_csv_path, index=False)
    print(f"[OK] Generated {len(df_junctions)} junction sensor records -> {junction_csv_path}")


if __name__ == "__main__":
    generate_corridor_datasets()
