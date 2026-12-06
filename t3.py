"""
Task 3 - Crime levels from LLMs, checked against the real data (New York)

What it does:
  Asks two LLMs (Groq gpt-oss-120b and Gemini Flash) to rate every NYPD precinct from 1 to 5
  and estimate its reported complaints per month - once WITHOUT our data and once WITH it.
  Their answers are checked in code and compared with the real averages from Task 1 using
  Spearman rank correlation, top-5 overlap and median % error.

Inputs : neighbourhood_month.parquet (Task 1), GROQ_API_KEY and GEMINI_API_KEY in .env
Outputs: t3_llm_answers.json  (raw + parsed answer of each of the 4 runs)
         t3_comparison.csv    (one row per precinct: real average + each run's rating/estimate)
         t3_metrics.txt       (the measurements for each run)
Run    : python t3.py
"""
import os, json, time, hashlib    # os: env vars/folders, json: read/write JSON, time: pauses, hashlib: cache file names
import pandas as pd               # tables
import requests                   # HTTP calls to Groq
from dotenv import load_dotenv    # loads API keys from the .env file

load_dotenv()                     # put the keys from .env into environment variables (os.environ)

# ---------------- Settings ----------------
T1_FILE = "neighbourhood_month.parquet"      # written by Task 1 (main.py)
GROQ_MODEL = "openai/gpt-oss-120b"           # main LLM named in the brief
# Second model (Gemini Flash): tried in this order; later ones are fallbacks if one is busy or unavailable
GEMINI_MODELS = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash"]
gemini_used = None                           # remembers which Gemini model actually answered (for the report)
CACHE_DIR = "cache"                          # folder where every LLM answer is saved


# ---------------- Step 1: the real numbers from Task 1 ----------------

df = pd.read_parquet(T1_FILE)                # one row per precinct, year, month

# New York's areas are police precincts stored as numbers (e.g. 75).
# The LLM gets readable labels instead, e.g. "Precinct 75".
def label(n):
    try:
        return f"Precinct {int(float(n))}"   # 75 or "75.0" -> "Precinct 75"
    except (ValueError, TypeError):
        return str(n)                        # not a number: keep the name as it is

df["area"] = df["precinct"].apply(label)

# Real figure for each precinct: total reported incidents over 2022-2024 divided by 36 months
real = (df.groupby("area")["total_incidents"].sum() / 36).round(1)
real.name = "real_avg"
names = list(real.index)                     # the precinct labels we send to the LLMs


# ---------------- Step 2: calling the LLMs (with a disk cache) ----------------

os.makedirs(CACHE_DIR, exist_ok=True)        # create cache/ if it doesn't exist

def cached(name, system, user, fetch):
    """Return a saved answer for this exact request if there is one; otherwise call the API.

    name   = "groq" or "gemini"
    fetch  = a function that actually calls the API and returns the answer text
    The file name is a hash (fingerprint) of the request, so the same request always maps to the
    same file and re-running the script does not call the API again (the brief requires caching).
    """
    key = hashlib.md5((name + system + user).encode()).hexdigest()
    path = f"{CACHE_DIR}/t3_{name}_{key}.json"
    if os.path.exists(path):
        saved = json.load(open(path))["text"]
        if saved and saved.strip():          # reuse only answers that are not empty
            return saved
    text = fetch()                           # no usable saved answer: call the API
    if not text or not text.strip():         # don't save an empty answer (it would be reused forever)
        return text or ""
    # Save the answer with the time it was received (the brief asks for a timestamp)
    json.dump({"text": text, "received": time.strftime("%Y-%m-%d %H:%M:%S")}, open(path, "w"))
    time.sleep(1)                            # wait at least 1 second between calls (brief)
    return text

