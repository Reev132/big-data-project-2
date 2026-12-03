import os
import re
from groq import Groq 
from textwrap import dedent

MODEL = os.getenv("GROQ_MODEL")

if not MODEL: 
    raise ValueError("GROQ_MODEL is not set")

ALLOWED_EXTRA = {2022.0, 2023.0, 2024.0, 3.0, 5.0, 15.0} # from upstream data
NUM_PATTERN = re.compile(r"\d+(?:\.\d+)?")

def numbersIn(text):
    return {
        float(m.replace(",", "")) for m in NUM_PATTERN.findall(text)
    }

def validate(summary, csvTextContents):
    """ 
    Presents numbers in summary that don't appear in csv rows sent 
    """

    allowed = numbersIn(csvTextContents) | ALLOWED_EXTRA # union from row numbers + allowed extras found in data
    return sorted(numberIn for numberIn in numbersIn(summary) if numberIn not in allowed)

def buildPrompt(csvTextContents, monthName):
    PROMPT = dedent("""\
    Below are fifteen rows of NYC police precinct crime data for {month} that
    is average over 2022 to 2024. 

    Columns available to you: 
    - list (which ranking row came from)
    - precinct
    - avg_incidents
    - city_share_pct
    - seasonal_ratio (above 1 tells you that incidents rise in this month)
    - avg_persons 
    - avg_property
    - note
    
    Note: other crime types if not from persons or property make up the rest so that they 
    do not sum to avg_incidents

    Additionally, a precinct can appear under more than one list and there might be a 
    precinct that isn't necessarily a safe neighborhood due to low population, like precinct 22
    
    Write just a brief (under 200 words) and tourist friendly summary of where incidents are 
    higher and lower this month. Use ONLY values that appear verbatim in data and copy that exactly
    (DO NOT round, compute, or add figures of your own)

    Describe precincts with seasonal_ratio above 1 as rising and below 1 as falling, and treat ratios between 0.95 and 1.05 as roughly flat.
    Never describe an area as safe, dangerous, risky, or similar. Describe it only in terms of reported incidents (for example, "more reported incidents" or "fewer reported incidents").
    Do not describe ranges or compare precincts beyond what the rows directly show.

    {csvContent}
    """)

    return PROMPT.format(month=monthName, csvContent=csvTextContents)

def generateSummary(csvTextContents, monthName, retries=3):
    groqClient = Groq()
    prompt = buildPrompt(csvTextContents, monthName)

    for attempt in range(retries):
        llmResponse = groqClient.chat.completions.create(
            model=MODEL, 
            max_completion_tokens=1500, # 100 tokens = 75 words and 200 words is about 300 tokens (but reasoning counts as "silent" tokens too so it may consume more therefore * 5 should be plenty)
            temperature=0,
            reasoning_effort="low",
            messages=[{"role": "user", "content": prompt}],
        )

        responseAsText = (llmResponse.choices[0].message.content or "").strip()
        badNumbers = validate(responseAsText, csvTextContents)

        if responseAsText and not badNumbers:
            return responseAsText

        if not responseAsText:
            print(f"Attempt {attempt + 1}: empty response (finish_reason={llmResponse.choices[0].finish_reason})")
        else:
            print(f"Attempt {attempt + 1}: rejected, numbers not in the data: {badNumbers}")
    
    return None