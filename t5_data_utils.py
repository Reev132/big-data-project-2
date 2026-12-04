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
    get_attractions_and_neighborhoods,
)
from hotels import hotel_search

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

    # Task 2 — read Alen's pre-computed CSV
    MONTH_NUMBER_TO_NAME = {
        7: "july",
        12: "december"
    }

    try:
        month_name = MONTH_NUMBER_TO_NAME.get(fields["month"])
        if month_name is None:
            raise ValueError(f"No outlook data available for month {fields['month']}. Available months: July and December.")
        results["t2_outlook"] = pd.read_csv(f"t2_outlook_{month_name}.csv")
    except Exception as e:
        results["t2_outlook"] = None
        results["t2_error"]  = str(e)

    # Task 4 — call Zenna's function directly
    try:
        from datetime import date
        check_in_date = date.fromisoformat(check_in)
        raw_hotels = hotel_search(check_in_date, nights, guests, max_price)
        rows = []
        for h in raw_hotels:
            rows.append({
                "name":            h["name"],
                "neighbourhood":   h["neighborhood"] or "Unknown",
                "latitude":        h["coords"][1],
                "longitude":       h["coords"][0],
                "cheapest_site":   h["cheapest_rate"]["name"] if h["cheapest_rate"] else "N/A",
                "price_per_night": h["cheapest_rate"]["rate"] if h["cheapest_rate"] else 0,
                "total_price":     h["total_price"],
                "retrieved_at":    datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "from_cache":      False,
            })
        results["t4_hotels"] = pd.DataFrame(rows)
    except Exception as e:
        results["t4_hotels"] = None
        results["t4_error"]  = str(e)

    # Task 6 — read Brian's pre-computed CSV
    try:
        results["t6_months"] = pd.read_csv("t6_best_months.csv")
    except Exception as e:
        results["t6_months"] = None
        results["t6_error"]  = str(e)

    # Task 8 — read Zenna's pre-computed CSVs
    try:
        results["t8_attractions"] = pd.read_csv(f"t8_attractions_{fields['month']}.csv")
        results["t8_neighborhoods"] = pd.read_csv(f"t8_neighbourhoods_{fields['month']}.csv")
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
