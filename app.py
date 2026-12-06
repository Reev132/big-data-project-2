"""
app.py — Task 5: Natural-Language Travel Assistant (web app)

Run with:   streamlit run app.py

Two pages (st.tabs):
  • Chat  — plain-English assistant grounded in Task 2/4/6/8 results
  • Map   — hotels (Task 4) and attractions (Task 8) on an OpenStreetMap map

API keys are read from environment variables only (see t5_llm_utils.py);
they are never shown on screen or requested from the user.
"""

import datetime

import pandas as pd
import streamlit as st

from t5_llm_utils import (
    parse_user_request,
    validate_parsed,
    generate_grounded_answer,
    build_followup,
    DECLINE_MESSAGE,
)
from t5_data_utils import (
    fetch_all_data,
    build_data_context,
    build_sources,
    _round_numeric,
    MONTH_NAMES,
)

st.set_page_config(page_title="NYC Travel Assistant", layout="wide")

CITY = "New York City"


# ─────────────────────────────────────────────────────────────────────────────
# Session state — survives Streamlit's per-interaction reruns
# ─────────────────────────────────────────────────────────────────────────────
def _init_state():
    defaults = {
        "messages": [],       # full chat transcript
        "collected": {},      # fields gathered so far, across turns
        "awaiting_field": None,
    }
    for key, val in defaults.items():
        st.session_state.setdefault(key, val)


_init_state()

tab_chat, tab_map = st.tabs(["💬 Chat Assistant", "🗺️ Map Explorer"])


# ─────────────────────────────────────────────────────────────────────────────
# CHAT PAGE
# ─────────────────────────────────────────────────────────────────────────────
with tab_chat:
    col_title, col_btn = st.columns([8, 2])
    with col_title:
        st.title("🗽 NYC Travel Assistant")
        st.caption("Ask me in plain English about planning your trip to New York City.")
    with col_btn:
        if st.button("🔄 New conversation", use_container_width=True):
            st.session_state.messages = []
            st.session_state.collected = {}
            st.session_state.awaiting_field = None
            st.rerun()

    st.divider()

    def _render_hotels(hotels):
        if hotels:
            st.markdown("**🏨 Hotels within your budget**")
            st.dataframe(
                pd.DataFrame(hotels),
                use_container_width=True, hide_index=True,
            )

    # Render the conversation so far
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            _render_hotels(msg.get("hotels"))
            if msg.get("sources"):
                with st.expander("📑 Where these numbers came from"):
                    st.markdown(msg["sources"])

    user_input = st.chat_input(
        "e.g. 'NYC for 3 nights from Dec 15 2026, 2 guests, budget $300/night'"
    )

    if user_input:
        st.session_state.messages.append({"role": "user", "content": user_input})
        with st.chat_message("user"):
            st.markdown(user_input)

        with st.chat_message("assistant"):
            reply, sources, hotels_table = "", "", None

            # 1 — Understand the request (LLM → JSON)
            with st.spinner("Understanding your request…"):
                try:
                    parsed = parse_user_request(user_input, st.session_state.messages)
                except Exception as e:
                    parsed = None
                    reply = f"Sorry, I couldn't understand that just now ({e}). Could you rephrase?"

            if parsed is not None:
                # Carry collected details across turns
                for k, v in parsed.items():
                    if v is not None:
                        st.session_state.collected[k] = v
                fields = st.session_state.collected

                # 2 — Validate / ask when unsure / decline out of scope
                status, detail = validate_parsed(fields)

                if status == "wrong_city":
                    reply = DECLINE_MESSAGE
                elif status == "missing":
                    st.session_state.awaiting_field = detail
                    # Acknowledge what we already have, then ask only for the rest
                    have = {
                        "check_in": fields.get("check_in"),
                        "nights": fields.get("nights"),
                        "budget/night": fields.get("max_price_per_night"),
                        "guests": fields.get("guests"),
                    }
                    have = {k: v for k, v in have.items() if v is not None}
                    ack = ""
                    if have:
                        got = ", ".join(f"{k}: {v}" for k, v in have.items())
                        ack = f"Got it so far — {got}.\n\n"
                    reply = ack + build_followup(detail)
                elif status == "invalid":
                    reply = f"Something looks off — {detail} Could you clarify?"
                else:
                    # 3 — Answer from facts only
                    st.session_state.awaiting_field = None
                    with st.spinner("Running the analysis (Tasks 2, 4, 6, 8)…"):
                        try:
                            results = fetch_all_data(
                                month=fields["month"],
                                check_in=fields["check_in"],
                                nights=fields["nights"],
                                guests=fields.get("guests") or 1,
                                max_price=fields["max_price_per_night"],
                            )
                        except Exception as e:
                            results = None
                            reply = f"Data error: {e}"

                    if results is not None:
                        data_ctx = build_data_context(results, fields)
                        with st.spinner("Writing your answer…"):
                            answer, passed = generate_grounded_answer(
                                user_input, data_ctx
                            )
                        if not passed:
                            answer += (
                                "\n\n> ⚠\ufe0f Some figures above could not be "
                                "verified against the source data — please "
                                "double-check them."
                            )
                        reply = answer
                        sources = build_sources(results)

                        # Always surface the hotel rates as a table, so they
                        # show regardless of how the LLM phrased its answer.
                        hdf = results.get("t4_hotels")
                        if hdf is not None and not hdf.empty:
                            cols = ["name", "neighbourhood", "price_per_night",
                                    "total_price", "cheapest_site"]
                            cols = [c for c in cols if c in hdf.columns]
                            hotels_table = (
                                hdf[cols].head(10).to_dict("records")
                            )

            st.markdown(reply)
            _render_hotels(hotels_table)
            if sources:
                with st.expander("📑 Where these numbers came from"):
                    st.markdown(sources)

        st.session_state.messages.append(
            {"role": "assistant", "content": reply,
             "sources": sources, "hotels": hotels_table}
        )