def call_groq(system, user):
    """Send one system + user message to Groq's gpt-oss-120b and return the reply text."""
    def fetch():
        r = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"},   # key from .env
            json={"model": GROQ_MODEL,
                  "temperature": 0,                   # same question -> same answer every time
                  "reasoning_effort": "low",          # gpt-oss "thinks" before answering; keep that short
                  "max_completion_tokens": 16000,     # leave room for the full JSON answer
                  "messages": [{"role": "system", "content": system},   # the rules
                               {"role": "user", "content": user}]},     # the question
            timeout=180)                              # give up after 3 minutes
        r.raise_for_status()                          # stop with an error if the request failed
        choice = r.json()["choices"][0]
        if choice.get("finish_reason") == "length":   # the answer hit the token limit
            print("  warning: Groq answer was cut off (ran out of tokens)")
        return choice["message"].get("content") or ""   # the reply text ("" if there is none)
    return cached("groq", system, user, fetch)

def call_gemini(system, user):
    """Send the same messages to Gemini Flash, with retries and fallback models."""
    from google import genai                     # Google's SDK (imported here so Groq-only runs don't need it)
    from google.genai import types
    def fetch():
        global gemini_used
        client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        last_error = None
        for model in GEMINI_MODELS:               # try the newest Flash first, then the fallbacks
            for wait in (0, 15, 45):              # "503 high demand" errors: wait and try again
                time.sleep(wait)
                try:
                    resp = client.models.generate_content(
                        model=model,
                        contents=user,
                        config=types.GenerateContentConfig(system_instruction=system, temperature=0))
                    gemini_used = model           # remember which model answered
                    return resp.text
                except Exception as e:
                    last_error = e
                    print(f"  {model} failed ({str(e)[:60]}...)")
                    if "404" in str(e):           # model doesn't exist for this key: skip to the next one
                        break
        raise last_error                          # every model failed: report the last error
    return cached("gemini", system, user, fetch)


# ---------------- Step 3: the prompt ----------------
# The same rules and question go to both models. The wording is neutral ("reported complaints")
# because gpt-oss-120b refused an earlier prompt that asked it to rate areas by crime.
# (Do not change this text: the cache file names depend on it.)

SYSTEM = (
    "You are helping with a university data-analysis assignment that measures how accurately "
    "language models recall public statistics. The NYPD publishes counts of reported complaints "
    "by precinct on NYC Open Data. Your estimates will only be compared with those published counts; "
    "they will not be used to judge or label any area or the people who live there. "
    "Give your best estimate for every precinct, even if you are unsure. "
    "Reply with JSON only, no other text, in this format: "
    '{"neighbourhoods": [{"name": "...", "rating": 1, "est_per_month": 0}]}. '
    "Include every precinct you are given, spelled exactly as given."
)

def make_prompt(with_data):
    """Build the user message. with_data=True adds our real averages as CSV text."""
    user = ("NYPD precincts: " + json.dumps(names) + "\n"
            "For each precinct give: rating = 1 (fewest reported complaints) to 5 (most reported complaints), "
            "and est_per_month = your estimate of the average number of complaints reported per month in 2022-2024.")
    if with_data:
        user += "\nReal monthly averages 2022-2024 (CSV):\n" + real.to_csv()
    return user


# ---------------- Step 4: validate the LLM's JSON in code ----------------

def norm(s):
    """Lower-case and trim a name so "Precinct 75 " and "precinct 75" count as the same."""
    return str(s).strip().lower()

real_by_norm = {norm(n): n for n in names}       # "precinct 75" -> "Precinct 75"

def extract_json(raw):
    """LLMs sometimes add text or ```json fences around the JSON.
    Keep only the part from the first '{' to the last '}'."""
    raw = raw or ""
    start, end = raw.find("{"), raw.rfind("}")
    return raw[start:end + 1] if start != -1 and end > start else raw

def validate(raw):
    """Check one answer. Returns (good, skipped, invented):
       good     = {precinct: {"rating": 1-5, "est": number}} for every valid entry
       skipped  = real precincts the LLM left out (or gave invalid values for)
       invented = names the LLM returned that are not real precincts
    """
    try:
        items = json.loads(extract_json(raw))["neighbourhoods"]   # parse the JSON
    except (json.JSONDecodeError, KeyError, TypeError):
        return None, names, []                   # not readable JSON: every precinct counts as skipped

    good, invented = {}, []
    for it in items:
        n = norm(it.get("name"))
        if n not in real_by_norm:                # a name that isn't one of our precincts
            invented.append(it.get("name"))
            continue
        try:
            rating, est = int(it["rating"]), float(it["est_per_month"])
        except (KeyError, ValueError, TypeError):
            continue                             # missing or non-numeric values: treat as skipped
        if 1 <= rating <= 5 and est >= 0:        # rating must be 1-5, estimate can't be negative
            good[real_by_norm[n]] = {"rating": rating, "est": est}

    skipped = [n for n in names if n not in good]
    return good, skipped, invented


