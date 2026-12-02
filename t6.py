"""
Task 6 - Best Month to Visit
Inputs : city_temperature.csv (from HW2/HW4) and neighbourhood_month.parquet (Task 1)
Output : t6_best_months.csv
Run    : python t6.py
"""
import calendar
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

# ---- Settings: change CITY to your team's city, spelled as in city_temperature.csv ----
CITY = "New York"         # if no rows match, the script prints the city names in the CSV
TEMP_FILE = "city_temperature.csv"
T1_FILE = "neighbourhood_month.parquet"
COMFORT_F = 70.0          # comfortable temperature from the brief
W_TEMP, W_INC = 0.7, 0.3  # scoring weights (temperature vs incidents), must add to 1

MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def monthly_temperature(spark):
    """Average temperature for each month over 2020-2024 for our city."""
    t = spark.read.csv(TEMP_FILE, header=True, inferSchema=True)

    # Stop early if CITY is spelled differently in the CSV (e.g. "New York City")
    if t.filter(F.col("City") == CITY).limit(1).count() == 0:
        cities = sorted(r["City"] for r in t.select("City").distinct().collect())
        raise SystemExit(f"No rows for City == '{CITY}'. Cities in the file: {cities}")

    t = t.filter(
        (F.col("City") == CITY)
        & F.col("Year").between(2020, 2024)
        & (F.col("AvgTemperature") != 9999.9)   # same invalid-reading rule as HW2
        & F.col("AvgTemperature").isNotNull()
    )
    # Average all valid daily readings in each month (Jan of every year together, etc.)
    return (t.groupBy("Month")
             .agg(F.avg("AvgTemperature").alias("avg_temp_f"))
             .withColumnRenamed("Month", "month"))


def monthly_incidents(spark):
    """City's average monthly incident total over 2022-2024."""
    n = spark.read.parquet(T1_FILE)
    # Step 1: city total for each (year, month) = sum over all neighbourhoods
    city = n.groupBy("year", "month").agg(F.sum("total_incidents").alias("city_total"))
    # Step 2: average those totals across the 3 years for each month
    return city.groupBy("month").agg(F.avg("city_total").alias("avg_incidents"))


def minmax(s):
    """Rescale a column to 0-1 so temperature and incidents can be added fairly."""
    return (s - s.min()) / (s.max() - s.min()) if s.max() > s.min() else s * 0


def best_months():
    """Build the 12-row table, score each month, and return it ranked (best first)."""
    spark = SparkSession.builder.appName("T6").getOrCreate()

    # Join the two 12-row tables on month; small enough to finish in pandas
    df = (monthly_temperature(spark)
          .join(monthly_incidents(spark), on="month")
          .toPandas())

    df["temp_distance"] = (df["avg_temp_f"] - COMFORT_F).abs()   # degrees away from 70 F

    # Months have different lengths (Feb 28-29 days, others 30-31), so a monthly total
    # makes short months look calmer. Score on incidents per day instead.
    # Days = average length of that month over 2022-2024 (Feb = 28.33 because 2024 is a leap year).
    df["days_in_month"] = df["month"].apply(
        lambda m: sum(calendar.monthrange(y, int(m))[1] for y in (2022, 2023, 2024)) / 3)
    df["incidents_per_day"] = df["avg_incidents"] / df["days_in_month"]

    # Score: lower is better. Temperature distance and incidents per day both scaled to 0-1, then weighted.
    df["score"] = (W_TEMP * minmax(df["temp_distance"])
                   + W_INC * minmax(df["incidents_per_day"]))

    df = df.sort_values("score").reset_index(drop=True)
    df["rank"] = df.index + 1
    df["month_name"] = df["month"].apply(lambda m: MONTH_NAMES[int(m) - 1])

    cols = ["rank", "month", "month_name", "avg_temp_f", "temp_distance",
            "avg_incidents", "incidents_per_day", "score"]
    return df[cols].round(2)


if __name__ == "__main__":
    table = best_months()
    table.to_csv("t6_best_months.csv", index=False)
    print(table.to_string(index=False))
    print("\nRecommended months:", ", ".join(table["month_name"].head(3)))