# ─────────────────────────────────────────────────────────────────────────────
# MAP PAGE
# ─────────────────────────────────────────────────────────────────────────────
with tab_map:
    st.title("🗺️ Explore New York City")
    st.caption("Map tiles & place data © OpenStreetMap contributors (ODbL).")

    col_month, col_budget = st.columns(2)
    with col_month:
        selected_month = st.selectbox(
            "Month",
            options=list(range(1, 13)),
            format_func=lambda m: MONTH_NAMES[m - 1],
            index=6,  # July — the month with precomputed attraction rankings
        )
    with col_budget:
        budget = st.number_input(
            "Nightly budget (USD)",
            min_value=50, max_value=2000, value=300, step=10,
        )

    if st.button("Load map", type="primary"):
        # Use the cached Dec-2026 hotel search window so repeat clicks are instant.
        check_in = "2026-12-15"
        with st.spinner("Loading hotels and attractions…"):
            results = fetch_all_data(
                month=selected_month,
                check_in=check_in,
                nights=3,
                guests=2,
                max_price=budget,
            )

        hotels_df = results.get("t4_hotels")
        attractions_df = results.get("t8_attractions")
        neigh_df = results.get("t8_neighbourhoods")

        # Build the combined map layer (hotels blue, attractions red)
        layers = []
        if hotels_df is not None and not hotels_df.empty:
            h = hotels_df[["lat", "lon"]].dropna().copy()
            h["color"] = "#1a73e8"   # blue — hotels
            h["size"] = 60
            layers.append(h)
        if attractions_df is not None and not attractions_df.empty:
            a = attractions_df[["lat", "lon"]].dropna().head(200).copy()
            a["color"] = "#e53935"   # red — attractions
            a["size"] = 40
            layers.append(a)

        if layers:
            st.map(pd.concat(layers, ignore_index=True), color="color", size="size")
            st.caption(
                "🔵 Task 4 hotels within budget  ·  🔴 Task 8 attractions  ·  "
                "© OpenStreetMap contributors (ODbL)"
            )
        else:
            st.info("No map data for this selection.")

        if results.get("t8_error"):
            st.warning(results["t8_error"])

        st.divider()
        col_a, col_n = st.columns(2)

        with col_a:
            st.subheader("🏛️ Top 10 places to visit")
            if attractions_df is not None and not attractions_df.empty:
                cols = [c for c in
                        ["name", "neighborhood", "score",
                         "avg_neighorhood_incidents", "num_nearby_hotels", "wiki"]
                        if c in attractions_df.columns]
                st.dataframe(
                    _round_numeric(attractions_df[cols].head(10)),
                    use_container_width=True, hide_index=True,
                )
                st.caption("Source: OpenStreetMap + NYC Open Data incident outlook.")
            else:
                st.info("Attraction rankings available for July only.")

        with col_n:
            st.subheader("🏘️ Top 5 neighbourhoods")
            if neigh_df is not None and not neigh_df.empty:
                cols = [c for c in
                        ["rank", "neighborhood", "score", "num_attractions",
                         "avg_incidents", "num_hotels_in_budget", "median_hotel_price"]
                        if c in neigh_df.columns]
                st.dataframe(
                    _round_numeric(neigh_df[cols].head(5)),
                    use_container_width=True, hide_index=True,
                )
                st.caption("Source: OpenStreetMap + NYC Open Data incident outlook.")
            else:
                st.info("Neighbourhood rankings available for July only.")

        # Hotel price provenance (live vs cached + age)
        meta = results.get("t4_meta")
        if meta:
            freshness = (
                f"cached, retrieved {meta['retrieved_at']} (~{meta['age']} old)"
                if meta["from_cache"] else f"live, retrieved {meta['retrieved_at']}"
            )
            st.caption(f"🏨 Hotel prices: Xotelo API — {freshness}.")
