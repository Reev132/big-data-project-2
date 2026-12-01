from pyspark.sql import SparkSession
from data import fetchAllComplaintDataHistoricPage

def getSpark(): 
    return SparkSession.builder.appName("GroupProject2").master("local[*]").getOrCreate()

if __name__ == "__main__":
    sparkInstance = getSpark()

    data = fetchAllComplaintDataHistoricPage()

    print(f"Fetched {len(data)} rows")
    print(f"Wrote {toParquet(data)}")

    sparkInstance.stop()