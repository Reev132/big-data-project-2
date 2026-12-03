import os
import re
from groq import Groq 
from textwrap import dedent

MODEL = os.getenv("GROQ_MODEL")

if not MODEL: 
    raise ValueError("GROQ_MODEL is not set")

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
        - Give each precinct's trend, but group precincts that share a trend into one
        clause (for example, "Precincts 14, 40 and 43 are roughly flat"). Never repeat
        the trend phrase for each precinct separately.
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

def generateSummary(rows, monthName, retries=3):
    csvText = rows.to_csv(index=False)
    groqClient = Groq()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": buildUserPrompt(csvText, monthName)},
    ]

    for attempt in range(retries):
        resp = groqClient.chat.completions.create(
            model=MODEL,
            max_completion_tokens=1500,
            temperature=0,
            reasoning_effort="low",
            messages=messages,
        )
        choice = resp.choices[0]
        text = (choice.message.content or "").strip()

        if text:
            issues = findProblems(text, rows, csvText)
        else:
            issues = [f"empty response (finish_reason={choice.finish_reason})"]

        if not issues:
            return text

        print(f"Attempt {attempt + 1} rejected: {issues}")
        print(text)

        if text:
            messages = messages + [
                {"role": "assistant", "content": text},
                {"role": "user", "content": f"Rejected: {'; '.join(issues)}. Rewrite it fixing these and following all the rules."},
            ]

    return None