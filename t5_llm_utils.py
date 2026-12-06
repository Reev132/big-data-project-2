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
import requests
from dotenv import load_dotenv
load_dotenv()

# ─ Config
GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
MODEL         = "openai/gpt-oss-120b"
CITY          = "New York City"
CITY_ALIASES  = {"new york", "new york city", "nyc", "ny"}

# ─ System prompts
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
- If the user gives a month and day but NO year, assume the soonest date on or
  after today and output a full "YYYY-MM-DD" (do NOT return null just because the
  year was omitted).
- Default "guests" to 1 only if the user clearly implies a solo trip; otherwise null.
- If the user mentions a city other than {CITY}, still extract it accurately.
- Carry over any details the user already gave earlier in the conversation; only
  use null for fields the user has genuinely not provided yet.
- Apart from the year-inference rule above, never invent values; use null when unsure.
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


# ─ Core HTTP call
def _groq_call(messages: list[dict], max_tokens: int = 1000, retries: int = 4) -> str:
    """Make one call to the Groq API and return the reply text.

    Retries with backoff on 429 (rate limit) / 5xx, honouring the
    Retry-After header when present.
    """
    for attempt in range(retries):
        r = requests.post(
            GROQ_ENDPOINT,
            headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"},
            json={
                "model":       MODEL,
                "temperature": 0,
                "max_completion_tokens": max_tokens,
                "messages":    messages,
            },
            timeout=180,
        )
        if r.status_code in (429, 500, 502, 503) and attempt < retries - 1:
            wait = float(r.headers.get("Retry-After", 2 ** attempt))
            time.sleep(min(wait, 30))
            continue
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


# - Step 1: Parse user message → structured JSON
def parse_user_request(user_message: str, history: list[dict]) -> dict:
    """
    Sends the user's message (plus recent history) to the LLM and returns
    a dict with the 7 required fields. Raises ValueError on bad JSON.
    """
    import datetime
    today = datetime.date.today().isoformat()
    system = _PARSER_SYSTEM + f"\n\nToday's date is {today}."
    messages = [{"role": "system", "content": system}]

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


# ─ Step 2: Validate the parsed fields 
REQUIRED_FIELDS = ["check_in", "nights", "max_price_per_night", "month"]

FOLLOWUP_QUESTIONS = {
    "check_in":            "your check-in date (e.g. 'July 10th' or '2027-07-10')",
    "nights":              "how many nights you'll stay",
    "max_price_per_night": "your nightly hotel budget in USD",
    "month":               "which month you're visiting",
}


def build_followup(missing: list[str]) -> str:
    """Compose a single friendly question asking for all missing fields."""
    parts = [FOLLOWUP_QUESTIONS.get(f, f) for f in missing]
    if len(parts) == 1:
        return f"Could you tell me {parts[0]}?"
    if len(parts) == 2:
        return f"Could you tell me {parts[0]} and {parts[1]}?"
    return "Could you tell me " + ", ".join(parts[:-1]) + f", and {parts[-1]}?"

DECLINE_MESSAGE = (
    f"I'm sorry, I can only help with travel to **{CITY}**! 🗽\n\n"
    f"I don't have data for other cities. "
    f"Would you like help planning a trip to {CITY} instead?"
)

def validate_parsed(fields: dict):
    """
    Returns:
      ("ok",          None)            — all good, proceed
      ("wrong_city",  city_name)       — user asked about a different city
      ("missing",     [field, ...])    — one or more required fields absent
      ("invalid",     reason)          — value present but nonsensical
    """
    # Check city
    city_val = (fields.get("city") or "").strip().lower()
    if city_val and city_val not in CITY_ALIASES:
        return ("wrong_city", fields["city"])

    # Collect ALL missing required fields so we can ask for them in one go
    missing = [f for f in REQUIRED_FIELDS if fields.get(f) is None]
    # If check_in is present but unparseable, treat it as missing too
    if fields.get("check_in") is not None:
        import datetime
        try:
            datetime.datetime.strptime(fields["check_in"], "%Y-%m-%d")
        except (ValueError, TypeError):
            if "check_in" not in missing:
                missing.append("check_in")
    if missing:
        return ("missing", missing)

    # Sanity checks
    if fields["nights"] <= 0:
        return ("invalid", "Number of nights must be at least 1.")
    if fields["max_price_per_night"] <= 0:
        return ("invalid", "Budget must be a positive dollar amount.")
    if not (1 <= fields["month"] <= 12):
        return ("invalid", "Month must be between 1 and 12.")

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
    return _groq_call(messages, max_tokens=8000)


def generate_grounded_answer(
    user_question: str, data_context: str, retries: int = 2
) -> tuple[str, bool]:
    """
    Generate an answer and apply the Task-2 style number check before showing
    it. If the answer contains numbers not grounded in the data, ask the model
    to rewrite it (up to `retries` times). Returns (answer, passed_check).
    """
    answer = generate_answer(user_question, data_context)
    if number_check(answer, data_context):
        return answer, True

    for _ in range(retries):
        correction = (
            "Your previous answer included numbers that are not present in the "
            "provided data. Rewrite it using ONLY numbers that appear verbatim "
            "in the data. Do not calculate, round, average, or invent any figure."
        )
        messages = [
            {"role": "system", "content": _ANSWERER_SYSTEM},
            {"role": "user", "content":
                f"Traveler's question: {user_question}\n\n"
                f"Use ONLY the following real data to answer:\n\n{data_context}"},
            {"role": "assistant", "content": answer},
            {"role": "user", "content": correction},
        ]
        answer = _groq_call(messages, max_tokens=8000)
        if number_check(answer, data_context):
            return answer, True

    return answer, False


# ── Step 4: Number-check (same idea as Task 2's validateSummary) ────────────
# In the ANSWER (prose) a comma means a thousands separator: "46,668.0".
# In the DATA CONTEXT (CSV) a comma is a column delimiter, so we must NOT
# merge "145,435" into one number. Hence the two patterns below.
_PROSE_NUM = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")   # thousands-aware
_CSV_NUM   = re.compile(r"\d+(?:\.\d+)?")              # comma = delimiter

# Small counts (1–12) and recent years the LLM may legitimately use even if
# they are not echoed verbatim from the data.
_ALLOWED_EXTRA = (
    {float(i) for i in range(1, 13)}
    | {2022.0, 2023.0, 2024.0, 2025.0, 2026.0, 2027.0}
)

def number_check(llm_answer: str, data_context: str) -> bool:
    """
    Returns True if every number in the LLM's answer either appears in the
    data context or is an allowed small count / recent year. Returns False
    if the LLM introduced a number that is not grounded in the data.
    """
    # Strip the unicode thin / non-breaking spaces the model uses as thousands
    # separators (e.g. "46\u202f668.0"), same normalisation as Task 2.
    normalised = llm_answer.replace("\u202f", "").replace("\u00a0", "")
    answer_nums = {float(n.replace(",", "")) for n in _PROSE_NUM.findall(normalised)}
    data_nums   = {float(n) for n in _CSV_NUM.findall(data_context)}
    allowed     = data_nums | _ALLOWED_EXTRA
    unverified  = sorted(answer_nums - allowed)
    if unverified:
        print(f"[number_check]  Unverified numbers: {unverified}")
    return len(unverified) == 0
