from pyspark import SparkConf
from pyspark.sql import SparkSession, functions as F

def buildSparkConfiguration(appName, settings=None): 
    conf = (
        SparkConf()
        .setAppName(appName)
        .setMaster("local[*]")
        .set("spark.driver.memory", "3g")
        .set("spark.sql.shuffle.partitions", "16")
    )

    if settings:
        conf.setAll(settings.items())
    
    return conf

def getSpark(): 
    sparkConf = buildSparkConfiguration("GroupProject2")
    return SparkSession.builder.config(conf=sparkConf).getOrCreate()