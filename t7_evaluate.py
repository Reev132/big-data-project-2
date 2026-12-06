"""
Task 7 - Evaluating the System

What it does:
  Sends every hand-labelled test request in t7_tests.json to the SafeStay assistant (Task 5),
  one at a time in a fresh conversation, and checks what came back against the correct
  answers written in advance:
    - were the fields (city, dates, nights, guests, budget, month, preferences) extracted correctly?
    - did the assistant answer, ask a follow-up, or decline as it should?
    - did its answer pass the number check?
    - how long did it take and how many API calls did it make?

Inputs : t7_tests.json      (25 requests: 10 from Appendix B + 15 of our own, with correct answers)
         Task 5 code        (t5_llm_utils.py, t5_data_utils.py - the assistant's steps)
Outputs: t7_evaluation.csv  (one row per test - the required output)
         t7_results.md      (results table + list of failed tests, for the report)

Run:                                 python t7_evaluate.py
Test this script without Task 5:     python t7_evaluate.py --dummy
"""
import json, sys, time, datetime   # json: read tests, sys: command-line options, time: stopwatch/pauses
import pandas as pd                # results table

# The single-value fields we score (preferences are scored separately, by keyword)
FIELDS = ["city", "check_in", "nights", "guests", "max_price_per_night", "month"]
# Different ways of writing New York that should all count as correct
CITY_ALIASES = {"nyc": "new york", "new york city": "new york", "ny": "new york"}

# Groq's free tier limits how many calls can be made per minute. Running 25 tests back to back
# hit "429 Too Many Requests", so every LLM call waits PAUSE_SECONDS first, and a 429 is retried
# after each wait in RETRY_WAITS. This only slows the test down; it doesn't change the assistant.
PAUSE_SECONDS = 2
RETRY_WAITS = (15, 30, 60)


# =====================================================================================
# Part 1 - Running C's Task 5 assistant on one request
# =====================================================================================
# The web app (t5_app.py) handles a message in these steps, all from C's files:
#   1. parse_user_request(text, history) -> the 7 fields   (t5_llm_utils.py)
#   2. validate_parsed(fields)           -> "ok" / "wrong_city" / "missing" / "invalid"
#   3. if "ok": fetch_all_data(...) + build_data_context(...)   (t5_data_utils.py: Tasks 2, 4, 6, 8)
#               generate_answer(...)     -> the LLM's answer
#               number_check(...)        -> True if every number in the answer is in the data
# We run the same steps here, without the Streamlit page, so they can be tested automatically.
# How step 2 becomes the action we score:
#   wrong_city -> "decline",  missing / invalid -> "ask" (a follow-up question),  ok -> "answer"

_api_calls = 0        # LLM calls made for the current request


def _setup_task5():
    """Import C's Task 5 modules and wrap their Groq call so every call is counted and paced.

    Imported here (not at the top of the file) so that --dummy mode works without Task 5.
    Returns the two modules: L = t5_llm_utils (LLM steps), D = t5_data_utils (data steps).
    """
    import requests
    import t5_llm_utils as L
    import t5_data_utils as D

    original_groq_call = L._groq_call            # C's function that sends one request to Groq

    def counted_groq_call(messages, max_tokens=1000):
        """Same as C's _groq_call, but counts the call, pauses first, and retries on 429."""
        global _api_calls
        waits = (PAUSE_SECONDS,) + RETRY_WAITS     # first try after a short pause, then the retries
        for attempt, wait in enumerate(waits):
            time.sleep(wait)
            _api_calls += 1                        # one more API call
            try:
                return original_groq_call(messages, max_tokens)
            except requests.HTTPError as e:
                too_many = e.response is not None and e.response.status_code == 429
                if too_many and attempt < len(waits) - 1:
                    print("    Groq rate limit (429), waiting before retry...")
                    continue                       # wait longer and try again
                raise                              # another error, or out of retries

    # C's functions look up _groq_call in their module each time they run,
    # so replacing it here makes all of them use the counted version
    L._groq_call = counted_groq_call
    return L, D


