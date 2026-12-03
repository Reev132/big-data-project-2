import os
import re

from dotenv import load_dotenv
from groq import Groq 
from openai import OpenAI
from textwrap import dedent


load_dotenv() 

MODEL = os.getenv("GROQ_MAIN_MODEL")

if not MODEL: 
    raise ValueError("GROQ_MAIN_MODEL is not set")

BACKUP_MODEL = os.getenv("OPENROUTER_MAIN_MODEL")
if not BACKUP_MODEL: 
    raise ValueError("OPENROUTER_MAIN_MODEL is not set")

ALLOWED_EXTRA = {2022.0, 2023.0, 2024.0} # from upstream data
MAX_WORDS = 200
NUM_PATTERN = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?") # includes commas as well (from testing)
BLOCKED_WORDS = ("safe", "danger", "risk", "slight", "sharp", "steady", "modest", "typically", "usually", "generally", "tend to")

SYSTEM_PROMPT = dedent("""\
    You write brief, tourist-friendly summaries of NYC police precinct data

    Rules:
        - Use ONLY values that appear verbatim in the data. Copy them exactly. Do not round, compute, 
        or add figures of your own.
        - Cover three groups, in this order, calling them "the busiest precincts", "the largest seasonal increase"
        and "the fewest reported incidents". Never use the raw list names from the data.
        - Say "more reported incidents" only for the busiest precincts and "fewer reported incidents" 
        only for the fewest. Never use them for seasonal direction.
        - Describe seasonal direction only with the trend column's exact wording ("rising", "falling", 
        "roughly flat"), never with intensity words. Do not explain seasonal ratio or mention 1 as a 
        threshold.
        - Begin each paragraph by naming its group in plain words: "The busiest
        precincts", "The largest seasonal increase", or "The fewest reported incidents".
        - In the sentence about a group's first precinct, state that precinct's own trend
        as well. Group only the other precincts that share a trend.
        - Say "more reported incidents" only about precincts in the busiest group. Say
        "fewer reported incidents" only about precincts in the fewest group. Never use
        either phrase for the largest seasonal increase group.
        - Work a precinct's note into the sentence, for example "an area covering
        Central Park, which has few residents". Do not write it as a fragment.
        - Say a group shows little seasonal change only if every row in it is "roughly flat".
        - For the first precinct in each group, write "Precinct <number> (<borough>)" and
        give its avg_incidents and its city_share_pct (as "X percent") in that same
        sentence. Mention every other precinct by number and trend only.
        - Always include a precinct's note when you mention that precinct.
        - Do not rank, compare, or give ranges beyond what the rows show.
        - State figures as facts about this month. Never use "typically", "usually",
        "generally" or "tend to".
        - Never describe an area as safe, dangerous, or risky. Describe areas only in
        terms of reported incidents.
        - Start each group with a sentence that names a real precinct. Do not open with
        a sentence that only restates the group's name.
        - Plain prose, no lists, under 150 words.
""")

def pairErrors(text, rows):
    """
    Numbers that sit next to 'Precinct N' but belong to a different row.
    """
    ids = {float(p) for p in rows["precinct"]}
    cols = ["avg_incidents", "city_share_pct", "seasonal_ratio", "avg_persons", "avg_property"]
    errors = []
    for part in re.split(r"(?=Precinct \d+)", text, flags=re.I)[1:]:
        pid = int(re.match(r"Precinct (\d+)", part, re.I).group(1))
        match = rows[rows["precinct"] == pid]
        if match.empty:
            errors.append((pid, "not in data"))
            continue
        ok = ids | ALLOWED_EXTRA | {float(v) for v in match.iloc[0][cols]}
        errors += [(pid, n) for n in numbersIn(part) if n not in ok]
    return errors

def segmentErrors(text, rows):
    """Per-precinct checks: phrase-to-group match, and the lead precinct's trend."""
    most = set(rows.loc[rows["list"] == "most_incidents", "precinct"])
    fewest = set(rows.loc[rows["list"] == "fewest_incidents", "precinct"])
    errors = []
    for part in re.split(r"(?=Precinct \d+)", text)[1:]:
        pid = int(re.match(r"Precinct (\d+)", part).group(1))
        low = part.lower()
        row = rows[rows["precinct"] == pid].iloc[0]
        if "more reported incidents" in low and pid not in most:
            errors.append(f"precinct {pid}: 'more reported incidents' but not in the busiest group")
        if "fewer reported incidents" in low and pid not in fewest:
            errors.append(f"precinct {pid}: 'fewer reported incidents' but not in the fewest group")
        if row["avg_incidents"] in numbersIn(part) and row["trend"] not in low:
            errors.append(f"precinct {pid}: trend '{row['trend']}' not stated")
    return errors

