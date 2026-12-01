from pyspark.sql import SparkSession
from data import downloadAsParquet

def getSpark(): 
    return SparkSession.builder.appName("GroupProject2").master("local[*]").getOrCreate()

if __name__ == "__main__":
    sparkInstance = getSpark()

    total = downloadAsParquet("complaints.parquet")
    print(f"Downloaded: {total} rows")

    sparkInstance.stop()