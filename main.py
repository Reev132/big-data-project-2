from classify import addCategory
from clean import startClean
from fetch import downloadIncidentReports
from spark import getSpark
from summarize import buildNeighborhoodMonth

from pyspark.sql import functions as F
import pyarrow.parquet as pq
import pyarrow.compute as pc

if __name__ == "__main__":
    sparkInstance = getSpark()
    df = sparkInstance.read.parquet("raw_complaints/")

    cleanDf, log = startClean(df)
    classifiedDf = addCategory(cleanDf)
    summary = buildNeighborhoodMonth(classifiedDf)
    summary.cache()

    print("summary rows:", summary.count())
    
    summary.show(10, truncate=False)
    summary.toPandas().to_parquet("neighbourhood_month.parquet", index=False)

    summary.agg(
        F.sum("total_incidents").alias("total"),
        F.sum("persons").alias("persons"),
        F.sum("property").alias("property"),
        F.sum("other").alias("other"),
    ).show()

    sparkInstance.stop()

    t = pq.read_table("neighbourhood_month.parquet")
    print("rows:", t.num_rows)                      # 2795
    for c in ["total_incidents", "persons", "property", "other"]:
        print(c, pc.sum(t[c]).as_py())