def findProblems(text, rows, csvText):
    """ 
    Checks to see if the text from LLM has errors that are not suitable to be a 
    tourist summary
    """
    issues = []

    bad = validate(text, csvText)
    if bad:
        issues.append(f"numbers not in the data: {bad}")

    pairs = pairErrors(text, rows)
    if pairs:
        issues.append(f"numbers attached to the wrong precinct (precinct, number): {pairs}")

    words = [w for w in BLOCKED_WORDS if w in text.lower()]
    if words:
        issues.append(f"banned words: {words}")

    if "_" in text:
        issues.append("raw list or column names used (underscores)")

    if len(text.split()) > MAX_WORDS:
        issues.append(f"over {MAX_WORDS} words")

    issues += segmentErrors(text, rows)

    for _, r in rows[rows["note"] != ""].drop_duplicates("precinct").iterrows():
        key = r["note"].split(" (")[0]
        if re.search(rf"Precinct {r['precinct']}\b", text, re.I) and key.lower() not in text.lower():
            issues.append(f"mentions precinct {r['precinct']} without its note ({key})")

    return issues

def numbersIn(text):
    return {
        float(m.replace(",", "")) for m in NUM_PATTERN.findall(text)
    }

def validate(summary, csvTextContents):
    """
    Return numbers in the summary that don't appear in the rows sent.
    """
    allowed = numbersIn(csvTextContents) | ALLOWED_EXTRA
    return sorted(numbersIn(summary) - allowed)

def buildUserPrompt(csvTextContents, monthName):
    USER_PROMPT = dedent("""\
    Below are fifteen rows of NYC police precinct crime data for {month}, averaged 
    over 2022 to 2024. Summarize where reported incidents are higher and lower this 
    month.

    Columns available to you: 
    - list: which ranking the row came from (note that a precinct can appear in more than one)
    - precinct
    - avg_incidents
    - city_share_pct
    - seasonal_ratio: above 1 means incidents rise in this month
    - avg_persons, avg_property: average crimes against persons and against property. Other crime types make up the rest and are excluded from avg_incidents sum
    - trend: rising, falling, or roughly flat, based on seasonal_ratio
    - note: context about precinct, when there is any
    
    {csvContent}
    """)

    return USER_PROMPT.format(month=monthName, csvContent=csvTextContents)

def callModel(messages):
    """
    Prioritizes Groq first but if Groq has transient issues (like server outage, maintenance, etc)
    then we use OpenRouter as a backup in case with same model of course.
    """
    try:
        resp = Groq().chat.completions.create(
            model=MODEL, 
            max_completion_tokens=1500,
            temperature=0,
            reasoning_effort="low",
            messages=messages,
        )
        return resp.choices[0], "Groq"
    
    except Exception as e:
        print(f"Groq failed ({type(e).__name__}); falling back to OpenRouter")
        
        client = OpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=os.environ["OPENROUTER_API_KEY"]
        )

        resp = client.chat.completions.create(
            model=BACKUP_MODEL,
            max_tokens=1500,
            temperature=0,
            messages=messages,
        )

        return resp.choices[0], "OpenRouter"

def generateSummary(rows, monthName, retries=3):
    csvText = rows.to_csv(index=False)
    groqClient = Groq()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": buildUserPrompt(csvText, monthName)},
    ]

    for attempt in range(retries):
        choice, provider = callModel(messages)
        text = (choice.message.content or "").strip()

        if text:
            issues = findProblems(text, rows, csvText)
        else:
            issues = [f"empty response (finish_reason={choice.finish_reason})"]

        if not issues:
            return (text, provider)

        print(f"Attempt {attempt + 1} rejected: {issues}")
        print(text)

        if text:
            messages = messages + [
                {"role": "assistant", "content": text},
                {"role": "user", "content": f"Rejected: {'; '.join(issues)}. Rewrite it fixing these and following all the rules."},
            ]

    return (None, None)