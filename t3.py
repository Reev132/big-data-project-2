"""
Task 3 - Crime levels from LLMs, checked against the real data (New York)
Inputs : neighbourhood_month.parquet (Task 1), GROQ_API_KEY and GEMINI_API_KEY in .env
Outputs: t3_llm_answers.json, t3_comparison.csv, t3_metrics.txt
Run    : python t3.py
"""
import os, json, time, hashlib
import pandas as pd
import requests
from dotenv import load_dotenv

load_dotenv()                                   # reads the keys from .env into environment variables

T1_FILE = "neighbourhood_month.parquet"      # written by Task 1 (main.py)
GROQ_MODEL = "openai/gpt-oss-120b"              # main LLM (brief)
GEMINI_MODELS = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash"]   # second model for Task 3: tried in this order
gemini_used = None                              # which Gemini model actually answered (for the report)
CACHE_DIR = "cache"


# ---------- Step 1: real numbers from Task 1 ----------

df = pd.read_parquet(T1_FILE)

# New York's areas are police precincts (addr_pct_cd), stored as numbers.
# Give the LLM readable labels like "Precinct 75".
def label(n):
    try:
        return f"Precinct {int(float(n))}"
    except (ValueError, TypeError):
        return str(n)                          # already a name

df["area"] = df["precinct"].apply(label)

# Average reported incidents per month over the 36 months of 2022-2024
real = (df.groupby("area")["total_incidents"].sum() / 36).round(1)
real.name = "real_avg"
names = list(real.index)


# ---------- Step 2: calling the LLMs (with a disk cache) ----------

os.makedirs(CACHE_DIR, exist_ok=True)

def cached(name, system, user, fetch):
    """Reuse a saved answer for the same request; otherwise call the API and save it with a timestamp."""
    key = hashlib.md5((name + system + user).encode()).hexdigest()
    path = f"{CACHE_DIR}/t3_{name}_{key}.json"
    if os.path.exists(path):
        saved = json.load(open(path))["text"]
        if saved and saved.strip():              # reuse only non-empty answers
            return saved
    text = fetch()
    if not text or not text.strip():           # don't cache an empty answer; it would be reused forever
        return text or ""
    json.dump({"text": text, "received": time.strftime("%Y-%m-%d %H:%M:%S")}, open(path, "w"))
    time.sleep(1)                              # at least 1 second between calls (brief)
    return text

def call_groq(system, user):
    def fetch():
        r = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"},
            json={"model": GROQ_MODEL, "temperature": 0,
                  "reasoning_effort": "low",          # gpt-oss "thinks" first; keep that short
                  "max_completion_tokens": 16000,     # leave room for the full JSON answer
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": user}]},
            timeout=180)
        r.raise_for_status()
        choice = r.json()["choices"][0]
        if choice.get("finish_reason") == "length":
            print("  warning: Groq answer was cut off (ran out of tokens)")
        return choice["message"].get("content") or ""
    return cached("groq", system, user, fetch)

def call_gemini(system, user):
    from google import genai
    from google.genai import types
    def fetch():
        global gemini_used
        client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        last_error = None
        for model in GEMINI_MODELS:                 # try the newest Flash first, then the fallback
            for wait in (0, 15, 45):                # retry "503 high demand" errors after a pause
                time.sleep(wait)
                try:
                    resp = client.models.generate_content(
                        model=model,
                        contents=user,
                        config=types.GenerateContentConfig(system_instruction=system, temperature=0))
                    gemini_used = model
                    return resp.text
                except Exception as e:
                    last_error = e
                    print(f"  {model} failed ({str(e)[:60]}...)")
                    if "404" in str(e):               # model not available: skip to the next one
                        break
        raise last_error
    return cached("gemini", system, user, fetch)


# ---------- Step 3: the prompt ----------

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
    user = ("NYPD precincts: " + json.dumps(names) + "\n"
            "For each precinct give: rating = 1 (fewest reported complaints) to 5 (most reported complaints), "
            "and est_per_month = your estimate of the average number of complaints reported per month in 2022-2024.")
    if with_data:
        user += "\nReal monthly averages 2022-2024 (CSV):\n" + real.to_csv()
    return user


