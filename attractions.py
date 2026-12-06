import requests
import json
from pathlib import Path
from datetime import date, timedelta
from math import radians, sin, cos, sqrt, atan2
from hotels import nearby_hotels, hotel_search
from geography import coords_precinct_neighborhood
from summarize import buildOutlook
import csv
from collections import defaultdict
import statistics
from summarize import buildOutlook
from geography import precinct_to_neighborhood

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

ATTRACTIONS_QUERY = """
[out:json][timeout:60];
area(id:3600175905)->.nyc;
(
    nwr["tourism"="attraction"](area.nyc);
    nwr["tourism"="museum"](area.nyc);
    nwr["tourism"="viewpoint"](area.nyc);
    nwr["historic"](area.nyc);
    nwr["leisure"="park"](area.nyc);
);
out center;
"""

HEADERS = {
    "User-Agent": "NYC-Attractions-Research/1.0 UTDallas",
    "Accept": "application/json",
}


def load_attractions():
    if Path("cache/attractions.json").exists():
        with open("cache/attractions.json", "r") as f:
            return json.load(f)

    resp = requests.post(
        OVERPASS_URL, data={"data": ATTRACTIONS_QUERY}, headers=HEADERS
    )
    print(resp)
    resp = resp.json()

    with open("cache/attractions.json", "w") as f:
        json.dump(resp, f, indent=2)

    return resp


ATTRACTIONS = load_attractions()


def attraction_context(attraction, hotels, month):

    coords = (attraction["lon"], attraction["lat"])

    precinct, neighborhood = coords_precinct_neighborhood(coords)

    incident_outlook = buildOutlook("neighbourhood_month.parquet", month)

    avg_neighorhood_incidents = incident_outlook[
        incident_outlook["precinct"] == precinct
    ]["avg_incidents"].mean()

    nearby_hotels_list = nearby_hotels(hotels, coords, 1)

    context = {
        "name": attraction["tags"].get("name", "Unknown"),
        "neighborhood": neighborhood,
        "avg_neighorhood_incidents": float(avg_neighorhood_incidents),
        "nearby_hotels": nearby_hotels_list,
        "num_nearby_hotels": len(nearby_hotels_list),
        "wiki": attraction["tags"].get("wikipedia", None),
        "coords": coords,
    }

    return context


def attraction_score(context, month):
    # 33% weight for avg_neighorhood_incidents, 33% weight for nearby_hotels, 34% weight for has_wiki
    incident_outlook = buildOutlook("neighbourhood_month.parquet", month)
    max_incidents = incident_outlook["avg_incidents"].max()

    incident_score = 1 - (context["avg_neighorhood_incidents"] / max_incidents)
    has_wiki_score = 1 if context["wiki"] else 0
    hotel_score = (
        len(context["nearby_hotels"]) / 10
    )  # Assuming 10 is a good number of nearby hotels

    return float(
        (incident_score * 0.33) + (has_wiki_score * 0.34) + (hotel_score * 0.33)
    )


def mk_attraction(attraction, hotels, month):

    try:

        context = attraction_context(attraction, hotels, month)
        score = attraction_score(context, month)

        return {
            **context,
            "score": score,
        }

    except:
        return None


