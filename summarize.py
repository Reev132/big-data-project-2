from pyspark.sql import Window, functions as F

KEYS = ["precinct", "year", "month"]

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