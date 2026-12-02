from classify import addCategory
from clean import startClean
from fetch import downloadIncidentReports
from spark import getSpark
from summarize import buildNeighborhoodMonth, writeT1Summary

from pyspark.sql import functions as F
import pyarrow.parquet as pq
import pyarrow.compute as pc
import re 

if __name__ == "__main__":
    sparkInstance = getSpark()
    df = sparkInstance.read.parquet("raw_complaints/")

    cleanDf, log = startClean(df)
    classifiedDf = addCategory(cleanDf)
    summary = buildNeighborhoodMonth(classifiedDf)
    summary.cache()
    summary.toPandas().to_parquet("neighbourhood_month.parquet", index=False)

    writeT1Summary(log, cleanDf)
    
    sparkInstance.stop()