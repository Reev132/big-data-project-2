from clean import startClean
from fetch import downloadIncidentReports
from spark import getSpark

from pyspark.sql import functions as F

if __name__ == "__main__":
    sparkInstance = getSpark()
    df = sparkInstance.read.parquet("raw_complaints/")

    clean_df, log = startClean(df)
    for name, rowsAfter, removed in log:
        print(f"{name:40s} rows after: {rowsAfter:>9,}  removed: {removed:>6,}")

    sparkInstance.stop()