# ---------- Step 4: validate the JSON ----------

def norm(s):
    return str(s).strip().lower()

real_by_norm = {norm(n): n for n in names}

def extract_json(raw):
    """LLMs sometimes add text or ```json fences around the JSON.
    Keep only the part from the first '{' to the last '}'."""
    raw = raw or ""
    start, end = raw.find("{"), raw.rfind("}")
    return raw[start:end + 1] if start != -1 and end > start else raw

def validate(raw):
    try:
        items = json.loads(extract_json(raw))["neighbourhoods"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return None, names, []                 # unreadable: everything counts as skipped

    good, invented = {}, []
    for it in items:
        n = norm(it.get("name"))
        if n not in real_by_norm:
            invented.append(it.get("name"))
            continue
        try:
            rating, est = int(it["rating"]), float(it["est_per_month"])
        except (KeyError, ValueError, TypeError):
            continue
        if 1 <= rating <= 5 and est >= 0:
            good[real_by_norm[n]] = {"rating": rating, "est": est}

    skipped = [n for n in names if n not in good]
    return good, skipped, invented


# ---------- Step 5: the three measurements ----------

def metrics(good):
    t = pd.DataFrame(good).T.join(real)        # columns: rating, est, real_avg

    # Spearman of the 1-5 ratings vs the real averages (Pearson correlation of the ranks).
    # If the model gave every precinct the same rating there is no order to compare: undefined.
    if t["rating"].nunique() == 1:
        spearman = f"undefined (every rating = {int(t['rating'].iloc[0])})"
    else:
        spearman = round(t["rating"].rank().corr(t["real_avg"].rank()), 3)
    # Extra: Spearman of the estimated counts vs the real averages
    spearman_est = round(t["est"].rank().corr(t["real_avg"].rank()), 3)

    llm_top5 = set(t.sort_values(["rating", "est"], ascending=False).index[:5])
    overlap = len(llm_top5 & set(real.nlargest(5).index))

    t = t[t["real_avg"] > 0]                   # avoid dividing by zero
    pct_err = (100 * (t["est"] - t["real_avg"]).abs() / t["real_avg"]).median()
    return spearman, spearman_est, overlap, round(pct_err, 1)


# ---------- Step 6: run all four and save ----------

if __name__ == "__main__":
    runs = {
        "groq_no_data":     (call_groq,   False),
        "groq_with_data":   (call_groq,   True),
        "gemini_no_data":   (call_gemini, False),
        "gemini_with_data": (call_gemini, True),
    }
    answers, comparison, lines = {}, pd.DataFrame(real), []

    for run, (call, with_data) in runs.items():
        print("Running", run, "...")
        try:
            raw = call(SYSTEM, make_prompt(with_data))
        except Exception as e:                 # one failed API call shouldn't stop the rest
            raw = ""
            print("  call failed:", e)
        good, skipped, invented = validate(raw)
        answers[run] = {"raw": raw, "parsed": good, "skipped": skipped, "invented": invented}

        if good:
            rho, rho_est, overlap, err = metrics(good)
            comparison[f"{run}_rating"] = pd.Series({k: v["rating"] for k, v in good.items()})
            comparison[f"{run}_est"] = pd.Series({k: v["est"] for k, v in good.items()})
        else:
            rho = rho_est = overlap = err = "invalid JSON"

        lines.append(f"{run}: spearman_rating={rho}, spearman_estimate={rho_est}, top5_overlap={overlap}/5, "
                     f"median_pct_error={err}%, skipped={len(skipped)} {skipped}, invented={invented}")

    json.dump(answers, open("t3_llm_answers.json", "w"), indent=2)
    comparison.to_csv("t3_comparison.csv")
    open("t3_metrics.txt", "w").write(
        f"Models: {GROQ_MODEL} (Groq), {gemini_used or GEMINI_MODELS[0]} (Gemini)\n" + "\n".join(lines))
    print("\n".join(lines))
