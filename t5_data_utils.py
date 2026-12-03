"""
data_utils.py
─────────────
Helpers for fetching data from teammate functions and formatting
it as text to send to the LLM.
"""

import datetime
import pandas as pd
import streamlit as st

# Import stubs — swap these for real imports as teammates finish
from t5_task_stubs import (
    get_monthly_outlook,
    search_hotels,
    get_best_months,
    get_attractions_and_neighborhoods,
)

# When Brian shares his real module, replace the stub import above with:
# from task6 import get_best_months


# ── Fetch all data for a request ─────────────────────────────────────────────
# st.cache_data means Streamlit won't re-run this if called with the same
# arguments — no redundant API calls on every click!
@st.cache_data(ttl=3600, show_spinner=False)
def fetch_all_data(
    month: int,
    check_in: str,
    nights: int,
    guests: int,
    max_price: float,
) -> dict:
    """
    Calls Task 2, 4, 6, and 8 functions and returns all results in one dict.
    Cached for 1 hour per unique combination of arguments.
    """
    results = {}

    try:
        results["t2_outlook"] = get_monthly_outlook(month)
    except Exception as e:
        results["t2_outlook"] = None
        results["t2_error"]   = str(e)

    try:
        results["t4_hotels"] = search_hotels(check_in, nights, guests, max_price)
    except Exception as e:
        results["t4_hotels"] = None
        results["t4_error"]  = str(e)

    try:
        results["t6_months"] = get_best_months()
    except Exception as e:
        results["t6_months"] = None
        results["t6_error"]  = str(e)

    try:
        results["t8_attractions"], results["t8_neighborhoods"] = \
            get_attractions_and_neighborhoods(month)
    except Exception as e:
        results["t8_attractions"]  = None
        results["t8_neighborhoods"] = None
        results["t8_error"]        = str(e)

    results["fetched_at"] = datetime.datetime.now().isoformat()
    return results


# ── Format results as text for the LLM ───────────────────────────────────────
def build_data_context(results: dict, fields: dict) -> str:
    """
    Serialises all DataFrames as CSV text so the LLM can read them.
    Sends only the top rows to keep the prompt a reasonable size.
    """
    parts = []

    if results.get("t2_outlook") is not None:
        parts.append(
            f"=== NEIGHBOURHOOD INCIDENT DATA (Month {fields['month']}) ===\n"
            + results["t2_outlook"].to_csv(index=False)
        )

    if results.get("t4_hotels") is not None:
        df = results["t4_hotels"]
        parts.append(
            "=== AVAILABLE HOTELS (within budget) ===\n"
            + df.head(20).to_csv(index=False)
        )

    if results.get("t6_months") is not None:
        parts.append(
            "=== BEST MONTHS TO VISIT ===\n"
            + results["t6_months"].to_csv(index=False)
        )

    if results.get("t8_attractions") is not None:
        parts.append(
            "=== TOP ATTRACTIONS ===\n"
            + results["t8_attractions"].head(10).to_csv(index=False)
        )

    if results.get("t8_neighborhoods") is not None:
        parts.append(
            "=== BEST NEIGHBOURHOODS ===\n"
            + results["t8_neighborhoods"].head(5).to_csv(index=False)
        )

    return "\n\n".join(parts)


# ── Build a human-readable sources string ────────────────────────────────────
def build_sources(results: dict) -> str:
    """Returns a markdown string crediting each data source."""
    fetched = results.get("fetched_at", "unknown time")

    hotels_df = results.get("t4_hotels")
    if hotels_df is not None and not hotels_df.empty:
        from_cache   = hotels_df["from_cache"].iloc[0]
        retrieved_at = hotels_df["retrieved_at"].iloc[0]
        hotel_src = (
            f"💾 Hotel prices: Xotelo API (**cached**, retrieved {retrieved_at})"
            if from_cache
            else f"🌐 Hotel prices: Xotelo API (**live**, retrieved {retrieved_at})"
        )
    else:
        hotel_src = "🏨 Hotel prices: unavailable"

    return "\n".join([
        f"🕐 Data assembled: {fetched}",
        hotel_src,
        "📊 Incident data: NYC Open Data (2022–2024)",
        "🌡️ Temperature data: city_temperature.csv",
        "🗺️ Attractions: © OpenStreetMap contributors (ODbL)",
    ])
