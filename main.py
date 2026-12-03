from classify import addCategory
from clean import startClean
from fetch import ensureDatasetAvailable, COMPLAINTS
from spark import getSpark
from summarize import buildNeighborhoodMonth, writeT1Summary, buildOutlook, pickLists

from pyspark.sql import functions as F
from pyspark import StorageLevel
import pyarrow.parquet as pq
import pyarrow.compute as pc
import re 

if __name__ == "__main__":   
    ensureDatasetAvailable(COMPLAINTS)

    sparkInstance = getSpark()
    df = sparkInstance.read.parquet("raw/complaints")

    cleanDf, log = startClean(df)
    cleanDf = cleanDf.persist(StorageLevel.DISK_ONLY)
    cleanDf.count()

    classifiedDf = addCategory(cleanDf)
    summary = buildNeighborhoodMonth(classifiedDf)
    summary.cache()
    summary.toPandas().to_parquet("neighbourhood_month.parquet", index=False)

    writeT1Summary(log, cleanDf)

    cleanDf.unpersist()
    sparkInstance.stop()
    
    full = buildOutlook("neighbourhood_month.parquet", 7)
    print(pickLists(full)[lambda d: d["list"] == "fewest_incidents"])