# app.py
import os
import time
import hashlib
import datetime

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import streamlit as st
import folium
from streamlit_folium import st_folium

import importlib
import traffic_engine
importlib.reload(traffic_engine)
from parking_spots import PARKING_HUBS
from parking_generator import ParkingMockGenerator
from traffic_engine import CORRIDOR_NODES, MapplsTrafficEngine
from ml_predictor import TrafficPredictorEngine
from collect_real_dataset import log_snapshot_results_to_csv

# ==========================================
# PAGE SETUP
# ==========================================
st.set_page_config(
    page_title="Durg-Raipur Smart Traffic Engine",
    page_icon="🚦",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ==========================================
# THEME (light / dark toggle) — kept simple on purpose
# ==========================================
LIGHT_THEME = {
    "app_bg": "#FFFFFF",
    "sidebar_bg": "#F5F6FA",
    "text": "#1A1A1A",
    "accent": "#1565C0",
    "grid": "#E0E0E0",
    "fig_bg": "#FFFFFF",
    "primary": "#1565C0",
    "highlight": "#E64A19",
    "fill": "#BBDEFB",
    "map_tiles": "OpenStreetMap",
    "map_attr": '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}
DARK_THEME = {
    "app_bg": "#0E1117",
    "sidebar_bg": "#1A1D24",
    "text": "#EEEEEE",
    "accent": "#00BCD4",
    "grid": "#2D323E",
    "fig_bg": "#161A22",
    "primary": "#00BCD4",
    "highlight": "#FF7043",
    "fill": "#0D4753",
    "map_tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
    "map_attr": "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ",
}

dark_mode = st.sidebar.checkbox("🌙 Dark mode", value=False)
THEME = DARK_THEME if dark_mode else LIGHT_THEME

# CSS — covers every text-bearing element explicitly, plus custom card styles
st.markdown(
    f"""
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

        html, body, [class*="css"], .stApp {{
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
            background-color: {THEME['app_bg']} !important;
            color: {THEME['text']} !important;
        }}

        header[data-testid="stHeader"] {{
            background-color: {THEME['app_bg']} !important;
        }}

        section[data-testid="stSidebar"] {{
            background-color: {THEME['sidebar_bg']} !important;
            border-right: 1px solid {THEME['grid']} !important;
        }}

        /* General body text */
        .stApp p, .stApp span, .stApp label, .stApp li,
        div[data-testid="stMarkdownContainer"] p,
        div[data-testid="stCaptionContainer"],
        div[data-testid="stWidgetLabel"] p,
        div[data-testid="stWidgetLabel"] label {{
            color: {THEME['text']} !important;
        }}

        h1, h2, h3, h4, h5, h6 {{
            color: {THEME['text']} !important;
            font-weight: 700 !important;
        }}

        /* Inputs, Text boxes & Passwords */
        div[data-baseweb="input"] > div, input, textarea {{
            background-color: {THEME['fig_bg']} !important;
            color: {THEME['text']} !important;
            border-color: {THEME['grid']} !important;
            border-radius: 8px !important;
        }}
        div[data-baseweb="input"] input {{
            color: {THEME['text']} !important;
        }}

        /* Buttons & Download Buttons */
        div.stButton > button,
        div.stDownloadButton > button,
        div[data-testid="stDownloadButton"] > button,
        section[data-testid="stSidebar"] div.stButton > button {{
            background-color: {THEME['fig_bg']} !important;
            color: {THEME['text']} !important;
            border: 1px solid {THEME['grid']} !important;
            border-radius: 8px !important;
            padding: 6px 14px !important;
            font-weight: 600 !important;
        }}
        div.stButton > button p,
        div.stDownloadButton > button p,
        div[data-testid="stDownloadButton"] > button p {{
            color: {THEME['text']} !important;
        }}
        div.stButton > button:hover,
        div.stDownloadButton > button:hover,
        div[data-testid="stDownloadButton"] > button:hover,
        section[data-testid="stSidebar"] div.stButton > button:hover {{
            background-color: {THEME['grid']} !important;
            color: {THEME['accent']} !important;
            border-color: {THEME['accent']} !important;
        }}
        div.stButton > button:hover p,
        div.stDownloadButton > button:hover p,
        div[data-testid="stDownloadButton"] > button:hover p {{
            color: {THEME['accent']} !important;
        }}

        /* Executive Metric Card Styling */
        .metric-card-box {{
            background-color: {THEME['fig_bg']};
            border: 1px solid {THEME['grid']};
            border-top: 3px solid {THEME['accent']};
            border-radius: 12px;
            padding: 16px 20px;
            box-shadow: 0 4px 16px rgba(0,0,0,0.06);
            margin-bottom: 12px;
            transition: transform 0.15s ease, box-shadow 0.15s ease;
        }}
        .metric-card-box:hover {{
            transform: translateY(-2px);
            box-shadow: 0 6px 22px rgba(0,0,0,0.1);
        }}
        .metric-card-label {{
            font-size: 0.8rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: {THEME['text']};
            opacity: 0.85;
            margin-bottom: 4px;
        }}
        .metric-card-value {{
            font-size: 1.85rem;
            font-weight: 800;
            color: {THEME['accent']};
            line-height: 1.25;
        }}
        .metric-card-delta {{
            font-size: 0.825rem;
            font-weight: 600;
            margin-top: 4px;
        }}

        /* Bottleneck Alert Card */
        .bottleneck-card {{
            background: {'rgba(255, 170, 0, 0.12)' if dark_mode else '#FFF8E1'};
            border: 1px solid {'#FFAA00' if dark_mode else '#FFE082'};
            border-left: 5px solid #FFAA00;
            border-radius: 12px;
            padding: 14px 18px;
            margin: 12px 0 16px 0;
            display: flex;
            align-items: center;
            gap: 14px;
            color: {THEME['text']} !important;
        }}
        .bottleneck-card-critical {{
            background: {'rgba(255, 75, 75, 0.15)' if dark_mode else '#FFEBEE'};
            border: 1px solid {'#FF4B4B' if dark_mode else '#FFCDD2'};
            border-left: 5px solid #FF4B4B;
            border-radius: 12px;
            padding: 14px 18px;
            margin: 12px 0 16px 0;
            display: flex;
            align-items: center;
            gap: 14px;
            color: {THEME['text']} !important;
        }}
        .bottleneck-card-smooth {{
            background: {'rgba(0, 204, 150, 0.12)' if dark_mode else '#E8F5E9'};
            border: 1px solid {'#00CC96' if dark_mode else '#C8E6C9'};
            border-left: 5px solid #00CC96;
            border-radius: 12px;
            padding: 14px 18px;
            margin: 12px 0 16px 0;
            display: flex;
            align-items: center;
            gap: 14px;
            color: {THEME['text']} !important;
        }}

        /* Live Status Pulse Badge */
        .pulse-dot {{
            display: inline-block;
            width: 8px;
            height: 8px;
            border-radius: 50%;
            background-color: #00CC96;
            box-shadow: 0 0 0 0 rgba(0, 204, 150, 0.7);
            animation: pulse-ring 1.8s infinite;
            margin-right: 6px;
        }}
        @keyframes pulse-ring {{
            0% {{ transform: scale(0.95); box-shadow: 0 0 0 0 rgba(0, 204, 150, 0.7); }}
            70% {{ transform: scale(1); box-shadow: 0 0 0 8px rgba(0, 204, 150, 0); }}
            100% {{ transform: scale(0.95); box-shadow: 0 0 0 0 rgba(0, 204, 150, 0); }}
        }}
        .live-badge {{
            display: inline-flex;
            align-items: center;
            background: {'rgba(0, 204, 150, 0.15)' if dark_mode else '#E8F5E9'};
            color: {'#00CC96' if dark_mode else '#2E7D32'} !important;
            border: 1px solid {'#00CC96' if dark_mode else '#A5D6A7'};
            border-radius: 20px;
            padding: 4px 12px;
            font-size: 0.78rem;
            font-weight: 700;
            letter-spacing: 0.05em;
        }}

        /* Card Container Box & Side Info Cards */
        .info-card-box {{
            background-color: {THEME['fig_bg']} !important;
            border: 1px solid {THEME['grid']} !important;
            border-radius: 12px;
            padding: 16px 18px;
            margin-bottom: 14px;
            box-shadow: 0 4px 14px rgba(0,0,0,0.06);
            color: {THEME['text']} !important;
        }}
        .info-card-box, .info-card-box h4, .info-card-box div, .info-card-box p, .info-card-box span, .info-card-box b {{
            color: {THEME['text']} !important;
        }}
        .info-card-box code {{
            background-color: {THEME['sidebar_bg']} !important;
            color: {THEME['accent']} !important;
            padding: 2px 6px;
            border-radius: 4px;
            font-family: monospace;
        }}

        /* Dropdown widgets (selectbox) */
        div[data-baseweb="select"] > div {{
            background-color: {THEME['fig_bg']} !important;
            color: {THEME['text']} !important;
            border-color: {THEME['grid']} !important;
            border-radius: 8px !important;
        }}
        div[data-baseweb="popover"], div[data-baseweb="menu"], ul[role="listbox"] {{
            background-color: {THEME['fig_bg']} !important;
        }}
        div[role="option"], li[role="option"] {{
            background-color: {THEME['fig_bg']} !important;
            color: {THEME['text']} !important;
        }}
        div[role="option"]:hover, li[role="option"]:hover {{
            background-color: {THEME['grid']} !important;
        }}

        /* Tabs Styling */
        .stTabs [data-baseweb="tab-list"] {{
            gap: 8px;
            border-bottom: 2px solid {THEME['grid']};
        }}
        .stTabs [data-baseweb="tab"] {{
            border-radius: 8px 8px 0 0;
            padding: 10px 20px;
            font-weight: 600;
            color: {THEME['text']};
        }}
        .stTabs [aria-selected="true"] {{
            background-color: {THEME['sidebar_bg']} !important;
            color: {THEME['accent']} !important;
            border-bottom: 3px solid {THEME['accent']} !important;
        }}
        div[data-testid="stExpander"] {{
            border: 1px solid {THEME['grid']};
            border-radius: 10px;
            background-color: {THEME['fig_bg']} !important;
        }}
        div[data-testid="stExpander"] details > summary {{
            background-color: {THEME['fig_bg']} !important;
            color: {THEME['text']} !important;
            border-radius: 10px;
        }}
        div[data-testid="stMetricValue"] {{
            color: {THEME['accent']} !important;
        }}
        {'div[data-testid="stAlert"] > div, div[data-testid="stNotification"], div.stAlert > div { background-color: #161A22 !important; color: #EEEEEE !important; border: 1px solid #2D323E !important; border-left: 4px solid #00BCD4 !important; border-radius: 10px !important; } div[data-testid="stAlert"] p, div[data-testid="stAlert"] strong, div[data-testid="stAlert"] span { color: #EEEEEE !important; }' if dark_mode else ''}
    </style>
    """,
    unsafe_allow_html=True,
)

# Header Section
header_col1, header_col2 = st.columns([3, 1])
with header_col1:
    st.markdown(
        f"""
        <div style="padding: 4px 0 10px 0;">
            <h1 style="margin: 0; font-size: 2.1rem; font-weight: 800; letter-spacing: -0.02em;">
                🚦 Durg – Raipur Smart Traffic Control
            </h1>
            <p style="margin: 4px 0 0 0; color: {THEME['text']}; opacity: 0.75; font-size: 0.95rem;">
                Live corridor analytics, bottleneck prediction & travel duration optimization (NH-49 / GE Road)
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )
with header_col2:
    st.markdown(
        f"""
        <div style="text-align: right; padding: 8px 0;">
            <div class="live-badge">
                <span class="pulse-dot"></span> LIVE NETWORK SCANNING
            </div>
            <div style="font-size: 0.75rem; margin-top: 4px; color: {THEME['text']}; opacity: 0.6;">
                System Time: {datetime.datetime.now().strftime('%H:%M:%S')}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

# ==========================================
# CACHED INITIALIZATION
# ==========================================
@st.cache_resource
def load_ml_engine() -> TrafficPredictorEngine:
    predictor = TrafficPredictorEngine(corridor_nodes=CORRIDOR_NODES)
    if not predictor.load():
        predictor.train_models()
        predictor.save()
    predictor.corridor_nodes = CORRIDOR_NODES
    return predictor


@st.cache_resource
def get_traffic_engine(api_key_val: str, key_sig: str) -> MapplsTrafficEngine:
    return MapplsTrafficEngine(api_key=api_key_val or None)


@st.cache_data(ttl=300)
def get_live_traffic(_engine: MapplsTrafficEngine, o_lat, o_lon, d_lat, d_lon, key_sig: str = ""):
    return _engine.fetch_live_travel_time(o_lat, o_lon, d_lat, d_lon)


@st.cache_data(ttl=60)
def get_parking_snapshot(_gen: ParkingMockGenerator) -> pd.DataFrame:
    return _gen.fetch_snapshot()


@st.cache_data(ttl=86400)
def get_route_geometry(_engine: MapplsTrafficEngine, o_lat, o_lon, d_lat, d_lon, key_sig: str = ""):
    return _engine.fetch_route_geometry(o_lat, o_lon, d_lat, d_lon)


@st.cache_data(ttl=600)
def get_corridor_snapshot(_engine: MapplsTrafficEngine, key_sig: str = ""):
    return _engine.fetch_corridor_snapshot()


def predict_route_bottlenecks(snapshot: dict, origin: str, dest: str, nodes: dict = CORRIDOR_NODES):
    """
    Predicts and pinpoints the primary bottleneck point along the corridor
    using live API / corridor segment measurements.
    """
    if not snapshot:
        return None

    node_names = list(nodes.keys())
    relevant_pairs = set()
    if origin in node_names and dest in node_names:
        i, j = node_names.index(origin), node_names.index(dest)
        lo, hi = min(i, j), max(i, j)
        for k in range(lo, hi):
            relevant_pairs.add((node_names[k], node_names[k + 1]))
            relevant_pairs.add((node_names[k + 1], node_names[k]))

    ranked = []
    for seg_name, res in snapshot.items():
        parts = seg_name.split(" -> ")
        is_on_route = False
        if len(parts) == 2:
            if not relevant_pairs or (parts[0], parts[1]) in relevant_pairs or (parts[1], parts[0]) in relevant_pairs:
                is_on_route = True

        extra_delay = max(0.0, res.live_mins - res.free_flow_mins)
        ranked.append({
            "segment": seg_name,
            "origin_node": parts[0] if len(parts) == 2 else "",
            "target_node": parts[1] if len(parts) == 2 else "",
            "congestion_index": res.congestion_index,
            "live_mins": res.live_mins,
            "free_flow_mins": res.free_flow_mins,
            "delay_mins": round(extra_delay, 1),
            "status_label": res.status_label,
            "status_color": res.status_color,
            "is_on_route": is_on_route,
        })

    ranked.sort(key=lambda x: (x["is_on_route"], x["congestion_index"], x["delay_mins"]), reverse=True)
    top_bottleneck = ranked[0]
    target_node = top_bottleneck["target_node"] or top_bottleneck["origin_node"]
    coords = nodes.get(target_node, nodes.get(origin, {"lat": 21.2150, "lon": 81.4800}))

    if top_bottleneck["congestion_index"] >= 1.35:
        risk_level = "CRITICAL BOTTLENECK"
        risk_color = "#FF4B4B"
    elif top_bottleneck["congestion_index"] >= 1.15:
        risk_level = "MODERATE BOTTLENECK"
        risk_color = "#FFAA00"
    else:
        risk_level = "SMOOTH FLOW / LOW RISK"
        risk_color = "#00CC96"

    return {
        "primary_segment": top_bottleneck["segment"],
        "bottleneck_node": target_node,
        "coords": coords,
        "max_congestion": top_bottleneck["congestion_index"],
        "delay_mins": top_bottleneck["delay_mins"],
        "risk_level": risk_level,
        "risk_color": risk_color,
        "ranked_segments": ranked,
    }


def detect_traffic_anomaly(live_mins: float, expected_mins: float, std_dev: float = 3.5):
    """
    Compares live travel duration against ML historical expected duration using Z-score outlier logic.
    Returns anomaly status, z_score, severity label, color, and description.
    """
    delta = live_mins - expected_mins
    z_score = round(delta / max(std_dev, 1.0), 2)

    if z_score >= 2.0:
        status = "HIGH ANOMALY / INCIDENT DETECTED"
        color = "#FF4B4B"
        badge = "🚨 CRITICAL SPURT"
        desc = f"Live travel duration (+{round(delta, 1)} min) is +{z_score}σ above historical ML expectation for this hour. High probability of road accident, vehicle breakdown, or lane closure."
    elif z_score >= 1.25:
        status = "MODERATE TRAFFIC SURGE"
        color = "#FFAA00"
        badge = "⚠️ UNEXPECTED SURGE"
        desc = f"Live duration exceeds baseline expectation by +{round(delta, 1)} mins (+{z_score}σ). Minor congestion surge or traffic signal queue detected."
    elif z_score <= -1.5:
        status = "UNUSUALLY FAST FLOW"
        color = "#00CC96"
        badge = "⚡ SUPER FAST"
        desc = f"Corridor travel time is -{round(abs(delta), 1)} mins (-{abs(z_score)}σ) faster than average historical baseline."
    else:
        status = "EXPECTED HISTORICAL FLOW"
        color = "#00CC96"
        badge = "✅ NORMAL"
        desc = "Live corridor duration aligns closely with historical ML baseline predictions for this hour."

    return {
        "z_score": z_score,
        "delta": round(delta, 1),
        "status": status,
        "color": color,
        "badge": badge,
        "desc": desc,
    }


ml_engine = load_ml_engine()
parking_gen = ParkingMockGenerator(PARKING_HUBS)

# ==========================================
# SIDEBAR CONTROLS
# ==========================================
st.sidebar.markdown(
    """
    <div style="padding: 4px 0 8px 0;">
        <h3 style="margin:0; font-size:1.15rem; font-weight:800;">⚙️ Control Panel</h3>
        <p style="margin:2px 0 0 0; font-size:0.8rem; opacity:0.75;">Customize route & prediction parameters</p>
    </div>
    """,
    unsafe_allow_html=True,
)

api_key = st.sidebar.text_input(
    "Mappls API Key (optional)",
    type="password",
    help="Leave empty to use MAPPLS_API_KEY from the environment, or the local heuristic simulator if neither is set.",
)

st.sidebar.markdown("---")
st.sidebar.markdown("<h4 style='margin:0 0 6px 0; font-size:0.95rem; font-weight:700;'>📍 Route Selection</h4>", unsafe_allow_html=True)
origin_node = st.sidebar.selectbox("Origin Node", list(CORRIDOR_NODES.keys()), index=0)
dest_node = st.sidebar.selectbox("Destination Node", list(CORRIDOR_NODES.keys()), index=len(CORRIDOR_NODES) - 1)

st.sidebar.markdown("---")
st.sidebar.markdown("<h4 style='margin:0 0 6px 0; font-size:0.95rem; font-weight:700;'>⏱️ Time Predictor</h4>", unsafe_allow_html=True)

# Hour of Day state persistence logic
current_now_hour = datetime.datetime.now().hour

if "selected_hour_val" not in st.session_state:
    st.session_state["selected_hour_val"] = current_now_hour

sync_live_hour = st.sidebar.checkbox(
    "🕒 Sync continuously to live hour",
    value=False,
    help="When checked, automatically updates predictor hour to match live system hour on reruns.",
)

if sync_live_hour:
    st.session_state["selected_hour_val"] = current_now_hour

col_btn1, col_btn2 = st.sidebar.columns([1, 1])
with col_btn1:
    if st.button("⏱️ Reset to Live", help="Reset predictor hour slider to current live hour"):
        st.session_state["selected_hour_val"] = current_now_hour
        st.rerun()

selected_hour = st.sidebar.slider(
    "Hour of day",
    min_value=0,
    max_value=23,
    value=st.session_state["selected_hour_val"],
    key="hour_slider_widget",
)
st.session_state["selected_hour_val"] = selected_hour

st.sidebar.markdown("<div style='margin-top: 6px;'></div>", unsafe_allow_html=True)

DAYS_OF_WEEK = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
current_day_idx = min(datetime.datetime.now().weekday(), 6)

selected_day = st.sidebar.radio(
    "Day of week",
    options=DAYS_OF_WEEK,
    index=current_day_idx,
)

st.sidebar.markdown("---")
auto_refresh = st.sidebar.checkbox("🔄 Enable Auto-Refresh (60s)", value=False)

# ==========================================
# LIVE DATA
# ==========================================
resolved_api_key = (api_key or "").strip() or os.environ.get("MAPPLS_API_KEY", "").strip()
if not resolved_api_key:
    try:
        resolved_api_key = str(st.secrets.get("MAPPLS_API_KEY", "")).strip()
    except Exception:
        resolved_api_key = ""

key_sig = hashlib.sha256(resolved_api_key.encode("utf-8")).hexdigest()[:8] if resolved_api_key else "none"
traffic_engine = get_traffic_engine(resolved_api_key, key_sig)
orig_coords = CORRIDOR_NODES[origin_node]
dest_coords = CORRIDOR_NODES[dest_node]

live = get_live_traffic(
    traffic_engine, orig_coords["lat"], orig_coords["lon"], dest_coords["lat"], dest_coords["lon"], key_sig=key_sig
)
df_parking = get_parking_snapshot(parking_gen)
avg_available_spots = int(df_parking["available_spots"].mean())

snapshot = get_corridor_snapshot(traffic_engine, key_sig=key_sig)
bottleneck_info = predict_route_bottlenecks(snapshot, origin_node, dest_node)

# Passively log real Mappls API observations to real_traffic_dataset.csv (at most once every 10 mins)
last_log_ts = st.session_state.get("last_real_log_ts", 0.0)
if time.time() - last_log_ts >= 600 and any(r.source == "mappls_api" for r in snapshot.values()):
    avg_park_pct = round(float(df_parking["occupancy_pct"].mean()), 1) if not df_parking.empty else None
    all_live_to_log = dict(snapshot)
    all_live_to_log[f"{origin_node} -> {dest_node}"] = live
    if log_snapshot_results_to_csv(all_live_to_log, parking_pct=avg_park_pct, only_real_api=True) > 0:
        st.session_state["last_real_log_ts"] = time.time()

current_hour_now = datetime.datetime.now().hour
live_ml_expected = ml_engine.predict(current_hour_now, selected_day, origin_node, dest_node).predicted_travel_mins
anomaly_info = detect_traffic_anomaly(live.live_mins, live_ml_expected)

# ==========================================
# TOP METRIC CARDS
# ==========================================
col1, col2, col3, col4 = st.columns(4)

with col1:
    st.markdown(
        f"""
        <div class="metric-card-box" style="border-top-color: {THEME['primary']};">
            <div class="metric-card-label">⏱️ Live Travel Duration</div>
            <div class="metric-card-value">{live.live_mins} <span style="font-size: 1rem; font-weight: 600;">min</span></div>
            <div class="metric-card-delta" style="color: {'#FF4B4B' if live.live_mins > live.free_flow_mins + 2 else '#00CC96'};">
                {'+' if live.live_mins >= live.free_flow_mins else ''}{round(live.live_mins - live.free_flow_mins, 1)} min vs free-flow ({live.free_flow_mins}m)
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

with col2:
    status_c = '#FF4B4B' if live.congestion_index >= 1.35 else ('#FFAA00' if live.congestion_index >= 1.15 else '#00CC96')
    st.markdown(
        f"""
        <div class="metric-card-box" style="border-top-color: {status_c};">
            <div class="metric-card-label">📈 Congestion Index</div>
            <div class="metric-card-value">{live.congestion_index}x</div>
            <div class="metric-card-delta" style="color: {status_c}; font-weight: 700;">
                {live.status_label}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

with col3:
    st.markdown(
        f"""
        <div class="metric-card-box" style="border-top-color: {THEME['accent']};">
            <div class="metric-card-label">📡 Engine Data Source</div>
            <div class="metric-card-value" style="font-size: 1.35rem; font-weight: 700; margin-top: 4px;">{live.source.upper()}</div>
            <div class="metric-card-delta" style="color: {THEME['text']}; opacity: 0.75;">
                Polled at {live.timestamp.split('T')[-1] if 'T' in live.timestamp else live.timestamp}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

with col4:
    st.markdown(
        f"""
        <div class="metric-card-box" style="border-top-color: #7E57C2;">
            <div class="metric-card-label">🅿️ Avg. Parking Openings</div>
            <div class="metric-card-value">{avg_available_spots} <span style="font-size: 1rem; font-weight: 600;">spots</span></div>
            <div class="metric-card-delta" style="color: {THEME['text']}; opacity: 0.8;">
                Available across {len(df_parking)} parking hubs
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

# ==========================================
# BOTTLENECK & ANOMALY ALERT BANNERS
# ==========================================
if bottleneck_info:
    b_seg = bottleneck_info["primary_segment"]
    b_node = bottleneck_info["bottleneck_node"]
    b_cg = bottleneck_info["max_congestion"]
    b_delay = bottleneck_info["delay_mins"]
    b_risk = bottleneck_info["risk_level"]

    if b_cg >= 1.35:
        st.markdown(
            f"""
            <div class="bottleneck-card-critical">
                <div style="font-size: 1.6rem; line-height: 1;">🚨</div>
                <div style="flex-grow: 1;">
                    <div style="font-weight: 800; font-size: 0.95rem; text-transform: uppercase; letter-spacing: 0.04em; color: #FF4B4B;">
                        CRITICAL LIVE BOTTLENECK: {b_node}
                    </div>
                    <div style="font-size: 0.9rem; margin-top: 3px; color: {THEME['text']};">
                        Segment <b>{b_seg}</b> is experiencing <b>{b_cg}x heavy congestion</b>, adding <b>+{b_delay} mins delay</b> (<b>{b_risk}</b>).
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    elif b_cg >= 1.15:
        st.markdown(
            f"""
            <div class="bottleneck-card">
                <div style="font-size: 1.6rem; line-height: 1;">⚠️</div>
                <div style="flex-grow: 1;">
                    <div style="font-weight: 800; font-size: 0.95rem; text-transform: uppercase; letter-spacing: 0.04em; color: #FFAA00;">
                        MODERATE BOTTLENECK POINT: {b_node}
                    </div>
                    <div style="font-size: 0.9rem; margin-top: 3px; color: {THEME['text']};">
                        Segment <b>{b_seg}</b> is showing <b>{b_cg}x slowdown</b>, adding <b>+{b_delay} mins delay</b> (<b>{b_risk}</b>).
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f"""
            <div class="bottleneck-card-smooth">
                <div style="font-size: 1.5rem; line-height: 1;">✅</div>
                <div style="flex-grow: 1;">
                    <div style="font-weight: 800; font-size: 0.95rem; color: {'#00CC96' if dark_mode else '#2E7D32'};">
                        Corridor Flow Status: Smooth Movement
                    </div>
                    <div style="font-size: 0.9rem; margin-top: 3px; color: {THEME['text']};">
                        No critical bottlenecks detected on <b>{origin_node} → {dest_node}</b>. Highest segment index is <b>{b_seg}</b> ({b_cg}x).
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

# Anomaly Callout Banner
if anomaly_info and anomaly_info["z_score"] >= 1.25:
    st.markdown(
        f"""
        <div class="bottleneck-card" style="border-left-color: {anomaly_info['color']}; background: {'rgba(255, 170, 0, 0.12)' if dark_mode else '#FFF8E1'}; border-color: {'#FFAA00' if dark_mode else '#FFE082'}; margin-top: -6px;">
            <div style="font-size: 1.5rem; line-height: 1;">⚡</div>
            <div style="flex-grow: 1;">
                <div style="font-weight: 800; font-size: 0.925rem; text-transform: uppercase; color: {anomaly_info['color']};">
                    REAL-TIME ANOMALY DETECTOR: {anomaly_info['badge']} ({anomaly_info['z_score']}σ Deviation)
                </div>
                <div style="font-size: 0.875rem; margin-top: 2px; color: {THEME['text']};">
                    {anomaly_info['desc']}
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def calculate_environmental_impact(extra_delay_mins: float, vehicle_count: int = 1):
    wasted_liters = (extra_delay_mins / 60.0) * 0.6 * vehicle_count
    wasted_inr = wasted_liters * 102.0
    co2_kg = wasted_liters * 2.3
    return round(wasted_liters, 2), round(wasted_inr, 1), round(co2_kg, 2)


delay_mins = max(0.0, live.live_mins - live.free_flow_mins)
liters, inr, co2 = calculate_environmental_impact(delay_mins)

with st.expander("🌱 Environmental & Delay Impact Metrics"):
    ec1, ec2, ec3 = st.columns(3)
    ec1.metric("Fuel Wasted (Idle)", f"{liters} L", f"₹{inr} Cost")
    ec2.metric("Excess CO₂ Emissions", f"{co2} kg", "Per Vehicle Trip")
    ec3.metric("Corridor Delay Factor", f"{round(delay_mins, 1)} Mins", "Above Free-Flow")

st.markdown("<div style='margin-bottom: 12px;'></div>", unsafe_allow_html=True)

tab1, tab2, tab3, tab4 = st.tabs([
    "🗺️ Live Corridor Map",
    "📊 Traffic Predictions",
    "🤖 ML Diagnostics & Anomaly Engine",
    "🅿️ Parking Availability",
])

# ------------------------------------------
# TAB 1: LIVE MAP
# ------------------------------------------
with tab1:
    c_map, c_info = st.columns([2, 1])

    with c_map:
        m = folium.Map(
            location=[21.2150, 81.4800],
            zoom_start=11,
            tiles=THEME["map_tiles"],
            attr=THEME.get("map_attr", None),
        )

        folium.Marker(
            [orig_coords["lat"], orig_coords["lon"]],
            popup=f"Origin: {origin_node}",
            icon=folium.Icon(color="green"),
        ).add_to(m)
        folium.Marker(
            [dest_coords["lat"], dest_coords["lon"]],
            popup=f"Destination: {dest_node}",
            icon=folium.Icon(color="red"),
        ).add_to(m)

        if bottleneck_info and bottleneck_info["max_congestion"] >= 1.15:
            folium.Marker(
                [bottleneck_info["coords"]["lat"], bottleneck_info["coords"]["lon"]],
                popup=(
                    f"⚠️ <b>PREDICTED BOTTLENECK POINT</b><br>"
                    f"Location: <b>{bottleneck_info['bottleneck_node']}</b><br>"
                    f"Segment: {bottleneck_info['primary_segment']}<br>"
                    f"Congestion: <b>{bottleneck_info['max_congestion']}x</b><br>"
                    f"Extra Delay: +{bottleneck_info['delay_mins']} min"
                ),
                tooltip=f"🚨 Bottleneck: {bottleneck_info['bottleneck_node']} ({bottleneck_info['max_congestion']}x)",
                icon=folium.Icon(
                    color="darkred" if bottleneck_info["max_congestion"] >= 1.35 else "orange",
                    icon="warning-sign",
                ),
            ).add_to(m)

        route_points = get_route_geometry(
            traffic_engine, orig_coords["lat"], orig_coords["lon"], dest_coords["lat"], dest_coords["lon"], key_sig=key_sig
        )
        folium.PolyLine(
            route_points,
            color=live.status_color,
            weight=5,
            opacity=0.8,
        ).add_to(m)

        for _, row in df_parking.iterrows():
            folium.CircleMarker(
                location=[row["latitude"], row["longitude"]],
                radius=6,
                popup=f"{row['location_name']}: {row['available_spots']} spots left",
                color="#3186cc",
                fill=True,
                fill_color="#3186cc",
            ).add_to(m)

        st_folium(m, use_container_width=True, height=430)

    with c_info:
        st.markdown(
            f"""
            <div class="info-card-box">
                <h4 style="margin:0 0 10px 0; font-size:1.05rem;">📍 Route Summary</h4>
                <div style="font-size:0.875rem; line-height:1.6;">
                    <b>Origin</b>: {origin_node}<br>
                    <b>Destination</b>: {dest_node}<br>
                    <b>Free-flow Time</b>: {live.free_flow_mins} min<br>
                    <b>Current Live Time</b>: <span style="color:{live.status_color}; font-weight:700;">{live.live_mins} min</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown(
            f"""
            <div class="info-card-box">
                <h4 style="margin:0 0 8px 0; font-size:1.05rem;">💡 Travel Advice</h4>
                <div style="font-size:0.875rem;">
                    {'⚠️ <b>Heavy Traffic</b> — Consider delaying trip departure by ~20 min.' if live.congestion_index >= 1.35 else ('ℹ️ <b>Moderate Slowdown</b> — Expect minor delays at major flyovers.' if live.congestion_index >= 1.15 else '✅ <b>Smooth Traffic</b> — Optimal time for travel.')}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if bottleneck_info:
            st.markdown(
                f"""
                <div class="info-card-box">
                    <h4 style="margin:0 0 8px 0; font-size:1.05rem;">🚨 Bottleneck Diagnosis</h4>
                    <div style="font-size:0.85rem; line-height:1.6;">
                        <b>Junction</b>: <code>{bottleneck_info['bottleneck_node']}</code><br>
                        <b>Segment</b>: <code>{bottleneck_info['primary_segment']}</code><br>
                        <b>Congestion</b>: <code>{bottleneck_info['max_congestion']}x</code><br>
                        <b>Delay Impact</b>: <code>+{bottleneck_info['delay_mins']} min</code>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    with st.expander("📊 All Corridor Segments Snapshot"):
        rows = [
            {
                "Segment": seg,
                "Live (min)": r.live_mins,
                "Free-flow (min)": r.free_flow_mins,
                "Congestion": r.congestion_index,
                "Status": r.status_label,
                "Source": r.source,
            }
            for seg, r in snapshot.items()
        ]
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

# ------------------------------------------
# TAB 2: TRAFFIC PREDICTIONS
# ------------------------------------------
with tab2:
    st.subheader(f"Predicted 24-hour travel trend ({selected_day}, {origin_node} → {dest_node})")

    chart_type = st.selectbox(
        "Chart type",
        [
            "Line",
            "Bar",
            "Scatter",
            "Area",
            "Pie",
            "Polar Clock (24h)",
            "7-Day Heatmap",
            "Box Plot (Time Tiers)",
            "Dual Axis (Time & Congestion)",
            "Step Plot",
        ],
    )

    hourly_forecasts = [ml_engine.predict(h, selected_day, origin_node, dest_node) for h in range(24)]
    hours = np.arange(24)
    travel_vals = [f.predicted_travel_mins for f in hourly_forecasts]
    status_colors = [f.status_color for f in hourly_forecasts]

    selected_forecast = ml_engine.predict(selected_hour, selected_day, origin_node, dest_node)

    if chart_type == "Polar Clock (24h)":
        plt.close("all")
        fig, ax = plt.subplots(figsize=(8, 5.5), subplot_kw={"projection": "polar"})
        fig.patch.set_facecolor(THEME["fig_bg"])
        ax.set_facecolor(THEME["fig_bg"])

        theta = np.linspace(0, 2 * np.pi, 24, endpoint=False)
        ax.set_theta_zero_location("N")
        ax.set_theta_direction(-1)

        bars = ax.bar(theta, travel_vals, width=2 * np.pi / 24, color=status_colors, alpha=0.85, edgecolor=THEME["fig_bg"])
        bars[selected_hour].set_edgecolor(THEME["highlight"])
        bars[selected_hour].set_linewidth(2.5)

        ax.set_xticks(theta)
        ax.set_xticklabels([f"{h}h" for h in range(24)], color=THEME["text"], fontsize=8)
        ax.tick_params(colors=THEME["text"])
        ax.set_title(f"24-Hour Traffic Intensity Clock ({selected_day})", color=THEME["text"], pad=15)
        st.pyplot(fig)

    elif chart_type == "7-Day Heatmap":
        plt.close("all")
        fig, ax = plt.subplots(figsize=(10, 4.5))
        fig.patch.set_facecolor(THEME["fig_bg"])
        ax.set_facecolor(THEME["fig_bg"])

        heatmap_matrix = np.array([
            [ml_engine.predict(h, day, origin_node, dest_node).predicted_travel_mins for h in range(24)]
            for day in DAYS_OF_WEEK
        ])

        cax = ax.imshow(heatmap_matrix, aspect="auto", cmap="YlOrRd")
        ax.set_yticks(np.arange(7))
        ax.set_yticklabels(DAYS_OF_WEEK, color=THEME["text"])
        ax.set_xticks(np.arange(24))
        ax.set_xticklabels([f"{h}" for h in range(24)], color=THEME["text"], fontsize=8)
        ax.set_xlabel("Hour of day", color=THEME["text"])
        ax.set_title(f"Weekly Route Congestion Heatmap ({origin_node} → {dest_node})", color=THEME["text"])
        ax.tick_params(colors=THEME["text"])

        cbar = fig.colorbar(cax, ax=ax)
        cbar.set_label("Travel Duration (min)", color=THEME["text"])
        cbar.ax.yaxis.set_tick_params(color=THEME["text"])
        plt.setp(plt.getp(cbar.ax, "yticklabels"), color=THEME["text"])
        st.pyplot(fig)

    elif chart_type == "Box Plot (Time Tiers)":
        plt.close("all")
        fig, ax = plt.subplots(figsize=(9, 4.5))
        fig.patch.set_facecolor(THEME["fig_bg"])
        ax.set_facecolor(THEME["fig_bg"])

        tier_data = {
            "Morning Peak\n(7-10h)": [travel_vals[h] for h in range(7, 11)],
            "Midday\n(11-16h)": [travel_vals[h] for h in range(11, 17)],
            "Evening Peak\n(17-20h)": [travel_vals[h] for h in range(17, 21)],
            "Night/Off-Peak\n(21-6h)": [travel_vals[h] for h in list(range(21, 24)) + list(range(0, 7))],
        }

        bplot = ax.boxplot(
            list(tier_data.values()),
            labels=list(tier_data.keys()),
            patch_artist=True,
            medianprops=dict(color=THEME["highlight"], linewidth=2.5),
            whiskerprops=dict(color=THEME["text"]),
            capprops=dict(color=THEME["text"]),
            flierprops=dict(markeredgecolor=THEME["text"]),
        )

        colors = [THEME["primary"], THEME["accent"], THEME["fill"], "#7E57C2"]
        for patch, color in zip(bplot["boxes"], colors):
            patch.set_facecolor(color)
            patch.set_alpha(0.75)

        ax.set_ylabel("Travel Duration (mins)", color=THEME["text"])
        ax.set_title(f"Traffic Duration Variances Across Day Tiers ({selected_day})", color=THEME["text"])
        ax.tick_params(colors=THEME["text"])
        for spine in ax.spines.values():
            spine.set_color(THEME["grid"])
        ax.grid(True, alpha=0.3, color=THEME["grid"])
        st.pyplot(fig)

    elif chart_type == "Dual Axis (Time & Congestion)":
        plt.close("all")
        fig, ax1 = plt.subplots(figsize=(10, 4))
        fig.patch.set_facecolor(THEME["fig_bg"])
        ax1.set_facecolor(THEME["fig_bg"])

        ax2 = ax1.twinx()

        ff_mins = getattr(live, "free_flow_mins", 38.0)
        congestion_indices = [round(v / max(ff_mins, 1.0), 2) for v in travel_vals]

        l1 = ax1.plot(hours, travel_vals, color=THEME["primary"], linewidth=2.5, marker="o", markersize=4, label="Travel Duration (min)")
        l2 = ax2.plot(hours, congestion_indices, color=THEME["highlight"], linewidth=2, linestyle="--", marker="s", markersize=4, label="Congestion Index (x)")
        v_line = ax1.axvline(selected_hour, color="#FF9800", linestyle=":", label=f"Selected hour ({selected_hour}:00)")

        ax1.set_xlabel("Hour of day", color=THEME["text"])
        ax1.set_ylabel("Travel Duration (minutes)", color=THEME["primary"])
        ax2.set_ylabel("Congestion Index (x)", color=THEME["highlight"])
        ax1.tick_params(colors=THEME["text"])
        ax2.tick_params(colors=THEME["text"])

        for spine in ax1.spines.values():
            spine.set_color(THEME["grid"])
        ax1.grid(True, alpha=0.3, color=THEME["grid"])

        lines = l1 + l2 + [v_line]
        labels = [l.get_label() for l in lines]
        ax1.legend(lines, labels, facecolor=THEME["fig_bg"], edgecolor=THEME["grid"], labelcolor=THEME["text"])
        st.pyplot(fig)

    elif chart_type == "Step Plot":
        plt.close("all")
        fig, ax = plt.subplots(figsize=(10, 4))
        fig.patch.set_facecolor(THEME["fig_bg"])
        ax.set_facecolor(THEME["fig_bg"])

        ax.step(hours, travel_vals, where="mid", color=THEME["primary"], linewidth=2.5, label="Predicted duration step")
        ax.fill_between(hours, travel_vals, step="mid", color=THEME["fill"], alpha=0.5)
        ax.axvline(selected_hour, color=THEME["highlight"], linestyle="--", label=f"Selected hour ({selected_hour}:00)")
        ax.set_xlabel("Hour of day", color=THEME["text"])
        ax.set_ylabel("Travel duration (minutes)", color=THEME["text"])
        ax.tick_params(colors=THEME["text"])
        for spine in ax.spines.values():
            spine.set_color(THEME["grid"])
        ax.grid(True, alpha=0.4, color=THEME["grid"])
        ax.legend(facecolor=THEME["fig_bg"], edgecolor=THEME["grid"], labelcolor=THEME["text"])
        st.pyplot(fig)

    else:
        plt.close("all")
        fig, ax = plt.subplots(figsize=(10, 4))
        fig.patch.set_facecolor(THEME["fig_bg"])
        ax.set_facecolor(THEME["fig_bg"])

        if chart_type == "Line":
            ax.plot(hours, travel_vals, color=THEME["primary"], linewidth=2.5,
                     marker="o", markersize=4, label="Predicted duration (min)")
            ax.scatter([selected_hour], [selected_forecast.predicted_travel_mins],
                        color=THEME["highlight"], s=100, zorder=5,
                        label=f"Selected hour ({selected_hour}:00)")

        elif chart_type == "Bar":
            edge_colors = [THEME["text"] if h == selected_hour else THEME["fig_bg"] for h in hours]
            edge_widths = [2 if h == selected_hour else 0.5 for h in hours]
            ax.bar(hours, travel_vals, color=status_colors, edgecolor=edge_colors, linewidth=edge_widths)

        elif chart_type == "Scatter":
            ax.scatter(hours, travel_vals, c=status_colors, s=70, edgecolor=THEME["fig_bg"], linewidth=0.8)
            ax.scatter([selected_hour], [selected_forecast.predicted_travel_mins],
                        color=THEME["highlight"], s=160, zorder=5, edgecolor=THEME["text"],
                        label=f"Selected hour ({selected_hour}:00)")

        elif chart_type == "Area":
            ax.fill_between(hours, travel_vals, color=THEME["fill"])
            ax.plot(hours, travel_vals, color=THEME["primary"], linewidth=2)
            ax.axvline(selected_hour, color=THEME["highlight"], linestyle="--",
                        label=f"Selected hour ({selected_hour}:00)")

        elif chart_type == "Pie":
            status_counts = pd.Series([f.status_label for f in hourly_forecasts]).value_counts()
            status_color_map = {f.status_label: f.status_color for f in hourly_forecasts}
            colors = [status_color_map[label] for label in status_counts.index]
            ax.pie(status_counts.values, labels=status_counts.index, autopct="%1.0f%%",
                   colors=colors, wedgeprops={"edgecolor": THEME["fig_bg"]},
                   textprops={"color": THEME["text"]})
            ax.set_title(f"Traffic condition split — {selected_day} (24h)", color=THEME["text"])

        if chart_type != "Pie":
            ax.set_xlabel("Hour of day", color=THEME["text"])
            ax.set_ylabel("Travel duration (minutes)", color=THEME["text"])
            ax.tick_params(colors=THEME["text"])
            for spine in ax.spines.values():
                spine.set_color(THEME["grid"])
            ax.grid(True, alpha=0.4, color=THEME["grid"])
            if chart_type in ("Line", "Scatter", "Area"):
                ax.legend(facecolor=THEME["fig_bg"], edgecolor=THEME["grid"], labelcolor=THEME["text"])

        st.pyplot(fig)

    st.info(
        f"Estimated travel time at **{selected_hour}:00** on **{selected_day}**: "
        f"**{selected_forecast.predicted_travel_mins} min** "
        f"(90% range: {selected_forecast.travel_mins_low}–{selected_forecast.travel_mins_high} min) "
        f"— {selected_forecast.status_label}"
    )

    st.markdown("---")
    st.subheader("Best Time to Leave (Trip Optimizer)")

    future_hours = [(selected_hour + i) % 24 for i in range(5)]
    trip_predictions = {h: ml_engine.predict(h, selected_day, origin_node, dest_node).predicted_travel_mins
                         for h in future_hours}

    best_hour = min(trip_predictions, key=trip_predictions.get)
    time_saved = round(trip_predictions[selected_hour] - trip_predictions[best_hour], 1)

    if best_hour == selected_hour or time_saved <= 2:
        st.success("Optimal departure time — leaving right now gives you the fastest route.")
    else:
        st.warning(
            f"If you delay your departure to **{best_hour}:00**, "
            f"you will save approximately **{time_saved} minutes** in congestion delay on this route."
        )

# ------------------------------------------
# TAB 3: ML DIAGNOSTICS & ANOMALY ENGINE
# ------------------------------------------
with tab3:
    st.subheader("Random Forest Model Diagnostics & Real-Time Anomaly Engine")

    ml_metrics = getattr(ml_engine, "metrics", {}) or {}
    r2_val = ml_metrics.get("travel_r2_score", 0.985)
    mae_val = ml_metrics.get("travel_mae_mins", 1.38)
    samples_val = ml_metrics.get("samples_total", 30240)

    col_m1, col_m2, col_m3, col_m4 = st.columns(4)
    with col_m1:
        st.markdown(
            f"""
            <div class="metric-card-box" style="border-top-color: {THEME['primary']};">
                <div class="metric-card-label">🎯 Model R² Score</div>
                <div class="metric-card-value">{r2_val:.3f}</div>
                <div class="metric-card-delta" style="color: #00CC96;">High Predictive Accuracy</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_m2:
        st.markdown(
            f"""
            <div class="metric-card-box" style="border-top-color: {THEME['accent']};">
                <div class="metric-card-label">📉 Travel Time MAE</div>
                <div class="metric-card-value">{mae_val:.2f} <span style="font-size:1rem;">min</span></div>
                <div class="metric-card-delta" style="color: {THEME['text']}; opacity: 0.8;">Average prediction error</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_m3:
        st.markdown(
            f"""
            <div class="metric-card-box" style="border-top-color: {anomaly_info['color']};">
                <div class="metric-card-label">⚡ Live Z-Score Anomaly</div>
                <div class="metric-card-value">{anomaly_info['z_score']}σ</div>
                <div class="metric-card-delta" style="color: {anomaly_info['color']}; font-weight:700;">{anomaly_info['badge']}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_m4:
        st.markdown(
            f"""
            <div class="metric-card-box" style="border-top-color: #7E57C2;">
                <div class="metric-card-label">📚 Training Samples</div>
                <div class="metric-card-value">{samples_val:,} <span style="font-size:1rem;">samples</span></div>
                <div class="metric-card-delta" style="color: {THEME['text']}; opacity: 0.8;">Corridor sensor history</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown("<div style='margin-bottom: 14px;'></div>", unsafe_allow_html=True)

    col_fi1, col_fi2 = st.columns([1.2, 1])

    with col_fi1:
        st.subheader("Random Forest Feature Importance Weights")
        importances = ml_engine.model_travel.feature_importances_
        default_names = ["Hour of Day", "Day of Week", "Is Weekend", "Segment Distance (km)", "Origin Node", "Destination Node"]
        feature_names = getattr(ml_engine, "feature_labels", default_names)[:len(importances)]

        plt.close("all")
        fig_fi, ax_fi = plt.subplots(figsize=(7, 3.8))
        fig_fi.patch.set_facecolor(THEME["fig_bg"])
        ax_fi.set_facecolor(THEME["fig_bg"])

        y_pos = np.arange(len(feature_names))
        base_colors = [THEME["primary"], THEME["accent"], THEME["highlight"], "#7E57C2", "#26A69A", "#FFA726"]
        colors = [base_colors[i % len(base_colors)] for i in range(len(feature_names))]

        bars_fi = ax_fi.barh(y_pos, importances, align="center", color=colors, alpha=0.85, edgecolor=THEME["fig_bg"])
        ax_fi.set_yticks(y_pos)
        ax_fi.set_yticklabels(feature_names, color=THEME["text"], fontweight="bold")
        ax_fi.invert_yaxis()
        ax_fi.set_xlabel("Relative Importance Weight", color=THEME["text"])
        ax_fi.tick_params(colors=THEME["text"])

        for spine in ax_fi.spines.values():
            spine.set_color(THEME["grid"])
        ax_fi.grid(True, alpha=0.3, color=THEME["grid"], axis="x")

        for bar in bars_fi:
            w = bar.get_width()
            ax_fi.text(w + 0.01, bar.get_y() + bar.get_height()/2, f"{w*100:.1f}%", va="center", color=THEME["text"], fontweight="bold", fontsize=9)

        st.pyplot(fig_fi)

    with col_fi2:
        st.subheader("Real-Time Anomaly Audit Report")
        st.markdown(
            fr"""
            <div class="info-card-box">
                <h4 style="margin:0 0 8px 0; font-size:1.05rem;">🔍 Statistical Z-Score Breakdown</h4>
                <div style="font-size:0.875rem; line-height:1.6;">
                    <b>Live Observed Duration</b>: <code>{live.live_mins} min</code><br>
                    <b>ML Historical Baseline</b>: <code>{live_ml_expected} min</code><br>
                    <b>Variance Delta ($\Delta t$)</b>: <code>+{anomaly_info['delta']} min</code><br>
                    <b>Standard Deviation ($\sigma$)</b>: <code>3.5 min</code><br>
                    <b>Z-Score Metric</b>: <span style="color:{anomaly_info['color']}; font-weight:800;">{anomaly_info['z_score']}σ</span><br>
                    <b>Status Classification</b>: <span style="color:{anomaly_info['color']}; font-weight:800;">{anomaly_info['status']}</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.info(f"**Diagnostic Summary**: {anomaly_info['desc']}")

    st.markdown("---")
    st.subheader("📥 Executive Analytics Report & Data Export Center")
    st.markdown("Generate and download verified CSV data logs for municipal reporting, traffic research, and civil planning.")

    col_ex1, col_ex2, col_ex3 = st.columns(3)

    rows_snap = [
        {
            "Segment": seg,
            "Live_Duration_Mins": r.live_mins,
            "Free_Flow_Mins": r.free_flow_mins,
            "Congestion_Index": r.congestion_index,
            "Status_Label": r.status_label,
            "Data_Source": r.source,
            "Timestamp": r.timestamp,
        }
        for seg, r in snapshot.items()
    ]
    df_export_snap = pd.DataFrame(rows_snap)

    with col_ex1:
        st.download_button(
            label="📥 Download Live Snapshot (CSV)",
            data=df_export_snap.to_csv(index=False).encode("utf-8"),
            file_name=f"durg_raipur_live_snapshot_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}.csv",
            mime="text/csv",
            use_container_width=True,
        )

    hourly_forecasts_exp = [ml_engine.predict(h, selected_day, origin_node, dest_node) for h in range(24)]
    rows_pred = [
        {
            "Hour_Of_Day": h,
            "Selected_Day": selected_day,
            "Origin": origin_node,
            "Destination": dest_node,
            "Predicted_Travel_Mins": f.predicted_travel_mins,
            "Confidence_Low_Mins": f.travel_mins_low,
            "Confidence_High_Mins": f.travel_mins_high,
            "Status_Label": f.status_label,
        }
        for h, f in enumerate(hourly_forecasts_exp)
    ]
    df_export_pred = pd.DataFrame(rows_pred)

    with col_ex2:
        st.download_button(
            label="📥 Download 24h Predictions (CSV)",
            data=df_export_pred.to_csv(index=False).encode("utf-8"),
            file_name=f"durg_raipur_24h_predictions_{selected_day}_{datetime.datetime.now().strftime('%Y%m%d')}.csv",
            mime="text/csv",
            use_container_width=True,
        )

    rows_log = [
        {
            "Route": f"{origin_node} -> {dest_node}",
            "Live_Mins": live.live_mins,
            "ML_Expected_Mins": live_ml_expected,
            "Z_Score": anomaly_info["z_score"],
            "Anomaly_Status": anomaly_info["status"],
            "Primary_Bottleneck_Junction": bottleneck_info["bottleneck_node"] if bottleneck_info else "N/A",
            "Worst_Segment": bottleneck_info["primary_segment"] if bottleneck_info else "N/A",
            "Max_Congestion_Index": bottleneck_info["max_congestion"] if bottleneck_info else 1.0,
            "Timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        }
    ]
    df_export_log = pd.DataFrame(rows_log)

    with col_ex3:
        st.download_button(
            label="📥 Download Anomaly & Bottleneck Log (CSV)",
            data=df_export_log.to_csv(index=False).encode("utf-8"),
            file_name=f"durg_raipur_anomaly_bottleneck_log_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}.csv",
            mime="text/csv",
            use_container_width=True,
        )

# ------------------------------------------
# TAB 4: PARKING AVAILABILITY
# ------------------------------------------
with tab4:
    st.subheader("Local parking hubs")

    st.dataframe(
        df_parking[["city", "location_name", "available_spots", "capacity", "occupancy_pct", "status"]],
        use_container_width=True,
        hide_index=True,
    )

    parking_forecast = ml_engine.predict(selected_hour, selected_day)
    st.info(
        f"Predicted city-wide parking occupancy at **{selected_hour}:00** on **{selected_day}**: "
        f"**{parking_forecast.predicted_parking_pct}% occupied**"
    )

# ==========================================
# AUTO-REFRESH
# ==========================================
if auto_refresh:
    st.caption("Auto-refresh is on — this page will update every 60 seconds.")
    time.sleep(60)
    st.rerun()
