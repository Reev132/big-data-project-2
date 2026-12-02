from pyspark.sql import Window, functions as F
import pandas as pd 

KEYS = ["precinct", "year", "month"]

YEARS = [2022, 2023, 2024]
MIN_ALL_MONTHS_AVG = 50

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
        [sorted(df["precint"].unique()), YEARS, range(1, 13)],
        names=["precint", "year", "month"]
    )

    df = df.set_index(["precint", "year", "month"]).reindex(grid, fill_value=0).reset_index()

    chosen = ( 
        df[df["month"] == month]
        .groupBy("precint")[["total_incidents", "avg_persons", "avg_property"]]
        .sum() / len(YEARS)
    )

    chosen.columns = ["avg_incidents", "avg_persons", "avg_property"]

    chosen["all_month_avg"] = df.groupBy("precinct")["total_incidents"].sum() / (12 * len(YEARS))
    chosen["city_share_pct"] = 100 * chosen["avg_incidents"] / chosen["avg_incidents"].sum()
    chosen["seasonal_ratio"] = chosen["avg_incidents"] / chosen["all_month_avg"].replace(0, float("nan"))

    return chosen.reset_index()