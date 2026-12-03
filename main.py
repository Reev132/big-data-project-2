from classify import addCategory
from clean import startClean
from fetch import ensureDatasetAvailable, COMPLAINTS
from spark import getSpark
from summarize import buildNeighborhoodMonth, writeT1Summary, buildOutlook, pickLists, generateSummaryForMonth

from pyspark.sql import functions as F
from pyspark import StorageLevel
import pyarrow.parquet as pq
import pyarrow.compute as pc
import re 

if __name__ == "__main__":   
    ensureDatasetAvailable(COMPLAINTS)

    sparkInstance = getSpark()
    df = sparkInstance.read.parquet("raw/complaints").select(
        "cmplnt_num", "cmplnt_fr_dt", "ofns_desc", "addr_pct_cd", "latitude", "longitude"
    )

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
    
    for m in (7, 12):
        generateSummaryForMonth(m)