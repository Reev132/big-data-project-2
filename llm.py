import os
import re

from dotenv import load_dotenv
from groq import Groq, APIConnectionError, APIStatusError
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
MAX_WORDS = 150
NUM_PATTERN = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?") # includes commas as well (from testing)
BLOCKED_WORDS = ("safe", "danger", "risk", "slight", "sharp", "steady", "modest", "typically", "usually", "generally", "tend to")

SYSTEM_PROMPT = dedent("""\
    Write up a brief, tourist-friendly summary of NYC police precinct data in plain, natural prose. The idea 
    to accomplish is to help visitors understand reported incidents across different neighborhoods without 
    drawing conclusions about any area.

    Be brief and organize your summary in three paragraphs with the first being the busiest precincts, second 
    being the largest seasonal increase, and third being fewest reported incidents. Also, do not use original 
    list names for the data. 

    Use what you are given for figures and values in data. Do not make attempts to calculate, round, or introduce
    additional statistics. Present all figures as facts about current month. 

    When describing trends, you use only exact terms from the provided trend column and those options are "rising", 
    "falling", "roughly flat". Don't describe seasonal trends using intensity or comparison speech. 

    Each paragraph should contain...
     - a real precinct to begin with
     - introduce that precinct in the format of Precinct [number] ([borough])
     - include avg_incidents and city_share_pct, with city_share_pct as a percentage
     - mention trend 
     - mention remaining precincts by number and then group when they share same trend 
     - try to blend precinct's descriptive note

    
    You may only use "more reported incident" when discussing busiest precincts and "fewer reported incidents"
    for discussing not so busy precincts. 

    Do not include terms or qualifies like "safe", "dangerous", "risky" and never use adverbs like "typically",
    "usually", "generally", or even "tend to"

    Make sure this summary is brief, concise, tourist-friendly, conversational, and under 150 words. Do not 
    use lists!
""")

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

def parseNumbers(text):
    return {float(n.replace(",", "")) for n in NUM_PATTERN.findall(text)}

def validateSummary(summary, csvText, data):
    errors = [] 
    precincts = data["precincts"]

    allowed = parseNumbers(csvText) | ALLOWED_EXTRA
    found = parseNumbers(summary)
    invalid = sorted(found - allowed)

    if invalid: 
        errors.append("Invalid numbers: " + ", ".join(map(str, invalid)))

    if len(summary.split()) > MAX_WORDS:
        errors.append(f"Over {MAX_WORDS} words")

    if re.search("|".join(BLOCKED_WORDS), summary, re.IGNORECASE):
        errors.append("Contains blocked words")
    
    if "_" in summary:
        errors.append("Contains raw column/list names")

    # can't have a precinct without its note!
    for p, info in precincts.items():
        note = info.get("note", "")
        if not note:
            continue
        key = note.split(" (")[0].lower()
        if re.search(rf"Precinct {p}\b", summary, re.IGNORECASE) and key not in summary.lower():
            errors.append(f"Precinct {p} mentioned without its note ({key})")

    # numbers in sentence that references a precinct belongs to that precinct
    for sentence in re.split(r"\.(?!\d)|[!?;\n]", summary):
        named = {int(n) for n in re.findall(r"\bPrecinct\s+(\d+)", sentence, re.IGNORECASE)}
        named = [p for p in named if p in precincts]

        if not named: 
            continue 
        
        ok = {float(p) for p in named} | ALLOWED_EXTRA

        for p in named:
            ok |= { 
                float(v) for k, v in precincts[p].items()
                if k != "note" and isinstance(v, (int, float))
            }
        
        for n in NUM_PATTERN.findall(sentence):
            if float(n.replace(",", "")) not in ok:
                errors.append(f"Number {n} not tied to precincts named in: {sentence.strip()[:60]}")

    return errors 

def buildUserPrompt(csvTextContents, monthName):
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
    
    except (APIConnectionError, APIStatusError) as e:
        print(f"Groq failed ({type(e).__name__}); falling back to OpenRouter")
        
        client = OpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=os.getenv("OPENROUTER_API_KEY", "")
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
    data = {
        "precincts": {
            int(r["precinct"]): r
            for r in rows.drop_duplicates("precinct").to_dict("records")
        }
    }

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": buildUserPrompt(csvText, monthName)},
    ]

    for attempt in range(retries):
        choice, provider = callModel(messages)
        text = (choice.message.content or "").strip()

        if text:
            issues = validateSummary(text, csvText, data)
        else:
            issues = [f"empty response (finish_reason={choice.finish_reason})"]

        if not issues:
            return (text, provider)

        print(f"Attempt {attempt + 1} rejected: {issues}")

        if text:
            messages = messages + [
                {"role": "assistant", "content": text},
                {"role": "user", "content": f"Rejected: {'; '.join(issues)}. Rewrite it fixing these and following all the rules."},
            ]

    return (None, None)