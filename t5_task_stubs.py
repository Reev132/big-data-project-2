"""
task_stubs.py
─────────────
Stub implementations of teammate functions.
Swap each stub out for the real import once a teammate finishes their task.

HOW TO SWAP IN REAL CODE:
  1. Comment out or delete the stub function
  2. Add the real import at the top, e.g.:
       from task2 import get_monthly_outlook
  3. Make sure the function signature matches what's documented here
"""

import pandas as pd
import numpy as np

CITY = "New York City"

# ─────────────────────────────────────────────
# TASK 2 — Alen
# get_monthly_outlook(month: int) -> pd.DataFrame
#
# Returns one row per neighbourhood with columns:
#   neighbourhood, avg_incidents, city_share,
#   seasonal_ratio, persons_pct, property_pct
# ─────────────────────────────────────────────
def get_monthly_outlook(month: int) -> pd.DataFrame:
    """STUB — replace with Alen's real Task 2 function when ready."""
    neighbourhoods = [
        "Midtown", "Brooklyn Heights", "Harlem", "Flushing",
        "Bronx Park", "Staten Island", "Lower East Side",
        "Astoria", "Jamaica", "Bay Ridge"
    ]
    rng = np.random.default_rng(seed=month)
    return pd.DataFrame({
        "neighbourhood":   neighbourhoods,
        "avg_incidents":   rng.integers(20, 200, size=10).tolist(),
        "city_share":      rng.uniform(0.03, 0.15, size=10).round(3).tolist(),
        "seasonal_ratio":  rng.uniform(0.7, 1.4, size=10).round(2).tolist(),
        "persons_pct":     rng.uniform(0.1, 0.5, size=10).round(2).tolist(),
        "property_pct":    rng.uniform(0.2, 0.6, size=10).round(2).tolist(),
    })


# ─────────────────────────────────────────────
# TASK 4 — Zenna
# search_hotels(check_in, nights, guests, max_price) -> pd.DataFrame
#
# Returns one row per hotel with columns:
#   name, neighbourhood, latitude, longitude,
#   cheapest_site, price_per_night, total_price,
#   retrieved_at, from_cache
# ─────────────────────────────────────────────
def search_hotels(
    check_in: str,
    nights: int,
    guests: int,
    max_price: float
) -> pd.DataFrame:
    """STUB — replace with Zenna's real Task 4 function when ready."""
    rng = np.random.default_rng(seed=42)
    names = [
        "The Manhattan Grand", "Brooklyn Boutique Inn", "Midtown Suites",
        "Harlem Heritage Hotel", "Queens Comfort Stay", "East Village Loft",
        "Hudson Yards Hotel", "Times Square Lodge", "SoHo Studio",
        "Upper West Side Inn"
    ]
    neighbourhoods = [
        "Midtown", "Brooklyn Heights", "Midtown", "Harlem",
        "Flushing", "Lower East Side", "Midtown", "Midtown",
        "Lower East Side", "Upper West Side"
    ]
    prices = rng.uniform(80, max_price, size=10).round(2).tolist()
    lats = rng.uniform(40.65, 40.85, size=10).round(5).tolist()
    lons = rng.uniform(-74.05, -73.85, size=10).round(5).tolist()
    return pd.DataFrame({
        "name":            names,
        "neighbourhood":   neighbourhoods,
        "latitude":        lats,
        "longitude":       lons,
        "cheapest_site":   ["Booking.com"] * 10,
        "price_per_night": prices,
        "total_price":     [round(p * nights, 2) for p in prices],
        "retrieved_at":    ["2026-12-02 10:00:00"] * 10,
        "from_cache":      [False] * 10,
    })


# ─────────────────────────────────────────────
# TASK 6 — Brian  ✅ DONE — swap this stub out
#                    once Brian shares his module
# get_best_months() -> pd.DataFrame
#
# Returns one row per month (1–12) with columns:
#   month, avg_temp_f, temp_distance_from_70,
#   avg_incidents, score, rank
# ─────────────────────────────────────────────
def get_best_months() -> pd.DataFrame:
    """STUB — replace with Brian's real Task 6 function when ready."""
    months = list(range(1, 13))
    temps  = [34,37,46,57,67,76,82,80,72,61,50,38]
    incidents = [1800,1650,1750,1900,2100,2300,2500,2450,2200,2000,1850,1700]
    scores = [round(100 - abs(t - 70) * 1.5 - inc / 50, 1)
              for t, inc in zip(temps, incidents)]
    ranked = sorted(range(12), key=lambda i: scores[i], reverse=True)
    ranks  = [0] * 12
    for r, i in enumerate(ranked):
        ranks[i] = r + 1
    return pd.DataFrame({
        "month":                  months,
        "avg_temp_f":             temps,
        "temp_distance_from_70":  [abs(t - 70) for t in temps],
        "avg_incidents":          incidents,
        "score":                  scores,
        "rank":                   ranks,
    })


# ─────────────────────────────────────────────
# TASK 8 — Zenna
# get_attractions_and_neighborhoods(month) -> (attractions_df, neighborhoods_df)
#
# attractions_df columns:
#   name, type, neighbourhood, latitude, longitude,
#   has_wikipedia, avg_incidents, hotels_within_1km, cheapest_hotel_price
#
# neighborhoods_df columns:
#   neighbourhood, num_attractions, avg_incidents,
#   num_hotels_in_budget, median_hotel_price, rank
# ─────────────────────────────────────────────
def get_attractions_and_neighborhoods(month: int) -> tuple:
    """STUB — replace with Zenna's real Task 8 function when ready."""
    rng = np.random.default_rng(seed=month + 100)

    attractions = pd.DataFrame({
        "name": [
            "Metropolitan Museum of Art", "Central Park", "Brooklyn Bridge",
            "High Line", "MoMA", "One World Observatory",
            "The Bronx Zoo", "New York Aquarium", "Statue of Liberty",
            "Whitney Museum"
        ],
        "type":          ["museum","park","attraction","park","museum",
                          "viewpoint","zoo","aquarium","attraction","museum"],
        "neighbourhood": ["Upper East Side","Midtown","Brooklyn Heights",
                          "Lower East Side","Midtown","Lower Manhattan",
                          "Bronx Park","Coney Island","Lower Manhattan","Meatpacking"],
        "latitude":      [40.7794,40.7851,40.7061,40.7480,40.7614,
                          40.7127,40.8506,40.5742,40.6892,40.7396],
        "longitude":     [-73.9632,-73.9683,-73.9969,-74.0048,-73.9776,
                          -74.0134,-73.8769,-73.9762,-74.0445,-74.0089],
        "has_wikipedia": [True,True,True,True,True,True,True,True,True,True],
        "avg_incidents": rng.integers(10, 150, size=10).tolist(),
        "hotels_within_1km": rng.integers(1, 15, size=10).tolist(),
        "cheapest_hotel_price": rng.uniform(90, 220, size=10).round(2).tolist(),
    })

    neighborhoods = pd.DataFrame({
        "neighbourhood":       ["Midtown","Brooklyn Heights","Lower East Side",
                                "Upper East Side","Astoria"],
        "num_attractions":     [8, 4, 3, 5, 2],
        "avg_incidents":       rng.integers(30, 180, size=5).tolist(),
        "num_hotels_in_budget":[12, 5, 7, 6, 3],
        "median_hotel_price":  rng.uniform(100, 200, size=5).round(2).tolist(),
        "rank":                [1, 2, 3, 4, 5],
    })

    return attractions, neighborhoods
