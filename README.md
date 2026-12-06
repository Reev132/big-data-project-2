# SafeStay: An LLM-Assisted Trip Planner for New York City

CS4371.001 (Fall 2026): Group Project 2 by team #27 for New York City

SafeStay is our trip planner for New York City, which pulls in NYPD complaint records, hotel prices from Xotelo, historical temperatures, and attractions from OpenStreetMap. From there, you're able to ask for a trip (say, "a week in July, under $250 a night"). Two LLMs help with the monthly summaries and the chat and as we want accuracy in our information for travelers using this application, we made sure to let the LLM use numbers built from our processed data and API results, and hotel prices show when they were fetched (in the offchance the Hotels API starts to fail). We also say "reported incidents" instead of calling an area safe or dangerous, because complaint data can't really tell you that.

## 1. Pre-Requisites
- Python 3.10+
- **Java 11 or 17** (required by PySpark; check with `java -version`)
- A working internet connection (preferiably fast) for the first run (later runs will use `cache/`)
- Free accounts and keys: NYC Open Data app token, Groq, Google AI Studio (Gemini), OpenRouter (backup)

## 2. Install

```bash
git clone https://github.com/Reev132/big-data-project-2 && cd big-data-project-2
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
mkdir -p cache # API cache folder (needs to exist)
```

_Note: on, windows, you can use .venv\Scripts\activate_

## 3. Environment variables
Copy the .env.example and fill that with your keys for your .env file.

```bash
cp .env.example .env
```

## 4. Project layout
The following sections explain what each Python file does and how it relates to the project tasks:

### Task 1:
- `fetch.py` helps download NYPD complaint data month by month into intermediary parquet files (36 in total per month for three years) into `raw/complaints` 
- `clean.py` helps clean up the dataset a bit by resolving types and nulls so that we're able to process this into our classification spark step
- `classify.py` helps organize data from all the NYPD complaints and "buckets" them into the three categories: persons, property, and other (other here is the catch-all for all crimes that aren't really persons or property)
- `spark.py` helps to instantiate the PySpark process for our code and builds out its configuration
- `summarize.py` builds out the `neighbourhood_month.parquet` file to be processed by other tasks 
- `main.py` is the driver code for running task #1 and then task #2 for July and December

### Task 2:
- `llm.py` contains system and user prompts for generating a summary from `neighbourhood_month.parquet` file and then passes that off to Groq client call (OpenRouter as backup if Groq fails) + validates the LLM's response to make sure its claims are supported by the underlying data.

### Task 3:
- `t3.py`: asks Groq and Gemini to rate precincts, with and without data, and then does a comparison of the LLM responses 

### Task 4 through 8:
- `geography.py` does precinct polygons, point-in-polygon, haversine distance calculations 
- `hotels.py` invokes the Xotelo API to search for Hotels 
- `attractions.py` uses the Overpass API to look for attractions

### Task 5 
- `t5_app.py` starts up Streamlit and serves the SafeStay application
- `t5_llm_utils.py` and `t5_data_utils.py` does request parsing, answers, and data loading for a user response

### Tasks 6 and 7
- `t6.py` finds the best months via the city-temperature CSV + fewer reported incidents
-  `t7_evaluate.py`, `t7_tests.json` are the evaluation scripts and the 23 test requests to ensure LLM is working and operational and valid

## 5. How to run each task

Run everything from the project root, with the virtual environment active and then follow the below instructions per desired task:

### Task 1 + Task 2: Spark pipeline and monthly outlook
```bash
python main.py
```

### Task 3: LLMs vs. the real data
```bash
python t3.py
```

### Task 4: Hotel search
```bash
python hotels.py
```

### Task 6: Best month to visit
```bash
python t6.py
```

### Task 8: Places to visit and best neighbourhoods
```bash
python attractions.py
```

### Task 5: Web app (chat + map)
```bash
streamlit run t5_app.py
```
Opens at http://localhost:8501.

- *Chat tab*: type your request in and the app converts it into the required format and asks follow-up questions if any details are missing. Conversations are saved while this app is running and you may create new conversations as needed.
- *Map tab*: you can select a month and set your budget to view hotels (indicated in blue markers) and attractions (indicated in red markers) on the map. A list of recommended places and neighborhoods is below the map for you to see.

### Task 7: System evaluation

To help check the validity of our system, you may run the below evaluation script: 

```bash
python t7_evaluate.py # runs the real assistant on 23 requests
python t7_evaluate.py --dummy # test the script without the assistant
```

After running the above, you should get the following files: `t7_evaluation.csv`, `t7_results.md`

## 6. Caching and rate limits

- Hotel list, hotel rates, precincts, attractions, and LLM answers are saved under `cache/` for faster loading and fault tolerance in the offchance that a service is down
- Cached responses are reused rather than reinvoking APIs again.
- To force a refresh, remove the `cache/` folder
- If the hotel API or Groq is unavailable, cached prices are used and labelled with their age.

## 7. Data sources

- NYPD Complaint Data (NYC Open Data, dataset `qgea-i56i`) hosted on Socrata API
- NYPD precinct boundaries (NYC Open Data, dataset `y76i-bdw7`) also hosted on Socrata API
- Hotel prices are powered by Xotelo API (location key for New York City `g60763`)
- Attractions are powered by OpenStreetMap via Overpass API, © OpenStreetMap contributors (ODbL)
- Temperatures CSV are attached in repo root and from Big Data Management homeworks
- LLMs: 
 - Groq `openai/gpt-oss-120b` (main) or OpenRouter (backup if Groq is down)
 - Gemini Flash (Task 3)

## 8. Notes and limitations

- The neighbourhoods are really NYPD precincts (78 in our data). `geography.py` maps them to names people would recognize, but the borders don't always match what locals constitute an NYC neighborhood
- Precinct 116 (Rosedale/Laurelton) has almost no complaints, so we marked that as low volume
- Reported incidents are not the same as risk to a visitor. Complaint counts are affected by how many people live there, how busy the area is, and how often things get reported
- SafeStay only searches and compares prices and does not book anything or handle payment
- Hotel prices only exist for four cached dates: 2026-12-10, 2026-12-15, 2027-03-05, and 2027-07-10
- The amount of threads you supply for the first task can really affect the download speed of the NYPD data as it is massive (so the better your system is, the more threads you may pass in)