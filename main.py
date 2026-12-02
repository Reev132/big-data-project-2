from classify import addCategory
from clean import startClean
from fetch import downloadIncidentReports
from spark import getSpark

from pyspark.sql import functions as F

if __name__ == "__main__":
    sparkInstance = getSpark()
    df = sparkInstance.read.parquet("raw_complaints/")

    clean_df, log = startClean(df)
    classified_df = addCategory(clean_df)

    (classified_df.filter(F.col("category") == "other")
        .groupBy("ofns_desc").count()
        .orderBy(F.desc("count"))
        .show(100, truncate=False))

    classified_df.groupBy("category").count().orderBy(F.desc("count")).show()
    
    sparkInstance.stop()