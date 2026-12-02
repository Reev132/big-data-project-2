from pyspark.sql import functions as F
from datetime import datetime 

START_INCLUSIVE = datetime(2022, 1, 1)
END_EXCLUSIVE = datetime(2025, 1, 1)
LAT_MIN, LAT_MAX = 40.49, 40.92
LON_MIN, LON_MAX = -74.27, -73.68
PLACEHOLDERS = ["(null)", ""]

class DataFrameCleaner:
    def normalizedPlaceholdersAsNullObjects(dataFrame):
        """ 
        (null) and blank strings -> NULL objects in columns
        """

        return dataFrame.select([
                F.when(F.trim(F.col(c)).isin(PLACEHOLDERS), F.lit(None))
                .otherwise(F.col(c)).alias(c)

                for c in dataFrame.columns
        ])

    def addTypedColumns(dataFrame):
        """ 
        Appends Typed Columns to the best of its ability (null for bad values) and for 
        certain fields, these come from the Socrata API response format for Complaint 
        Data Historic
        """

        return (dataFrame
            .withColumn("incident_ts", F.expr("try_cast(cmplnt_fr_dt as timestamp)"))
            .withColumn("lat", F.expr("try_cast(latitude as double)"))
            .withColumn("lon", F.expr("try_cast(longitude as double)"))
            .withColumn("precinct", F.expr("try_cast(addr_pct_cd as int)"))
        )

class DataCleaner:
    def deduplicate(dataFrame):
        return dataFrame.dropDuplicates(["cmplnt_num"])

    def dropMissingDates(dataFrame):
        return dataFrame.filter(
            F.col("incident_ts").isNotNull()
            & (F.col("incident_ts") >= F.lit(START_INCLUSIVE.isoformat()).cast("timestamp"))
            & (F.col("incident_ts") < F.lit(END_EXCLUSIVE.isoformat()).cast("timestamp"))
        )

    def dropMissingNeighborhood(dataFrame):
        return dataFrame.filter(F.col("precinct").isNotNull())
    
    def dropInvalidCoordinates(dataFrame):
        return dataFrame.filter(
            F.col("lat").isNotNull() & F.col("lon").isNotNull()
            & F.col("lat").between(-90, 90) & F.col("lon").between(-180, 180)
            & (F.col("lat") != 0) & (F.col("lon") != 0)
        )
    
    def dropOutsideCity(dataFrame):
        return dataFrame.filter(
            F.col("lat").between(LAT_MIN, LAT_MAX)
            & F.col("lon").between(LON_MIN, LON_MAX)
        )
    
    def dataFrameClean(dataFrame):
        """ 
        Follows STEPS within DataFrameClean class to help repair raw data from Socrata API
        """

        dataFrame = addTypedColumns(normalizedPlaceholdersAsNullObjects(dataFrame))


STEPS = [
    ("duplicate reports", DataCleaner.deduplicate),
    ("missing or out-of-range date", DataCleaner.dropMissingDates),
    ("missing neighbourhood (precinct)", DataCleaner.dropMissingNeighborhood),
    ("invalid coordinates", DataCleaner.dropInvalidCoordinates),
    ("outside city", DataCleaner.dropOutsideCity),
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