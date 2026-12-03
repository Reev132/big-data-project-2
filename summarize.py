from llm import generateSummary
from pyspark.sql import Window, functions as F

import calendar
import pandas as pd 

KEYS = ["precinct", "year", "month"]

YEARS = [2022, 2023, 2024]
MIN_ALL_MONTHS_AVG = 50
MIN_FEWEST_AVG = 15 # this is because precinct 116 has all-month avg of 9.0 (so we set a margin to get values between 10 and 26)


"""
precinct -> qualifiable NYC borough name
Map: https://hub.arcgis.com/maps/c6777979b5024636b63f2736e74e4484/explore?location=40.669534%2C-73.760169%2C10
NYPD abbrieviations (from map's legend needing to be translated): https://www.n2nov.net/nypdabbr.html
"""

MANHATTAN_SOUTH = {1, *range(5, 8), 9, 10, 13, 14, 17, 18}
MANHATTAN_NORTH = {*range(19, 21), *range(22, 27), 28, 30, *range(32, 35)}
BRONX = {*range(40, 51), 52}
BROOKLYN_SOUTH = {*range(60, 64), *range(66, 73), 76, 78}
BROOKLYN_NORTH = {73, 75, 77, 79, 81, 83, 84, 88, 90, 94}
QUEENS_SOUTH = {*range(100, 104), *range(105, 108), 113}
QUEENS_NORTH = {104, *range(108, 113), 114, 115}
STATEN_ISLAND = range(120, 124)

BOROUGHS = {
    "Manhattan South": MANHATTAN_SOUTH,
    "Manhattan North": MANHATTAN_NORTH,
    "Bronx": BRONX,
    "Brooklyn South": BROOKLYN_SOUTH,
    "Brooklyn North": BROOKLYN_NORTH,
    "Queens South": QUEENS_SOUTH,
    "Queens North": QUEENS_NORTH,
    "Staten Island": STATEN_ISLAND,
}

def buildNeighborhoodMonth(dataFrame):
    dataFrame = (
        dataFrame.withColumn("year", F.year("incident_ts"))
        .withColumn("month", F.month("incident_ts"))
    )

    totals = dataFrame.groupBy(*KEYS).agg(
        F.count("*").alias("total_incidents"),
        F.sum((F.col("category") == "crimes against persons").cast("int")).alias("persons"),
        F.sum((F.col("category") == "crimes against property").cast("int")).alias("property"),
        F.sum((F.col("category") == "other").cast("int")).alias("other"),
    )

    counts = (
        dataFrame.filter(
            F.col("ofns_desc").isNotNull()
        ).groupBy(*KEYS, "ofns_desc").count()
    )

    window = Window.partitionBy(*KEYS).orderBy(F.desc("count"), F.asc("ofns_desc"))
    topThree = (
        counts.withColumn("rank", F.row_number().over(window))
            .filter(F.col("rank") <= 3)
            .groupBy(*KEYS)
            .agg(F.sort_array(F.collect_list(F.struct("rank", "ofns_desc"))).alias("t"))
            .select(*KEYS, F.col("t.ofns_desc").alias("top3_offences"))
    )

    return totals.join(topThree, KEYS, "left").orderBy(*KEYS)

def writeT1Summary(log, cleanedDf, path="t1_summary.txt"):
    r = cleanedDf.agg(F.min("incident_ts").alias("lo"), F.max("incident_ts").alias("hi")).first()
    neighborhoods = cleanedDf.select("precinct").distinct().count()

    lines = [f"Rows started with: {log[0][1]:,}", ""]
    for name, rowsAfter, removed in log[1:]:
        lines.append(
            f"{name}: before {rowsAfter + removed:,}, after {rowsAfter:,}, removed {removed:,}"
        )
    lines += [
        "",
        f"Number of neighbourhoods (police precincts): {neighborhoods}",
        f"Date range: {r['lo']:%Y-%m-%d} to {r['hi']:%Y-%m-%d}",
    ]

    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")

def trend(r):
    """ 
    Computes a static trend for ranges below 0.95 and greater than 1.05
    """
    if r > 1.05: return "rising"
    if r < 0.95: return "falling"
    return "roughly flat"

def borough(p):
    """ 
    From analyzing out the NYC Open Data API shape so that a 
    precinct number from an LLM response points to a borough which 
    is helpful as opposed to just a number that a tourist can't 
    exactly understand 
    """
    for name, precincts in BOROUGHS.items():
        if p in precincts:
            return name
    
    return "Unknown"