def make_task5_assistant():
    """Return a function that runs C's assistant on one request and reports the result."""
    L, D = _setup_task5()

    def run_request(text):
        global _api_calls
        _api_calls = 0                             # count from zero for this request

        # Step 1: the LLM extracts the fields. Empty history = a fresh conversation.
        try:
            fields = L.parse_user_request(text, [])
        except Exception as e:                     # e.g. the LLM returned broken JSON
            return {"fields": {}, "action": f"error: {str(e)[:80]}",
                    "number_check_passed": None, "api_calls": _api_calls}

        # The system treats "no city given" as New York (validate_parsed accepts an empty city),
        # so that is the city it actually works with
        effective = dict(fields)
        if not effective.get("city"):
            effective["city"] = "New York"

        # Step 2: C's checks decide what the assistant does
        status, info = L.validate_parsed(fields)
        if status == "wrong_city":                 # another city -> polite decline
            return {"fields": effective, "action": "decline",
                    "number_check_passed": None, "api_calls": _api_calls}
        if status in ("missing", "invalid"):       # something needed is missing -> follow-up question
            return {"fields": effective, "action": "ask",
                    "number_check_passed": None, "api_calls": _api_calls}

        # Step 3: fetch Tasks 2, 4, 6 and 8, write the answer, then run the number check
        results = D.fetch_all_data(
            int(fields["month"]),
            fields["check_in"],
            int(fields["nights"]),
            int(fields.get("guests") or 1),        # the hotel search needs a number; 1 if not given
            float(fields["max_price_per_night"]),
        )
        context = D.build_data_context(results, fields)   # the real data as CSV text
        answer = L.generate_answer(text, context)
        passed = L.number_check(answer, context)

        return {"fields": effective, "action": "answer",
                "number_check_passed": passed, "api_calls": _api_calls}

    return run_request


def make_fake_assistant():
    """A fake assistant for --dummy mode, to check this script itself works.

    It copies the correct answers but makes deliberate mistakes, so the results
    should show those mistakes as failures.
    """
    tests = {t["request"]: t for t in json.load(open("t7_tests.json"))["tests"]}

    def fake(request):
        t = tests[request]
        fields = resolve(t["expected_fields"])
        action = t["expected_action"]
        if t["id"] % 7 == 0:
            fields["nights"] = None                # pretend it missed a field
        if t["id"] == 10:
            action = "answer"                      # pretend it guessed instead of asking
        time.sleep(0.01)
        return {"fields": fields, "action": action,
                "number_check_passed": (t["id"] % 5 != 0) if action == "answer" else None,
                "api_calls": 1 if action != "answer" else 3}
    return fake


# =====================================================================================
# Part 2 - Checking the results
# =====================================================================================

def resolve(expected, today=None):
    """Turn placeholder labels into real values for the day the tests run.

    NEXT_WEEKEND      -> the Friday of next week (test #3, "next weekend")
    NEXT_MONTH        -> the month after today (test #7, "next month")
    MONTH_OF_CHECK_IN -> the month of the check-in date
    """
    today = today or datetime.date.today()
    e = dict(expected)                                    # copy, so the original labels stay unchanged
    if e.get("check_in") == "NEXT_WEEKEND":
        # weekday(): Monday = 0. This week's Monday + 7 days (next Monday) + 4 days = next Friday
        monday = today - datetime.timedelta(days=today.weekday())
        e["check_in"] = (monday + datetime.timedelta(days=11)).isoformat()
    if e.get("month") == "NEXT_MONTH":
        e["month"] = today.month % 12 + 1                 # December (12) -> January (1)
    if e.get("month") == "MONTH_OF_CHECK_IN":
        e["month"] = int(e["check_in"][5:7])              # "2026-12-11" -> 12
    return e


def norm(v):
    """Put a value in one standard form so equal things compare equal:
    '150', '$150', 150 and 150.0 all become 150.0; 'NYC' becomes 'new york'; blanks become None."""
    if v is None or v == "":
        return None
    if isinstance(v, str):
        s = v.strip().lower()
        s = CITY_ALIASES.get(s, s)              # NYC -> new york
        try:
            return float(s.replace("$", ""))    # a number written as text
        except ValueError:
            return s                            # ordinary text, e.g. a date or a city
    if isinstance(v, (int, float)):
        return float(v)
    return v


def field_ok(expected, got):
    """True if the assistant's value matches the correct value (after norm)."""
    return norm(expected) == norm(got)


def preferences_ok(expected_keywords, got):
    """Preferences are free text, so: correct if every expected keyword appears in what was extracted."""
    text = " ".join(got) if isinstance(got, list) else str(got or "")
    return all(k.lower() in text.lower() for k in expected_keywords)


# =====================================================================================
# Part 3 - Running every test
# =====================================================================================

