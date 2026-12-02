from fetch import downloadIncidentReports
from spark import getSpark

from pyspark.sql import functions as F

if __name__ == "__main__":
    sparkInstance = getSpark()

    sparkInstance.stop()