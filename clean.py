from pyspark.sql import functions as F
from datetime import datetime 

START_INCLUSIVE = datetime(2022, 1, 1)
END_EXCLUSIVE = datetime(2025, 1, 1)
LAT_MIN, LAT_MAX = 40.49, 40.92
LON_MIN, LON_MAX = -74.27, -73.68
PLACEHOLDERS = ["(null)", ""]

class DataFrameCleaner:
    @staticmethod
    def normalizedPlaceholdersAsNullObjects(dataFrame):
        return dataFrame.select([
                F.when(F.trim(F.col(c)).isin(PLACEHOLDERS), F.lit(None))
                .otherwise(F.col(c)).alias(c)

                for c in dataFrame.columns
        ])

    @staticmethod
    def addTypedColumns(dataFrame):
        return (dataFrame
            .withColumn("incident_ts", F.expr("try_cast(cmplnt_fr_dt as timestamp)"))
            .withColumn("lat", F.expr("try_cast(latitude as double)"))
            .withColumn("lon", F.expr("try_cast(longitude as double)"))
            .withColumn("precinct", F.expr("try_cast(addr_pct_cd as int)"))
        )

    @staticmethod
    def deduplicate(dataFrame):
        return dataFrame.dropDuplicates(["cmplnt_num"])

    @staticmethod
    def dropMissingDates(dataFrame):
        return dataFrame.filter(
            F.col("incident_ts").isNotNull()
            & (F.col("incident_ts") >= F.lit(START_INCLUSIVE.isoformat()).cast("timestamp"))
            & (F.col("incident_ts") < F.lit(END_EXCLUSIVE.isoformat()).cast("timestamp"))
        )

    @staticmethod
    def dropMissingPrecincts(dataFrame):
        return dataFrame.filter(F.col("precinct").isNotNull())
    
    @staticmethod
    def dropInvalidCoordinates(dataFrame):
        return dataFrame.filter(
            F.col("lat").isNotNull() & F.col("lon").isNotNull()
            & F.col("lat").between(-90, 90) & F.col("lon").between(-180, 180)
            & (F.col("lat") != 0) & (F.col("lon") != 0)
        )
    
    @staticmethod
    def dropOutsideCity(dataFrame):
        return dataFrame.filter(
            F.col("lat").between(LAT_MIN, LAT_MAX)
            & F.col("lon").between(LON_MIN, LON_MAX)
        )
    
STEPS = [
    ("duplicate reports", DataFrameCleaner.deduplicate),
    ("missing or out-of-range date", DataFrameCleaner.dropMissingDates),
    ("missing neighbourhood (precinct)", DataFrameCleaner.dropMissingPrecincts),
    ("invalid coordinates", DataFrameCleaner.dropInvalidCoordinates),
    ("outside city", DataFrameCleaner.dropOutsideCity),
]

def startClean(dataFrame):
    cleanedDataFrame = DataFrameCleaner.addTypedColumns(DataFrameCleaner.normalizedPlaceholdersAsNullObjects(dataFrame))
    previous = cleanedDataFrame.count()

    log = [("started with", previous, 0)]

    for name, step in STEPS:
        cleanedDataFrame = step(cleanedDataFrame)
        current = cleanedDataFrame.count()
        log.append((name, current, previous - current))
        previous = current
    
    return cleanedDataFrame, log