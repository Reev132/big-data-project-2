from classify import addCategory
from clean import startClean
from fetch import downloadIncidentReports
from spark import getSpark
from summarize import buildNeighborhoodMonth

from pyspark.sql import functions as F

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

    sparkInstance.stop()