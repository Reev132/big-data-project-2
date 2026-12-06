import requests
import json
from pathlib import Path
from datetime import date, timedelta
from math import radians, sin, cos, sqrt, atan2
import csv
from geography import haversine_distance, coords_precinct_neighborhood

URL = "https://data.xotelo.com/api"


def get_json_with_cache(url, path):

    if Path(f"cache/{path}").exists():

        with open(f"cache/{path}", "r") as f:
            return json.load(f)

    resp = requests.get(url).json()

    if resp["error"]:
        raise ValueError(f"Error fetching data from {url}: {resp['error']}")

    result = resp["result"]

    with open(f"cache/{path}", "w") as f:
        json.dump(result, f, indent=2)

    return result


def get_hotel_list(location_key):
    url = f"{URL}/list?location_key={location_key}"
    return get_json_with_cache(url, f"list_{location_key}.json")


HOTELS = get_hotel_list("g60763")["list"]


def get_hotel_rate(hotel_key, chk_in, chk_out, adults=1):

    url = f"{URL}/rates?hotel_key={hotel_key}&chk_in={chk_in}&chk_out={chk_out}&adults={adults}"

    return get_json_with_cache(url, f"rates_{hotel_key}_{chk_in}_{chk_out}.json")


def hotel_search(check_in_date, num_nights, num_guests, nightly_budget):

    hotel_search = []

    for hotel in HOTELS:

        rates = get_hotel_rate(
            hotel["key"],
            check_in_date,
            check_in_date + timedelta(days=num_nights),
            adults=num_guests,
        )["rates"]

        min_rate = min(rates, key=lambda x: x["rate"]) if rates else None

        min_rate_price = min_rate["rate"] if min_rate else float("inf")

        if min_rate_price > nightly_budget:
            continue

        lon, lat = hotel["geo"]["longitude"], hotel["geo"]["latitude"]
        precinct, neighborhood = coords_precinct_neighborhood((lon, lat))

        hotel_search.append(
            {
                "key": hotel["key"],
                "name": hotel["name"],
                "cheapest_rate": min_rate,
                "total_price": (num_nights * min_rate_price),
                "coords": (lon, lat),
                "rates": rates,
                "precinct": precinct,
                "neighborhood": neighborhood,
            }
        )

    return hotel_search


def nearby_hotels(hotels, coords, radius_km):
    nearby = []

    for nearby_hotel in filter(lambda h: h["coords"] != coords, hotels):

        nearby_hotel_coords = nearby_hotel["coords"]

        distance = haversine_distance(coords, nearby_hotel_coords)

        if distance <= radius_km:
            nearby.append(nearby_hotel)

    return nearby


def csv_write_hotels(filename, hotels, comment):
    with open(filename, "w") as f:
        f.write(f"#{comment}\n")

        writer = csv.DictWriter(
            f,
            fieldnames=[
                "key",
                "name",
                "cheapest_rate",
                "total_price",
                "coords",
                "rates",
                "neighborhood",
            ],
        )
        writer.writeheader()
        writer.writerows(hotels)


if __name__ == "__main__":
    hotels_resp = get_hotel_list("g60763")

    hotels = hotels_resp["list"]
    hotel_search = hotel_search(date(2026, 12, 15), 3, 2, 1000)

    csv_write_hotels(
        "t4_hotels.csv",
        hotel_search,
        "Hotel search for 2026-12-15 for 3 nights for 2 adults with a budget of $200",
    )

    nearby = nearby_hotels(hotel_search, hotel_search[0]["coords"], 2) + nearby_hotels(
        hotel_search, hotel_search[1]["coords"], 2
    )

    csv_write_hotels(
        "t4_nearby.csv",
        nearby,
        f"Nearby hotels for #{hotel_search[0]["name"]} and #{hotel_search[1]["name"]}",
    )
