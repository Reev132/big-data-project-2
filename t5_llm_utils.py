"""
llm_utils.py
─────────────
All LLM calls go here — parsing, answering, and the number-check.
Uses Groq (openai/gpt-oss-120b) as required by the assignment.
Temperature is always 0 per assignment rules.
"""

import os
import re
import json
import time
import httpx

# ── Config ──────────────────────────────────────────────────────────────────
GROQ_API_KEY  = os.environ.get("GROQ_API_KEY", "")
GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
MODEL         = "openai/gpt-oss-120b"
CITY          = "New York City"
CITY_ALIASES  = {"new york", "new york city", "nyc", "ny"}

# ── System prompts ───────────────────────────────────────────────────────────
_PARSER_SYSTEM = f"""
You are a travel-request parser for {CITY}.
Extract the following fields from the user's message and return ONLY valid JSON — 
no explanation, no markdown, no backticks:

{{
  "city":                 string or null,
  "check_in":             "YYYY-MM-DD" or null,
  "nights":               integer or null,
  "guests":               integer or null,
  "max_price_per_night":  float or null,
  "month":                integer 1-12 or null,
  "preferences":          string or null
}}

Rules:
- Infer "month" from "check_in" when possible.
- Default "guests" to 1 only if the user clearly implies a solo trip; otherwise null.
- If the user mentions a city other than {CITY}, still extract it accurately.
- Never invent values; use null when unsure.
""".strip()

_ANSWERER_SYSTEM = f"""
You are a friendly travel assistant for {CITY}.
You will receive real data about hotels, neighbourhood incident levels,
attractions, and best months. Write a warm, helpful answer using ONLY
the numbers from the data provided.

Rules:
- Use ONLY numbers that appear in the data you are given.
- Never invent or estimate figures.
- Describe areas using "reported incidents", never "dangerous" or "safe".
- Keep the answer under 300 words.
- Use markdown for light formatting (bold for hotel names, bullet lists).
""".strip()


# ── Core HTTP call ───────────────────────────────────────────────────────────
def _groq_call(messages: list[dict], max_tokens: int = 1000) -> str:
    """Make one call to the Groq API and return the reply text."""
    if not GROQ_API_KEY:
        raise ValueError("GROQ_API_KEY environment variable is not set.")

    response = httpx.post(
        GROQ_ENDPOINT,
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type":  "application/json",
        },
        json={
            "model":       MODEL,
            "messages":    messages,
            "temperature": 0,
            "max_tokens":  max_tokens,
        },
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


# ── Step 1: Parse user message → structured JSON ─────────────────────────────
def parse_user_request(user_message: str, history: list[dict]) -> dict:
    """
    Sends the user's message (plus recent history) to the LLM and returns
    a dict with the 7 required fields. Raises ValueError on bad JSON.
    """
    messages = [{"role": "system", "content": _PARSER_SYSTEM}]

    # Include up to 6 recent turns for context (helps with follow-up answers)
    for msg in history[-6:]:
        messages.append({"role": msg["role"], "content": msg["content"]})

    messages.append({"role": "user", "content": user_message})

    raw = _groq_call(messages, max_tokens=400)

    # Strip accidental markdown fences
    cleaned = raw.replace("```json", "").replace("```", "").strip()

    parsed = json.loads(cleaned)   # raises json.JSONDecodeError on bad output

    # Ensure all 7 keys exist (fill missing ones with None)
    expected_keys = ["city", "check_in", "nights", "guests",
                     "max_price_per_night", "month", "preferences"]
    for key in expected_keys:
        parsed.setdefault(key, None)

    return parsed


# ── Step 2: Validate the parsed fields ──────────────────────────────────────
REQUIRED_FIELDS = ["check_in", "nights", "max_price_per_night", "month"]

FOLLOWUP_QUESTIONS = {
    "check_in":            "What dates are you planning to visit? (e.g. 'July 10th' or '2027-07-10')",
    "nights":              "How many nights are you planning to stay?",
    "max_price_per_night": "What's your nightly hotel budget in USD?",
    "month":               "Which month are you visiting? I need that to pull the right incident and attraction data.",
}

DECLINE_MESSAGE = (
    f"I'm sorry, I can only help with travel to **{CITY}**! 🗽\n\n"
    f"I don't have data for other cities. "
    f"Would you like help planning a trip to {CITY} instead?"
)

def validate_parsed(fields: dict) -> tuple[str, str | None]:
    """
    Returns:
      ("ok",          None)        — all good, proceed
      ("wrong_city",  city_name)   — user asked about a different city
      ("missing",     field_name)  — a required field is absent
      ("invalid",     reason)      — value present but nonsensical
    """
    # Check city
    city_val = (fields.get("city") or "").strip().lower()
    if city_val and city_val not in CITY_ALIASES:
        return ("wrong_city", fields["city"])

    # Check required fields
    for field in REQUIRED_FIELDS:
        if fields.get(field) is None:
            return ("missing", field)

    # Sanity checks
    if fields["nights"] <= 0:
        return ("invalid", "Number of nights must be at least 1.")
    if fields["max_price_per_night"] <= 0:
        return ("invalid", "Budget must be a positive dollar amount.")
    if not (1 <= fields["month"] <= 12):
        return ("invalid", "Month must be between 1 and 12.")

    # Validate date format
    import datetime
    try:
        datetime.datetime.strptime(fields["check_in"], "%Y-%m-%d")
    except ValueError:
        return ("missing", "check_in")

    return ("ok", None)


# ── Step 3: Generate a grounded answer from real data ───────────────────────
def generate_answer(user_question: str, data_context: str) -> str:
    """Call the LLM with real data and return a friendly answer."""
    user_msg = (
        f"Traveler's question: {user_question}\n\n"
        f"Use ONLY the following real data to answer:\n\n"
        f"{data_context}"
    )
    messages = [
        {"role": "system", "content": _ANSWERER_SYSTEM},
        {"role": "user",   "content": user_msg},
    ]
    return _groq_call(messages, max_tokens=800)


# ── Step 4: Number-check ─────────────────────────────────────────────────────
# Small integers (1–12 for months, years, etc.) that the LLM may use
# legitimately without them appearing verbatim in the data.
_ALLOWED_SMALL = (
    {str(i) for i in range(1, 13)}          # months / small counts
    | {"2022", "2023", "2024", "2025", "2026", "2027"}  # years
)

def _extract_numbers(text: str) -> set[str]:
    """Return every numeric token in text (integers and decimals)."""
    return set(re.findall(r"\b\d+(?:\.\d+)?\b", text))

def number_check(llm_answer: str, data_context: str) -> bool:
    """
    Returns True if every number in the LLM's answer either:
      - appears in the data context, OR
      - is in _ALLOWED_SMALL
    Returns False otherwise (meaning the LLM hallucinated a number).
    """
    answer_nums = _extract_numbers(llm_answer)
    data_nums   = _extract_numbers(data_context)
    unverified  = answer_nums - data_nums - _ALLOWED_SMALL
    if unverified:
        print(f"[number_check]  Unverified numbers: {unverified}")
    return len(unverified) == 0