def buildOutlook(path, month):
    """ 
    Builds out an outlook for a particular month with its properties: three-year average + part of city
    total + ratio to precint average over all months. 

    Order of operations here: 
    1. Load out parquet (from neighbourhood_month.parquet) to which we keep precint + year + month + total + persons + property
    2. Then we build out full table (densify) via doing cartesian product between precint, year, and month + zero-fill all
    3. Then filtering for chosen month -> average each precint's total + persons + property across three years
    4. all month average per precint
    5. city percentage with chosen average of precint by summation of all precint average's
    6. seasonal average via chosen month avg by all months average (NaN if 0 for all month avg to prevent divide by zero errors)
    
    Returns out after order of operations a dataframe with one row per precint 
    """

    df = pd.read_parquet(path)[["precinct", "year", "month", "total_incidents", "persons", "property"]]

    grid = pd.MultiIndex.from_product(
        [sorted(df["precinct"].unique()), YEARS, range(1, 13)],
        names=["precinct", "year", "month"]
    )

    df = df.set_index(["precinct", "year", "month"]).reindex(grid, fill_value=0).reset_index()

    chosen = ( 
        df[df["month"] == month]
        .groupby("precinct")[["total_incidents", "persons", "property"]]
        .sum() / len(YEARS)
    )

    chosen.columns = ["avg_incidents", "avg_persons", "avg_property"]

    chosen["all_month_avg"] = df.groupby("precinct")["total_incidents"].sum() / (12 * len(YEARS))
    chosen["city_share_pct"] = 100 * chosen["avg_incidents"] / chosen["avg_incidents"].sum()
    chosen["seasonal_ratio"] = chosen["avg_incidents"] / chosen["all_month_avg"].replace(0, float("nan"))
    chosen["low_volume"] = chosen["all_month_avg"] < MIN_FEWEST_AVG
    chosen["borough"] = [borough(p) for p in chosen.index]

    return chosen.reset_index()

def pickLists(outlook):
    """ 
    Rows from Outlook Dataframe sent to LLM and there might be a case in which a precint can appear
    more than one time; therefore, rows have an identifier that tells where it came from
    """

    steady = outlook[outlook["all_month_avg"] >= MIN_ALL_MONTHS_AVG]
    real = outlook[outlook["all_month_avg"] >= MIN_FEWEST_AVG]
    rows = pd.concat(
        [
            outlook.nlargest(5, "avg_incidents").assign(list="most_incidents"),
            steady.nlargest(5, "seasonal_ratio").assign(list="largest_seasonal_increase"),
            real.nsmallest(5, "avg_incidents").assign(list="fewest_incidents"),
        ], 
        ignore_index=True
    )

    rows = rows[["list", "precinct", "borough", "avg_incidents", "city_share_pct", "seasonal_ratio", "avg_persons", "avg_property"]]
    rows = rows.round({ 
        "avg_incidents": 1,
        "city_share_pct": 1,
        "seasonal_ratio": 2,
        "avg_persons": 1,
        "avg_property": 1
    })

    rows["trend"] = rows["seasonal_ratio"].map(trend)
    rows["note"] = rows["precinct"].map({22: "Central Park (few residents)"}).fillna("")

    return rows

def generateSummaryForMonth(month, src="neighbourhood_month.parquet"):
    """ 
    Writes out the outlook table for a selected calendar month and writes
    two files: 
     - t2_outlook_<month>.csv -> shows every precinct and its 2022-2024 avg for the month, percentage of city total, and seasonal ratio
     - t2_summary_<month>.md -> LLM-written tourist summary + fifteen row table (top 5 largest and smallest incidents + top 5 via seasonal increase)
    
    If we have repeated failures, then tourist summary can't be included; therefore, table kept instead
    """

    name = calendar.month_name[month]
    outlookTable = buildOutlook(src, month)
    outlookTableRowsForLLM = pickLists(outlookTable)

    outlookTable.round(2).to_csv(f"t2_outlook_{name.lower()}.csv", index=False)
    generatedSummary, provider = generateSummary(outlookTableRowsForLLM, name)

    with open(f"t2_summary_{name.lower()}.md", "w") as f: 
        f.write(f"# {name} outlook (2022-2024 average)\n\n")

        if generatedSummary:
            f.write(generatedSummary + "\n\n")
        else: 
            print("Failed to generate summary therefore table only!")
        
        f.write(outlookTableRowsForLLM.to_markdown(index=False) + "\n\n")

        f.write(f"_Summary brought to you by {provider}._")