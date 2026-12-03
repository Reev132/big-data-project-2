import os
import re
from groq import Groq 
from textwrap import dedent

MODEL = os.getenv("GROQ_MODEL")

if not MODEL: 
    raise ValueError("GROQ_MODEL is not set")

ALLOWED_EXTRA = {2022.0, 2023.0, 2024.0, 3.0, 5.0, 15.0} # from upstream data
NUM_PATTERN = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?") # includes commas as well (from testing)

SYSTEM_PROMPT = dedent("""\
    You need to write brief, tourist-friendly summaries of NYC police precinct data

    Rules:
    - Use ONLY values that appear verbatim in data provided and copy that exactly. Do not 
    round, compute, or add figures of your own.
    - Use "more reported incidents" only for precincts in the most_incidents list and "fewer reported incidents" 
    only for the fewest_incidents list. Never use them to describe seasonal direction; use the 
    trend column's wording for that.
    - For each precinct's seasonal direction, use the wording in its trend column
      exactly. Do not derive your own from seasonal_ratio.
    - If every precinct in a list is "roughly flat", say that list shows little
      seasonal change.
    - Do not describe ranges, rank precincts against each other, or compare them beyond 
    what rows directly show (no "close behind", "far above", etc.)
    - Do not explain what a seasonal ratio means or mention the number 1 as a
    threshold. Describe direction only with the trend wording.
    - If row has note, include what it says when mentioning that precinct. 
    - Refer to columns in plain words ("seasonal ratio", "average incidents") and never 
    by raw column name from CSV
    - Only say a list shows little seasonal change if every row in that list has the
    trend "roughly flat". Otherwise don't say it.
    - For the first two precincts in each list, write "Precinct <number> (<borough>)"
    and give its avg_incidents, copied exactly. For the busiest precinct, also give
    its city_share_pct. Mention any other precincts by number and trend only.
    - When describing a list, group precincts by trend: name the rising ones together,
    then the roughly flat ones, then the falling ones. Never write "all X except Y".
    - Do not add intensity words to a trend. Use only "rising", "falling", or
    "roughly flat", never "slight", "sharp", "steady", "sharply", or "modest".
    - State averages as facts about this month ("have the most reported incidents
    this month"). Do not use "typically", "usually", "generally", or "tend to".
    - Must be under 200 words without lists!
""")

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

def generateSummary(csvTextContents, monthName, retries=3):
    groqClient = Groq()

    messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": buildUserPrompt(csvTextContents, monthName)},
    ]

    for attempt in range(retries):
        llmResponse = groqClient.chat.completions.create(
            model=MODEL, 
            max_completion_tokens=1500, # 100 tokens = 75 words and 200 words is about 300 tokens (but reasoning counts as "silent" tokens too so it may consume more therefore * 5 should be plenty)
            temperature=0,
            reasoning_effort="low",
            messages=messages,
        )

        responseAsText = (llmResponse.choices[0].message.content or "").strip()
        badNumbers = validate(responseAsText, csvTextContents)

        if responseAsText and not badNumbers:
            return responseAsText

        print(f"Attempt {attempt + 1}: rejected, numbers not in the data: {badNumbers}")
        print(responseAsText) # sample text from response

        if not responseAsText:
            messages = messages + [
                {"role": "assistant", "content": responseAsText},
                {"role": "user", "content": f"That summary used numbers that are not in the data: {badNumbers}. Rewrite it using only values from the rows."},
            ]
        else:
            print(f"Attempt {attempt + 1}: rejected, numbers not in the data: {badNumbers}")
    
    return None