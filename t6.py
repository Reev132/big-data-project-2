"""
Task 6 - Best Month to Visit (New York)

What it does:
  For each of the 12 months it works out
    - New York's average temperature (2020-2024) and how far that is from a comfortable 70 F
    - the city's average monthly reported-incident total (2022-2024) and incidents per day
  then combines them into one score and ranks the months. The 3 lowest scores are recommended.

Inputs : city_temperature.csv          (daily temperatures, from HW2/HW4)
         neighbourhood_month.parquet   (Task 1 output: one row per precinct, year, month)
Output : t6_best_months.csv            (12 rows, best month first)
Run    : python t6.py
"""
import calendar                                   # standard library: tells us how many days a month has
from pyspark.sql import SparkSession              # Spark entry point
from pyspark.sql import functions as F            # Spark column functions (col, avg, sum, ...)

# ---------------- Settings ----------------
CITY = "New York"          # must match the "City" column of city_temperature.csv exactly
TEMP_FILE = "city_temperature.csv"
T1_FILE = "neighbourhood_month.parquet"
COMFORT_F = 70.0           # the comfortable temperature given in the brief
W_TEMP, W_INC = 0.7, 0.3   # scoring weights: 70% comfort, 30% reported incidents (they add to 1)

# Month numbers 1-12 -> short names, used for printing the result
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def monthly_temperature(spark):
    """Return a 12-row Spark table: month, avg_temp_f (average over 2020-2024)."""
    # Read the CSV; header=True uses the first line as column names,
    # inferSchema=True makes Spark detect numbers instead of reading everything as text
    t = spark.read.csv(TEMP_FILE, header=True, inferSchema=True)

    # Safety check: if CITY is spelled differently in the file (e.g. "New York City"),
    # stop and print every city name so the right spelling can be copied into CITY
    if t.filter(F.col("City") == CITY).limit(1).count() == 0:
        cities = sorted(r["City"] for r in t.select("City").distinct().collect())
        raise SystemExit(f"No rows for City == '{CITY}'. Cities in the file: {cities}")

    # Keep only valid New York readings from 2020-2024
    t = t.filter(
        (F.col("City") == CITY)                    # our city only
        & F.col("Year").between(2020, 2024)        # the years the brief asks for
        & (F.col("AvgTemperature") != 9999.9)      # 9999.9 marks a missing reading (same rule as HW2)
        & F.col("AvgTemperature").isNotNull()      # skip empty values too
    )

    # Group all daily readings by month number (every January of every year together, etc.)
    # and average them -> one average temperature per month
    return (t.groupBy("Month")
             .agg(F.avg("AvgTemperature").alias("avg_temp_f"))
             .withColumnRenamed("Month", "month"))   # lower-case name so it joins with the incident table


def monthly_incidents(spark):
    """Return a 12-row Spark table: month, avg_incidents (average monthly city total, 2022-2024)."""
    # Task 1's table: one row per precinct, year and month with total_incidents
    n = spark.read.parquet(T1_FILE)

    # Step 1: add up all precincts -> the whole city's total for each (year, month), 36 rows
    city = n.groupBy("year", "month").agg(F.sum("total_incidents").alias("city_total"))

    # Step 2: average each month over the 3 years -> 12 rows
    # (e.g. avg of Jan 2022, Jan 2023, Jan 2024)
    return city.groupBy("month").agg(F.avg("city_total").alias("avg_incidents"))


def minmax(s):
    """Rescale a pandas column to 0-1: the smallest value becomes 0, the largest becomes 1.

    Temperature (degrees) and incidents (counts) have different units, so they can only
    be added once both are on the same 0-1 scale. If every value is the same, return 0s
    (avoids dividing by zero).
    """
    return (s - s.min()) / (s.max() - s.min()) if s.max() > s.min() else s * 0


def best_months():
    """Build the 12-row table, score each month, and return it ranked (best month first).

    Task 5 (the assistant) can call this function, or simply read t6_best_months.csv.
    """
    # Start Spark (or reuse it if it is already running)
    spark = SparkSession.builder.appName("T6").getOrCreate()

    # Join the temperature and incident tables on the month number.
    # The result is only 12 rows, so convert it to pandas for the scoring maths.
    df = (monthly_temperature(spark)
          .join(monthly_incidents(spark), on="month")
          .toPandas())

    # How far each month is from 70 F, in either direction (abs = absolute value,
    # so 5 degrees too hot counts the same as 5 degrees too cold)
    df["temp_distance"] = (df["avg_temp_f"] - COMFORT_F).abs()

    # Months have different lengths (Feb has 28-29 days, others 30-31), so a monthly total
    # makes short months look calmer. Convert to incidents per day for scoring.
    # days_in_month = average length of that month over 2022-2024
    # (calendar.monthrange(year, month)[1] = number of days; Feb = 28.33 because 2024 is a leap year)
    df["days_in_month"] = df["month"].apply(
        lambda m: sum(calendar.monthrange(y, int(m))[1] for y in (2022, 2023, 2024)) / 3)
    df["incidents_per_day"] = df["avg_incidents"] / df["days_in_month"]

    # The score: both parts scaled to 0-1, then weighted 70/30. LOWER score = BETTER month.
    df["score"] = (W_TEMP * minmax(df["temp_distance"])
                   + W_INC * minmax(df["incidents_per_day"]))

    # Sort best (lowest score) first and number the ranks 1-12
    df = df.sort_values("score").reset_index(drop=True)
    df["rank"] = df.index + 1

    # Add readable month names (month 1 -> "Jan", list index 0)
    df["month_name"] = df["month"].apply(lambda m: MONTH_NAMES[int(m) - 1])

    # Columns to keep, in order; avg_incidents is the monthly total the brief requires
    cols = ["rank", "month", "month_name", "avg_temp_f", "temp_distance",
            "avg_incidents", "incidents_per_day", "score"]
    return df[cols].round(2)


# Runs only when the file is started directly (python t6.py), not when imported by Task 5
if __name__ == "__main__":
    table = best_months()
    table.to_csv("t6_best_months.csv", index=False)       # the required output file
    print(table.to_string(index=False))                    # show the full ranking
    print("\nRecommended months:", ", ".join(table["month_name"].head(3)))   # the top three
