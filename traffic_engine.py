# traffic_engine.py
"""
Live traffic engine for the Durg-Raipur corridor -- Mappls (MapmyIndia) edition,
static REST License Key variant.
"""

import os
import time
import logging
import datetime
from dataclasses import dataclass, asdict
from typing import Optional, Dict, Tuple, List
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from requests.adapters import HTTPAdapter, Retry
import numpy as np

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("traffic_engine")

# Extended Coordinates for key corridor segments from Durg to Raipur & Naya Raipur
CORRIDOR_NODES: Dict[str, Dict[str, float]] = {
    "Durg Railway Station": {"lat": 21.1904, "lon": 81.2849},
    "Bhilai Steel Plant": {"lat": 21.1784, "lon": 81.3813},
    "GE Road Charoda": {"lat": 21.2162, "lon": 81.4468},
    "Tatibandh Chowk (Raipur Entry)": {"lat": 21.2583, "lon": 81.5585},
    "AIIMS Raipur": {"lat": 21.2570, "lon": 81.5790},
    "Amanaka Flyover Raipur": {"lat": 21.2468, "lon": 81.5985},
    "Raipur Railway Station": {"lat": 21.2572, "lon": 81.6300},
    "Raipur Clock Tower": {"lat": 21.2422, "lon": 81.6337},
    "Telibandha Lake (VIP Road)": {"lat": 21.2335, "lon": 81.6616},
    "Raipur Airport (Swami Vivekananda)": {"lat": 21.1804, "lon": 81.7388},
    "Naya Raipur (Atal Nagar)": {"lat": 21.1611, "lon": 81.7865},
}


@dataclass
class TrafficResult:
    live_mins: float
    free_flow_mins: float
    congestion_index: float
    status_label: str
    status_color: str
    source: str  # "mappls_api" or "heuristic_fallback"
    timestamp: str

    def as_dict(self) -> dict:
        return asdict(self)


def decode_polyline(encoded: str, precision: int = 5) -> List[Tuple[float, float]]:
    coords: List[Tuple[float, float]] = []
    index = lat = lon = 0
    factor = 10 ** precision

    while index < len(encoded):
        for is_lat in (True, False):
            shift = result = 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if (result & 1) else (result >> 1)
            if is_lat:
                lat += delta
            else:
                lon += delta
        coords.append((lat / factor, lon / factor))

    return coords