def evaluate(dummy=False):
    """Run all tests and return one row of results per test as a table."""
    tests = json.load(open("t7_tests.json"))["tests"]
    assistant = make_fake_assistant() if dummy else make_task5_assistant()
    rows = []

    for t in tests:
        start = time.time()                     # start the stopwatch
        try:
            out = assistant(t["request"])       # ask the assistant
            error = ""
        except Exception as e:                  # one failing test shouldn't stop the rest
            out, error = {"fields": {}, "action": f"error: {str(e)[:80]}"}, str(e)
        seconds = round(time.time() - start, 2) # time taken for this request (includes the pauses)

        got = out.get("fields") or {}           # what the assistant extracted
        exp = resolve(t["expected_fields"])     # the correct answer

        row = {"id": t["id"], "source": t["source"], "request": t["request"],
               "expected_action": t["expected_action"], "got_action": out.get("action")}
        row["action_ok"] = row["expected_action"] == row["got_action"]   # answered/asked/declined correctly?

        # One True/False column per field, e.g. nights_ok, plus what was expected and what came back
        for f in FIELDS:
            row[f"{f}_ok"] = field_ok(exp.get(f), got.get(f))
            row[f"{f}_expected"] = exp.get(f)
            row[f"{f}_got"] = got.get(f)
        row["preferences_expected"] = ", ".join(exp.get("preferences", []))
        row["preferences_got"] = got.get("preferences")
        row["preferences_ok"] = preferences_ok(exp.get("preferences", []), got.get("preferences"))

        ok_cols = [f"{f}_ok" for f in FIELDS] + ["preferences_ok"]
        row["fields_correct"] = sum(row[c] for c in ok_cols)              # out of 7
        row["all_fields_ok"] = row["fields_correct"] == len(ok_cols)

        row["number_check_passed"] = out.get("number_check_passed")
        row["api_calls"] = out.get("api_calls")
        row["seconds"] = seconds
        row["error"] = error
        rows.append(row)
        print(f"#{t['id']:>2} action {'OK ' if row['action_ok'] else 'BAD'} "
              f"fields {row['fields_correct']}/{len(ok_cols)}  {seconds}s")

    return pd.DataFrame(rows)


# =====================================================================================
# Part 4 - Summary numbers for the report
# =====================================================================================

def summarise(df):
    """Turn the per-test table into a Markdown results table plus a list of failed tests."""
    ok_cols = [f"{f}_ok" for f in FIELDS] + ["preferences_ok"]
    answered = df[df.got_action == "answer"]             # tests where the assistant wrote an answer
    asks = df[df.expected_action == "ask"]               # tests that should get a follow-up question
    declines = df[df.expected_action == "decline"]       # tests that should be declined

    def pct(x):
        return f"{100 * x:.0f}%"

    lines = ["| Measure | Result |", "|---|---|",
             f"| Tests run | {len(df)} |",
             f"| All fields correct | {df.all_fields_ok.sum()}/{len(df)} ({pct(df.all_fields_ok.mean())}) |",
             f"| Individual fields correct | {pct(df[ok_cols].values.mean())} |"]
    for c in ok_cols:                                    # accuracy of each field separately
        lines.append(f"| &nbsp;&nbsp;{c.replace('_ok', '')} | {pct(df[c].mean())} |")
    lines += [
        f"| Correct action (answer/ask/decline) | {df.action_ok.sum()}/{len(df)} ({pct(df.action_ok.mean())}) |",
        f"| Correctly asked a follow-up | {asks.action_ok.sum()}/{len(asks)} |",
        f"| Correctly declined | {declines.action_ok.sum()}/{len(declines)} |",
        f"| Answers passing the number check | {int(answered.number_check_passed.fillna(False).sum())}/{len(answered)} |",
        f"| Mean time per request | {df.seconds.mean():.2f} s |",
        f"| Mean API calls per request | {pd.to_numeric(df.api_calls).mean():.1f} |",
    ]

    def show(v):
        """Readable value for the failure list: blanks as 'none', 3.0 as 3."""
        if v is None or (isinstance(v, float) and pd.isna(v)) or v == "":
            return "none"
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return str(v)

    # List every test with a wrong action or a wrong field, and say what went wrong
    fails = df[~df.action_ok | ~df.all_fields_ok]
    lines += ["", "**Failed tests** (use these for the failure analysis):", ""]
    for _, r in fails.iterrows():
        wrong = [c.replace("_ok", "") for c in ok_cols if not r[c]]
        why = []
        if not r.action_ok:
            why.append(f"expected {r.expected_action}, got {r.got_action}")
        if wrong:
            # expected -> got for each wrong field, e.g. check_in (2027-03-12 -> none)
            why.append("wrong fields: " + ", ".join(
                f"{w} ({show(r[w + '_expected'])} -> {show(r[w + '_got'])})" for w in wrong))
        lines.append(f"- #{r.id}: {r.request} ({'; '.join(why)})")
    return "\n".join(lines)


# Runs only when the file is started directly (python t7_evaluate.py)
if __name__ == "__main__":
    df = evaluate(dummy="--dummy" in sys.argv)
    df.to_csv("t7_evaluation.csv", index=False)          # the required output
    summary = summarise(df)
    open("t7_results.md", "w").write(summary)            # results table for the report
    print("\n" + summary)