# ---------------- Step 5: the measurements ----------------

def metrics(good):
    """Compare one run's valid answers with the real averages."""
    t = pd.DataFrame(good).T.join(real)          # one row per precinct: rating, est, real_avg

    # Spearman rank correlation: does the LLM put the precincts in the right ORDER?
    # = Pearson correlation of the ranks. +1 same order, 0 no relationship, -1 reversed.
    # If every rating is the same there is no order to compare, so it is undefined.
    if t["rating"].nunique() == 1:
        spearman = f"undefined (every rating = {int(t['rating'].iloc[0])})"
    else:
        spearman = round(t["rating"].rank().corr(t["real_avg"].rank()), 3)
    # Extra: the same measure using the estimated counts instead of the 1-5 ratings
    spearman_est = round(t["est"].rank().corr(t["real_avg"].rank()), 3)

    # Top-5 overlap: how many of the real 5 busiest precincts are also in the LLM's top 5
    # (sorted by rating, with the estimate breaking ties)
    llm_top5 = set(t.sort_values(["rating", "est"], ascending=False).index[:5])
    overlap = len(llm_top5 & set(real.nlargest(5).index))

    # Median % error of the estimates: |estimate - real| / real x 100, middle value.
    # The median is used because a few huge misses would distort an average.
    t = t[t["real_avg"] > 0]                     # can't divide by zero
    pct_err = (100 * (t["est"] - t["real_avg"]).abs() / t["real_avg"]).median()
    return spearman, spearman_est, overlap, round(pct_err, 1)


# ---------------- Step 6: run all four and save ----------------

if __name__ == "__main__":
    # The 4 runs: 2 models x (without data, with data)
    runs = {
        "groq_no_data":     (call_groq,   False),
        "groq_with_data":   (call_groq,   True),
        "gemini_no_data":   (call_gemini, False),
        "gemini_with_data": (call_gemini, True),
    }
    answers = {}                                 # everything returned, for t3_llm_answers.json
    comparison = pd.DataFrame(real)              # starts with real_avg; each run adds 2 columns
    lines = []                                   # one summary line per run, for t3_metrics.txt

    for run, (call, with_data) in runs.items():
        print("Running", run, "...")
        try:
            raw = call(SYSTEM, make_prompt(with_data))
        except Exception as e:                   # one failed API call shouldn't stop the other runs
            raw = ""
            print("  call failed:", e)
        good, skipped, invented = validate(raw)
        answers[run] = {"raw": raw, "parsed": good, "skipped": skipped, "invented": invented}

        if good:                                 # at least one valid precinct: measure it
            rho, rho_est, overlap, err = metrics(good)
            comparison[f"{run}_rating"] = pd.Series({k: v["rating"] for k, v in good.items()})
            comparison[f"{run}_est"] = pd.Series({k: v["est"] for k, v in good.items()})
        else:
            rho = rho_est = overlap = err = "invalid JSON"

        lines.append(f"{run}: spearman_rating={rho}, spearman_estimate={rho_est}, top5_overlap={overlap}/5, "
                     f"median_pct_error={err}%, skipped={len(skipped)} {skipped}, invented={invented}")

    # Write the three output files
    json.dump(answers, open("t3_llm_answers.json", "w"), indent=2)
    comparison.to_csv("t3_comparison.csv")
    open("t3_metrics.txt", "w").write(
        f"Models: {GROQ_MODEL} (Groq), {gemini_used or GEMINI_MODELS[0]} (Gemini)\n" + "\n".join(lines))
    print("\n".join(lines))