class MapplsTrafficEngine:
    BASE_URL = "https://apis.mapmyindia.com/advancedmaps/v1"

    def __init__(
        self,
        api_key: Optional[str] = None,
        cache_ttl_seconds: int = 90,
        max_retries: int = 3,
        request_timeout: int = 6,
    ):
        raw_key = api_key or os.environ.get("MAPPLS_API_KEY")
        self.api_key = raw_key.strip() if isinstance(raw_key, str) and raw_key.strip() else None

        if self._has_valid_key():
            logger.info(
                "Mappls API key detected (length=%d, starts with '%s...').",
                len(self.api_key), self.api_key[:4]
            )
        else:
            logger.info("No valid MAPPLS_API_KEY detected. Running local corridor heuristic simulator.")

        self.request_timeout = request_timeout
        self.cache_ttl_seconds = cache_ttl_seconds
        self._cache: Dict[Tuple[float, float, float, float], Tuple[float, TrafficResult]] = {}
        self._route_cache: Dict[Tuple[float, float, float, float], Tuple[float, List[Tuple[float, float]]]] = {}
        self.route_cache_ttl_seconds = 3600

        self.session = requests.Session()
        retries = Retry(
            total=max_retries,
            backoff_factor=0.5,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
        )
        adapter = HTTPAdapter(max_retries=retries)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def _has_valid_key(self) -> bool:
        if not self.api_key:
            return False
        cleaned = self.api_key.strip()
        placeholders = {"your_mappls_rest_key_here", "your_key", "YOUR_MAPPLS_REST_KEY", "MAPPLS_API_KEY"}
        return len(cleaned) > 5 and cleaned not in placeholders

    @staticmethod
    def _validate_coords(lat: float, lon: float) -> None:
        if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
            raise ValueError(f"Invalid coordinates: lat={lat}, lon={lon}")

    def _distance_matrix_url(self, resource: str, orig_lat: float, orig_lon: float,
                              dest_lat: float, dest_lon: float) -> str:
        src = f"{orig_lon},{orig_lat}"
        dst = f"{dest_lon},{dest_lat}"
        return f"{self.BASE_URL}/{self.api_key}/{resource}/driving/{src};{dst}"

    def _cache_get(self, key: Tuple[float, float, float, float]) -> Optional[TrafficResult]:
        entry = self._cache.get(key)
        if not entry:
            return None
        cached_at, result = entry
        if time.time() - cached_at > self.cache_ttl_seconds:
            return None
        return result

    def _cache_set(self, key: Tuple[float, float, float, float], result: TrafficResult) -> None:
        self._cache[key] = (time.time(), result)

    def fetch_live_travel_time(
        self,
        orig_lat: float,
        orig_lon: float,
        dest_lat: float,
        dest_lon: float,
        use_cache: bool = True,
    ) -> TrafficResult:
        self._validate_coords(orig_lat, orig_lon)
        self._validate_coords(dest_lat, dest_lon)

        cache_key = (orig_lat, orig_lon, dest_lat, dest_lon)
        if use_cache:
            cached = self._cache_get(cache_key)
            if cached:
                return cached

        result = self._fetch_from_api(orig_lat, orig_lon, dest_lat, dest_lon)
        if result is None:
            result = self._heuristic_fallback(orig_lat, orig_lon, dest_lat, dest_lon)

        self._cache_set(cache_key, result)
        return result

    def _fetch_from_api(
        self, orig_lat: float, orig_lon: float, dest_lat: float, dest_lon: float
    ) -> Optional[TrafficResult]:
        if not self._has_valid_key():
            return None

        try:
            eta_url = self._distance_matrix_url(
                "distance_matrix_eta", orig_lat, orig_lon, dest_lat, dest_lon
            )
            live_sec = self._call_distance_matrix(eta_url)
            if live_sec is None:
                return None

            plain_url = self._distance_matrix_url(
                "distance_matrix", orig_lat, orig_lon, dest_lat, dest_lon
            )
            free_sec = self._call_distance_matrix(plain_url)
            if free_sec is None:
                free_sec = live_sec

            live_mins = round(live_sec / 60.0, 1)
            free_mins = round(free_sec / 60.0, 1)
            congestion_index = round(live_mins / max(free_mins, 1.0), 2)
            status_label, status_color = self.classify_congestion(congestion_index)

            return TrafficResult(
                live_mins=live_mins,
                free_flow_mins=free_mins,
                congestion_index=congestion_index,
                status_label=status_label,
                status_color=status_color,
                source="mappls_api",
                timestamp=datetime.datetime.now().isoformat(timespec="seconds"),
            )
        except Exception as e:
            logger.warning("Mappls API request failed (%s); falling back.", e)
            return None

    def _call_distance_matrix(self, url: str) -> Optional[float]:
        response = self.session.get(url, params={"region": "ind"}, timeout=self.request_timeout)
        response.raise_for_status()
        data = response.json()
        results = data.get("results")
        if not results or results.get("code") != "Ok":
            return None
        durations = results.get("durations")
        if not durations or len(durations[0]) < 2:
            return None
        return float(durations[0][1])

    def fetch_route_geometry(
        self,
        orig_lat: float,
        orig_lon: float,
        dest_lat: float,
        dest_lon: float,
        use_cache: bool = True,
    ) -> List[Tuple[float, float]]:
        self._validate_coords(orig_lat, orig_lon)
        self._validate_coords(dest_lat, dest_lon)

        cache_key = (orig_lat, orig_lon, dest_lat, dest_lon)
        if use_cache:
            entry = self._route_cache.get(cache_key)
            if entry:
                cached_at, points = entry
                if time.time() - cached_at <= self.route_cache_ttl_seconds:
                    return points

        points = self._fetch_route_from_api(orig_lat, orig_lon, dest_lat, dest_lon)
        if points is None:
            points = [(orig_lat, orig_lon), (dest_lat, dest_lon)]

        self._route_cache[cache_key] = (time.time(), points)
        return points

    def _fetch_route_from_api(
        self, orig_lat: float, orig_lon: float, dest_lat: float, dest_lon: float
    ) -> Optional[List[Tuple[float, float]]]:
        if not self._has_valid_key():
            return None

        src = f"{orig_lon},{orig_lat}"
        dst = f"{dest_lon},{dest_lat}"
        url = f"{self.BASE_URL}/{self.api_key}/route_adv/driving/{src};{dst}"
        params = {"geometries": "polyline", "overview": "full", "region": "ind"}

        try:
            response = self.session.get(url, params=params, timeout=self.request_timeout)
            response.raise_for_status()
            data = response.json()
            routes = data.get("routes")
            if not routes:
                return None
            geometry = routes[0].get("geometry")
            if not geometry:
                return None
            return decode_polyline(geometry, precision=5)
        except Exception as e:
            logger.warning("Mappls route_adv failed: %s", e)
            return None

    def _heuristic_fallback(
        self, orig_lat: float = 21.1904, orig_lon: float = 81.2849, dest_lat: float = 21.2335, dest_lon: float = 81.6616
    ) -> TrafficResult:
        current_hour = datetime.datetime.now().hour

        dlat = (dest_lat - orig_lat) * 111.0
        dlon = (dest_lon - orig_lon) * 111.0 * np.cos(np.radians((orig_lat + dest_lat) / 2.0))
        dist_km = np.sqrt(dlat**2 + dlon**2)

        base_free_flow = max(round((dist_km / 45.0) * 60.0, 1), 3.0)

        if 9 <= current_hour <= 11 or 18 <= current_hour <= 20:
            mult = np.random.uniform(1.35, 1.65)
        elif 12 <= current_hour <= 16:
            mult = np.random.uniform(1.10, 1.25)
        else:
            mult = np.random.uniform(1.00, 1.10)

        live_mins = round(base_free_flow * mult, 1)
        free_mins = base_free_flow
        congestion_index = round(live_mins / free_mins, 2)
        status_label, status_color = self.classify_congestion(congestion_index)

        return TrafficResult(
            live_mins=live_mins,
            free_flow_mins=free_mins,
            congestion_index=congestion_index,
            status_label=status_label,
            status_color=status_color,
            source="heuristic_fallback",
            timestamp=datetime.datetime.now().isoformat(timespec="seconds"),
        )

    @staticmethod
    def classify_congestion(index: float) -> Tuple[str, str]:
        if index >= 1.35:
            return "PEAK / HEAVY TRAFFIC", "#FF4B4B"
        elif index >= 1.15:
            return "MODERATE TRAFFIC", "#FFAA00"
        else:
            return "NORMAL / SMOOTH FLOW", "#00CC96"

    def fetch_corridor_snapshot(
        self, nodes: Dict[str, Dict[str, float]] = CORRIDOR_NODES, max_workers: int = 4
    ) -> Dict[str, TrafficResult]:
        names = list(nodes.keys())
        segments = list(zip(names[:-1], names[1:]))
        results: Dict[str, TrafficResult] = {}

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_seg = {
                executor.submit(
                    self.fetch_live_travel_time,
                    nodes[o]["lat"], nodes[o]["lon"],
                    nodes[d]["lat"], nodes[d]["lon"],
                ): f"{o} -> {d}"
                for o, d in segments
            }
            for future in as_completed(future_to_seg):
                seg_name = future_to_seg[future]
                try:
                    results[seg_name] = future.result()
                except Exception as e:
                    logger.error("Segment %s failed: %s", seg_name, e)

        return results
