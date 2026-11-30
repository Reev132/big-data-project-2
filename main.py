from pyspark.sql import SparkSession

def getSpark(): 
    return SparkSession.builder.appName("GroupProject2").master("local[*]").getOrCreate()

if __name__ == "__main__":
    sparkInstance = getSpark()
    sparkInstance.stop()