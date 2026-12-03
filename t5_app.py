"""
app.py
──────
Task 5 — Natural-Language Assistant Web App
Run with:  streamlit run app.py

Two pages via st.tabs:
  💬 Chat   — plain-English assistant
  🗺️ Map    — hotel + attraction explorer
"""

import json
import datetime
import pandas as pd
import streamlit as st

from llm_utils  import (
    parse_user_request,
    validate_parsed,
    generate_answer,
    number_check,
    FOLLOWUP_QUESTIONS,
    DECLINE_MESSAGE,
    REQUIRED_FIELDS,
)
from data_utils import fetch_all_data, build_data_context, build_sources

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="NYC Travel Assistant",
    page_icon="🗽",
    layout="wide",
)

CITY = "New York City"

MONTH_NAMES = [
    "January","February","March","April","May","June",
    "July","August","September","October","November","December"
]


# ── Session state initialisation ──────────────────────────────────────────────
def _init_state():
    defaults = {
        "messages":        [],   # list of {role, content, sources?}
        "collected":       {},   # fields accumulated across turns
        "awaiting_field":  None, # which field we last asked about
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val

_init_state()


# ── Tabs ──────────────────────────────────────────────────────────────────────
tab_chat, tab_map = st.tabs(["💬 Chat Assistant", "🗺️ Map Explorer"])


# ═══════════════════════════════════════════════════════════════════════════════
#  CHAT PAGE
# ═══════════════════════════════════════════════════════════════════════════════
with tab_chat:
    st.title("🗽 NYC Travel Assistant")
    st.caption("Ask me anything about planning your trip to New York City.")

    # New conversation button
    col_title, col_btn = st.columns([8, 2])
    with col_btn:
        if st.button("🔄 New conversation", use_container_width=True):
            st.session_state.messages       = []
            st.session_state.collected      = {}
            st.session_state.awaiting_field = None
            st.rerun()

    st.divider()

    # ── Render conversation history ───────────────────────────────────────────
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg.get("sources"):
                with st.expander("📋 Data sources & timestamps"):
                    st.caption(msg["sources"])

    # ── Chat input ────────────────────────────────────────────────────────────
    user_input = st.chat_input(
        f"e.g. 'I'm going to NYC for 3 nights in July, budget $180/night'"
    )

    if user_input:
        # Show user message immediately
        st.session_state.messages.append({"role": "user", "content": user_input})
        with st.chat_message("user"):
            st.markdown(user_input)

        # ── Process the message ───────────────────────────────────────────────
        with st.chat_message("assistant"):

            # 1. Parse with LLM
            with st.spinner("Understanding your request…"):
                try:
                    parsed = parse_user_request(
                        user_input,
                        st.session_state.messages,
                    )
                except Exception as e:
                    st.error(f"Couldn't parse your message: {e}")
                    st.stop()

            # Merge new values into accumulated fields (carry info across turns)
            for k, v in parsed.items():
                if v is not None:
                    st.session_state.collected[k] = v

            fields = st.session_state.collected

            # 2. Validate
            status, detail = validate_parsed(fields)

            if status == "wrong_city":
                reply   = DECLINE_MESSAGE
                sources = ""

            elif status == "missing":
                reply   = FOLLOWUP_QUESTIONS.get(detail, f"Could you tell me more about {detail}?")
                sources = ""
                st.session_state.awaiting_field = detail

            elif status == "invalid":
                reply   = f"🤔 Something seems off — {detail}\nCould you clarify?"
                sources = ""

            else:
                # 3. All fields present — fetch real data
                with st.spinner("📊 Fetching data from your teammates' outputs…"):
                    try:
                        results = fetch_all_data(
                            month     = fields["month"],
                            check_in  = fields["check_in"],
                            nights    = fields["nights"],
                            guests    = fields.get("guests", 1),
                            max_price = fields["max_price_per_night"],
                        )
                    except Exception as e:
                        st.error(f"Data fetch error: {e}")
                        st.stop()

                # 4. Format data as text
                data_ctx = build_data_context(results, fields)

                # 5. Generate LLM answer and number-check it
                with st.spinner("✍️ Writing your personalised answer…"):
                    answer = generate_answer(user_input, data_ctx)

                    if not number_check(answer, data_ctx):
                        # Retry once
                        answer = generate_answer(user_input, data_ctx)
                        if not number_check(answer, data_ctx):
                            # Fallback: show tables directly
                            answer = (
                                "⚠️ I couldn't fully verify my answer, "
                                "so here's the raw data instead:\n\n"
                            )
                            if results.get("t4_hotels") is not None:
                                answer += "**Available hotels:**\n"
                                answer += results["t4_hotels"][
                                    ["name","neighbourhood","price_per_night","cheapest_site"]
                                ].head(5).to_markdown(index=False)

                reply   = answer
                sources = build_sources(results)

            # Render the reply
            st.markdown(reply)
            if sources:
                with st.expander("📋 Data sources & timestamps"):
                    st.caption(sources)

        # Save to history
        st.session_state.messages.append({
            "role":    "assistant",
            "content": reply,
            "sources": sources if "sources" in dir() else "",
        })


# ═══════════════════════════════════════════════════════════════════════════════
#  MAP PAGE
# ═══════════════════════════════════════════════════════════════════════════════
with tab_map:
    st.title("🗺️ Explore New York City")
    st.caption("© OpenStreetMap contributors (ODbL)")

    col_month, col_budget = st.columns(2)
    with col_month:
        selected_month = st.selectbox(
            "📅 Month",
            options=list(range(1, 13)),
            format_func=lambda m: MONTH_NAMES[m - 1],
            index=6,   # default to July
        )
    with col_budget:
        budget = st.number_input(
            "💰 Nightly budget (USD)",
            min_value=50,
            max_value=2000,
            value=180,
            step=10,
        )

    if st.button("🔍 Load map", use_container_width=False):
        with st.spinner("Loading hotels and attractions…"):

            # Pick a check-in date ~90 days from now for hotel pricing
            check_in = (
                datetime.date.today() + datetime.timedelta(days=90)
            ).strftime("%Y-%m-%d")

            results = fetch_all_data(
                month     = selected_month,
                check_in  = check_in,
                nights    = 1,
                guests    = 1,
                max_price = budget,
            )

        hotels_df      = results.get("t4_hotels")
        attractions_df = results.get("t8_attractions")
        neighborhoods_df = results.get("t8_neighborhoods")

        # ── Build map dataframe ───────────────────────────────────────────────
        # st.map needs "lat" and "lon" columns;
        # optional "color" (hex) and "size" columns for styling
        map_rows = []

        if hotels_df is not None and not hotels_df.empty:
            h = hotels_df[["latitude", "longitude"]].copy()
            h.columns = ["lat", "lon"]
            h["color"] = "#1a73e8"   # blue — hotels
            h["size"]  = 60
            map_rows.append(h)

        if attractions_df is not None and not attractions_df.empty:
            a = attractions_df[["latitude", "longitude"]].copy()
            a.columns = ["lat", "lon"]
            a["color"] = "#e53935"   # red — attractions
            a["size"]  = 90
            map_rows.append(a)

        if map_rows:
            combined = pd.concat(map_rows, ignore_index=True)
            st.map(combined, color="color", size="size")
            st.caption(
                "🔵 Hotels within budget  🔴 Top attractions  "
                "| © OpenStreetMap contributors (ODbL)"
            )
        else:
            st.info("No map data available yet — check that teammate outputs are loaded.")

        st.divider()

        # ── Tables below the map ──────────────────────────────────────────────
        col_attr, col_hood = st.columns(2)

        with col_attr:
            st.subheader("🏛️ Top 10 Places to Visit")
            if attractions_df is not None and not attractions_df.empty:
                display_cols = [
                    c for c in
                    ["name", "type", "neighbourhood", "avg_incidents",
                     "hotels_within_1km", "cheapest_hotel_price"]
                    if c in attractions_df.columns
                ]
                st.dataframe(
                    attractions_df[display_cols].head(10),
                    use_container_width=True,
                    hide_index=True,
                )
                st.caption("Incident data: NYC Open Data (2022–2024)")
            else:
                st.info("Attraction data not yet available.")

        with col_hood:
            st.subheader("🏘️ Top 5 Neighbourhoods")
            if neighborhoods_df is not None and not neighborhoods_df.empty:
                display_cols = [
                    c for c in
                    ["neighbourhood", "num_attractions", "avg_incidents",
                     "num_hotels_in_budget", "median_hotel_price", "rank"]
                    if c in neighborhoods_df.columns
                ]
                st.dataframe(
                    neighborhoods_df[display_cols].head(5),
                    use_container_width=True,
                    hide_index=True,
                )
                st.caption("Incident data: NYC Open Data (2022–2024)")
            else:
                st.info("Neighbourhood data not yet available.")