def best_neighborhoods(attractions, hotels, month, top_n=None):
    """
    Rank neighbourhoods by tourist appeal.

    For each neighbourhood we compute:
      * num_attractions      – how many attractions it contains
      * avg_incidents        – average reported incidents in the chosen month
      * num_hotels_in_budget – hotels from the search that fall in the neighbourhood
      * median_hotel_price   – median nightly rate of those hotels

    Ranking rule (composite score on a 0–1 scale):
      * 35 % attraction density  – more attractions = more to see/do
      * 35 % safety              – lower avg incidents = safer for tourists
      * 15 % hotel availability  – more hotels = more accommodation options
      * 15 % affordability       – lower median price = better value

    Each sub-score is min-max normalised so the best neighbourhood in each
    dimension scores 1.0 and the worst scores 0.0.
    """

    # 1. attractions per neighbourhood
    neigh_attractions = defaultdict(int)
    for a in attractions:
        nb = a.get("neighborhood")
        if nb and nb != "Unknown":
            neigh_attractions[nb] += 1

    # 2. hotels per neighbourhood (with nightly rate)
    neigh_hotel_prices = defaultdict(list)
    for h in hotels:
        nb = h.get("neighborhood")
        if nb and nb != "Unknown":
            rate = h.get("cheapest_rate", {}).get("rate")
            if rate is not None:
                neigh_hotel_prices[nb].append(rate)

    # 3. avg incidents per neighbourhood for the chosen month
    #    buildOutlook is precinct-level; map precinct → neighbourhood
    outlook = buildOutlook("neighbourhood_month.parquet", month)
    neigh_incidents = {}
    for _, row in outlook.iterrows():
        precinct = int(row["precinct"])
        nb = precinct_to_neighborhood(precinct)
        if nb != "Unknown":
            neigh_incidents[nb] = float(row["avg_incidents"])

    # 4. build records
    all_neighs = set(neigh_attractions.keys()) | set(neigh_hotel_prices.keys())
    records = []
    for nb in sorted(all_neighs):
        num_attr = neigh_attractions.get(nb, 0)
        prices = neigh_hotel_prices.get(nb, [])
        num_hotels = len(prices)
        median_price = statistics.median(prices) if prices else None
        avg_inc = neigh_incidents.get(nb, 0.0)

        records.append(
            {
                "neighborhood": nb,
                "num_attractions": num_attr,
                "avg_incidents": avg_inc,
                "num_hotels_in_budget": num_hotels,
                "median_hotel_price": median_price,
            }
        )

    if not records:
        return []

    # 5. normalise and score
    max_attr = max(r["num_attractions"] for r in records) or 1.0
    max_inc = max(r["avg_incidents"] for r in records) or 1.0
    max_hotels = max(r["num_hotels_in_budget"] for r in records) or 1.0

    priced_records = [r for r in records if r["median_hotel_price"] is not None]
    if priced_records:
        max_price = max(r["median_hotel_price"] for r in priced_records)
        min_price = min(r["median_hotel_price"] for r in priced_records)
        price_span = max_price - min_price if max_price != min_price else 1.0
    else:
        max_price = min_price = price_span = 1.0

    for r in records:
        attr_score = r["num_attractions"] / max_attr
        safety_score = 1.0 - (r["avg_incidents"] / max_inc)
        hotel_score = r["num_hotels_in_budget"] / max_hotels

        if r["median_hotel_price"] is not None:
            price_score = (max_price - r["median_hotel_price"]) / price_span
        else:
            price_score = 0.0

        r["score"] = round(
            attr_score * 0.35
            + safety_score * 0.35
            + hotel_score * 0.15
            + price_score * 0.15,
            4,
        )

    # 6. rank and return top N
    records.sort(key=lambda x: x["score"], reverse=True)
    for i, r in enumerate(records, start=1):
        r["rank"] = i

    if top_n:
        return records[:top_n]
    return records


if __name__ == "__main__":
    hotels = hotel_search(date(2026, 12, 15), 3, 2, 1000)
    attractions = [
        a
        for attraction in ATTRACTIONS["elements"]
        if (a := mk_attraction(attraction, hotels, 7)) is not None
    ]

    ranked_attractions = sorted(attractions, key=lambda x: x["score"], reverse=True)

    with open("t8_attractions_july.csv", "w") as f:
        f.write("# Ranked attractions in NYC for July 2026\n")
        csv_writer = csv.DictWriter(
            f,
            fieldnames=[
                "name",
                "score",
                "neighborhood",
                "avg_neighorhood_incidents",
                "wiki",
                "num_nearby_hotels",
                "nearby_hotels",
                "coords",
            ],
        )
        csv_writer.writeheader()
        csv_writer.writerows(ranked_attractions)

    top_neighborhoods = best_neighborhoods(ranked_attractions, hotels, 7)

    with open("t8_neighborhoods_july.csv", "w") as f:
        f.write("# Top neighbourhoods in NYC for July 2026\n")
        csv_writer = csv.DictWriter(
            f,
            fieldnames=[
                "rank",
                "neighborhood",
                "score",
                "num_attractions",
                "avg_incidents",
                "num_hotels_in_budget",
                "median_hotel_price",
            ],
        )
        csv_writer.writeheader()
        csv_writer.writerows(top_neighborhoods)
