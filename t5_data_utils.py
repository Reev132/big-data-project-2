"""
t5_data_utils.py
────────────────
Helpers for the Task 5 web app: run the Task 2, 4, 6 and 8 code,
turn the results into text for the LLM, and build the on-screen
"where the numbers came from" credits.

All data access is cached (st.cache_data) so repeat clicks don't
re-read files or re-hit the hotel API.
"""

import ast
import datetime
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

# Task 2 (incident outlook) and Task 4 (hotel search) real code
from summarize import buildOutlook, pickLists
from hotels import hotel_search, HOTELS

CACHE_DIR = Path("cache")

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

# Task 8 outputs only exist for July (see attractions.py).
# Map month-number -> filename suffix for whichever months we have precomputed.
MONTH_NUMBER_TO_NAME = {7: "july"}


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────
def _parse_coords(value):
    """Attractions store coords as a '(lon, lat)' string. Return (lat, lon)."""
    try:
        lon, lat = ast.literal_eval(value)
        return float(lat), float(lon)
    except Exception:
        return None, None


def _rate_cache_path(hotel_key, chk_in: date, chk_out: date) -> Path:
    return CACHE_DIR / f"rates_{hotel_key}_{chk_in}_{chk_out}.json"


def _humanize_age(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 90:
        return f"{seconds} seconds"
    minutes = seconds // 60
    if minutes < 90:
        return f"{minutes} minutes"
    hours = minutes // 60
    if hours < 48:
        return f"{hours} hours"
    return f"{hours // 24} days"


# ─────────────────────────────────────────────────────────────────────────────
# Task 4 — hotel search, with honest live/cached reporting
# ─────────────────────────────────────────────────────────────────────────────
def _get_hotels(check_in: str, nights: int, guests: int, max_price: float):
    """
    Run the Task 4 hotel_search and return (DataFrame, meta).

    meta tells the UI whether prices came from cache and how old they are,
    by inspecting the on-disk rate cache *before* the search runs.
    """
    check_in_date = date.fromisoformat(check_in)
    check_out_date = check_in_date + timedelta(days=nights)

    # Inspect cache state before calling (so we can report live vs cached).
    existing_mtimes = []
    all_cached = True
    for h in HOTELS:
        p = _rate_cache_path(h["key"], check_in_date, check_out_date)
        if p.exists():
            existing_mtimes.append(p.stat().st_mtime)
        else:
            all_cached = False

    raw_hotels = hotel_search(check_in_date, nights, guests, max_price)

    rows = []
    for h in raw_hotels:
        lon, lat = h["coords"]
        rate = h.get("cheapest_rate")
        rows.append({
            "name":            h["name"],
            "neighbourhood":   h.get("neighborhood") or "Unknown",
            "lat":             lat,
            "lon":             lon,
            "cheapest_site":   rate["name"] if rate else "N/A",
            "price_per_night": rate["rate"] if rate else None,
            "total_price":     h.get("total_price"),
        })

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values("price_per_night").reset_index(drop=True)

    now = datetime.datetime.now()
    if all_cached and existing_mtimes:
        retrieved = datetime.datetime.fromtimestamp(min(existing_mtimes))
        meta = {
            "from_cache":   True,
            "retrieved_at": retrieved.strftime("%Y-%m-%d %H:%M:%S"),
            "age":          _humanize_age((now - retrieved).total_seconds()),
            "check_in":     check_in,
            "nights":       nights,
        }
    else:
        meta = {
            "from_cache":   False,
            "retrieved_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "age":          "just now (live)",
            "check_in":     check_in,
            "nights":       nights,
        }
    return df, meta


# ─────────────────────────────────────────────────────────────────────────────
# Task 8 — attractions + neighbourhoods (precomputed CSVs)
# ─────────────────────────────────────────────────────────────────────────────
def _load_attractions(month: int):
    name = MONTH_NUMBER_TO_NAME.get(month)
    if name is None:
        return None
    df = pd.read_csv(f"t8_attractions_{name}.csv", comment="#")
    latlon = df["coords"].apply(_parse_coords)
    df["lat"] = [p[0] for p in latlon]
    df["lon"] = [p[1] for p in latlon]
    return df


def _load_neighbourhoods(month: int):
    name = MONTH_NUMBER_TO_NAME.get(month)
    if name is None:
        return None
    return pd.read_csv(f"t8_neighborhoods_{name}.csv", comment="#")


# ─────────────────────────────────────────────────────────────────────────────
# Orchestrator — run Tasks 2, 4, 6, 8 for one request. Cached per-args.
# ─────────────────────────────────────────────────────────────────────────────
@st.cache_data(ttl=3600, show_spinner=False)
def fetch_all_data(
    month: int,
    check_in: str,
    nights: int,
    guests: int,
    max_price: float,
) -> dict:
    """Call Task 2/4/6/8 code and return every result in one dict."""
    results = {}

    # Task 2 — incident outlook for the chosen month
    try:
        outlook = buildOutlook("neighbourhood_month.parquet", month)
        results["t2_outlook"] = pickLists(outlook)
    except Exception as e:
        results["t2_outlook"] = None
        results["t2_error"] = str(e)

    # Task 4 — live/cached hotel search
    try:
        hotels_df, hotels_meta = _get_hotels(check_in, nights, guests, max_price)
        results["t4_hotels"] = hotels_df
        results["t4_meta"] = hotels_meta
    except Exception as e:
        results["t4_hotels"] = None
        results["t4_error"] = str(e)

    # Task 6 — best months to visit (precomputed)
    try:
        results["t6_months"] = pd.read_csv("t6_best_months.csv")
    except Exception as e:
        results["t6_months"] = None
        results["t6_error"] = str(e)

    # Task 8 — attractions + neighbourhoods (precomputed, July only)
    try:
        attractions = _load_attractions(month)
        neighbourhoods = _load_neighbourhoods(month)
        if attractions is None:
            results["t8_error"] = (
                f"Attraction/neighbourhood rankings are only precomputed for "
                f"{', '.join(MONTH_NAMES[m - 1] for m in MONTH_NUMBER_TO_NAME)}."
            )
        results["t8_attractions"] = attractions
        results["t8_neighbourhoods"] = neighbourhoods
    except Exception as e:
        results["t8_attractions"] = None
        results["t8_neighbourhoods"] = None
        results["t8_error"] = str(e)

    results["fetched_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return results


# ─────────────────────────────────────────────────────────────────────────────
# Serialise results as text for the LLM (facts-only answering)
# ─────────────────────────────────────────────────────────────────────────────
def build_data_context(results: dict, fields: dict) -> str:
    parts = []

    # The validated request itself — so the assistant can restate the user's
    # budget / nights / guests and still pass the number check.
    req_lines = ["=== YOUR REQUEST ==="]
    for key in ("check_in", "nights", "guests", "max_price_per_night", "month"):
        if fields.get(key) is not None:
            req_lines.append(f"{key},{fields[key]}")
    parts.append("\n".join(req_lines))

    if results.get("t2_outlook") is not None:
        parts.append(
            f"=== NEIGHBOURHOOD INCIDENT OUTLOOK (month {fields['month']}, "
            f"2022–2024 average, from NYC Open Data) ===\n"
            + results["t2_outlook"].to_csv(index=False)
        )

    if results.get("t4_hotels") is not None and not results["t4_hotels"].empty:
        meta = results.get("t4_meta", {})
        parts.append(
            f"=== HOTELS WITHIN BUDGET (check-in {meta.get('check_in')}, "
            f"{meta.get('nights')} nights, Xotelo prices, "
            f"{'cached' if meta.get('from_cache') else 'live'}) ===\n"
            + results["t4_hotels"].head(20).to_csv(index=False)
        )

    if results.get("t6_months") is not None:
        parts.append(
            "=== BEST MONTHS TO VISIT (lower score = better; rank 1 = best) ===\n"
            + results["t6_months"].to_csv(index=False)
        )

    if results.get("t8_attractions") is not None:
        cols = ["name", "score", "neighborhood",
                "avg_neighorhood_incidents", "num_nearby_hotels", "wiki"]
        cols = [c for c in cols if c in results["t8_attractions"].columns]
        parts.append(
            "=== TOP ATTRACTIONS ===\n"
            + _round_numeric(results["t8_attractions"][cols].head(10)).to_csv(index=False)
        )

    if results.get("t8_neighbourhoods") is not None:
        parts.append(
            "=== BEST NEIGHBOURHOODS ===\n"
            + _round_numeric(results["t8_neighbourhoods"].head(5)).to_csv(index=False)
        )

    return "\n\n".join(parts)


def _round_numeric(df: pd.DataFrame, decimals: int = 2) -> pd.DataFrame:
    """Round float columns so the LLM copies clean, verifiable numbers."""
    df = df.copy()
    for col in df.select_dtypes(include="float").columns:
        df[col] = df[col].round(decimals)
    return df


# ─────────────────────────────────────────────────────────────────────────────
# On-screen source credits
# ─────────────────────────────────────────────────────────────────────────────
def build_sources(results: dict) -> str:
    lines = [f"- Data assembled: {results.get('fetched_at', 'unknown time')}"]

    meta = results.get("t4_meta")
    if meta:
        if meta["from_cache"]:
            lines.append(
                f"- Hotel prices: Xotelo API (**cached**, retrieved "
                f"{meta['retrieved_at']}, ~{meta['age']} old)"
            )
        else:
            lines.append(
                f"- Hotel prices: Xotelo API (**live**, retrieved "
                f"{meta['retrieved_at']})"
            )
    else:
        lines.append("- Hotel prices: unavailable")

    lines += [
        "- Incident outlook: NYC Open Data complaints (2022–2024 average)",
        "- Best months: city_temperature.csv + NYC Open Data incidents",
        "- Attractions & neighbourhoods: © OpenStreetMap contributors (ODbL)",
    ]
    return "\n".join(lines)
