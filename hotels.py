import requests
import json
from pathlib import Path
from datetime import date, timedelta
from math import radians, sin, cos, sqrt, atan2
import csv

URL = "https://data.xotelo.com/api"
NY_PRECINCT_URL = "https://data.cityofnewyork.us/resource/y76i-bdw7.json"

PRECINCTS_TO_NEIGHBORHOODS = {
    # Manhattan
    1: "Battery Park, Tribeca",
    5: "Lower East Side, Chinatown",
    6: "Greenwich Village, Soho",
    7: "Lower East Side, Chinatown",
    9: "Lower East Side, Chinatown",
    10: "Chelsea, Clinton",
    13: "Stuyvesant Town, Turtle Bay",
    14: "Midtown Business District",
    17: "Stuyvesant Town, Turtle Bay",
    18: "Chelsea, Clinton",
    19: "Upper East Side",
    20: "West Side, Upper West Side",
    22: "Central Park",
    23: "East Harlem",
    24: "West Side, Upper West Side",
    25: "East Harlem",
    26: "Manhattanville, Hamilton Heights",
    28: "Central Harlem",
    30: "Manhattanville, Hamilton Heights",
    32: "Central Harlem",
    33: "Washington Heights, Inwood",
    34: "Washington Heights, Inwood",
    # The Bronx
    40: "Melrose, Mott Haven, Port Morris",
    41: "Hunts Point, Longwood",
    42: "Morrisania, Crotona Park East",
    43: "Soundview, Parkchester",
    44: "Highbridge, Concourse Village",
    45: "Throgs Neck, Co-op City, Pelham Bay",
    46: "University Heights, Fordham, Mt. Hope",
    47: "Wakefield, Williamsbridge",
    48: "East Tremont, Belmont",
    49: "Pelham Parkway, Morris Park, Laconia",
    50: "Riverdale, Kingsbridge, Marble Hill",
    52: "Bedford Park, Norwood, Fordham",
    # Brooklyn
    60: "Coney Island, Brighton Beach",
    61: "Sheepshead Bay, Gerritsen Beach",
    62: "Bensonhurst, Bath Beach",
    63: "Canarsie, Flatlands",
    66: "Borough Park, Ocean Parkway",
    67: "East Flatbush, Rugby, Farragut",
    68: "Bay Ridge, Dyker Heights",
    69: "Canarsie, Flatlands",
    70: "Flatbush, Midwood",
    71: "Crown Heights South, Wingate",
    72: "Sunset Park, Windsor Terrace",
    73: "Brownsville, Ocean Hill",
    75: "East New York, Starrett City",
    76: "Park Slope, Carroll Gardens",
    77: "Crown Heights North",
    78: "Park Slope, Carroll Gardens",
    79: "Bedford Stuyvesant",
    81: "Bedford Stuyvesant",
    83: "Bushwick",
    84: "Brooklyn Heights, Fort Greene",
}


def load_precincts():

    if Path("cache/precincts.json").exists():
        with open("cache/precincts.json", "r") as f:
            return json.load(f)

    resp = requests.get(NY_PRECINCT_URL).json()

    with open("cache/precincts.json", "w") as f:
        json.dump(resp, f, indent=2)

    return resp


PRECINCTS = load_precincts()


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


def haversine_distance(coord1, coord2):
    R = 6371.0  # Radius of the Earth in kilometers
    lon1, lat1 = radians(coord1[0]), radians(coord1[1])
    lon2, lat2 = radians(coord2[0]), radians(coord2[1])

    dlon = lon2 - lon1
    dlat = lat2 - lat1

    a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    c = 2 * atan2(sqrt(a), sqrt(1 - a))

    distance = R * c
    return distance


def point_inside_polygon(point, polygon):
    x, y = point[0], point[1]
    inside = False

    px, py = polygon[-1][0], polygon[-1][1]

    for i in range(len(polygon)):
        px1, py1 = polygon[i][0], polygon[i][1]

        if (py > y) != (py1 > y):
            ix = px + (y - py) * (px1 - px) / (py1 - py)

            if x < ix:
                inside = not inside

        px, py = px1, py1

    return inside


def coords_neighborhood(coords):
    for precinct in PRECINCTS:
        polygons = precinct["the_geom"]["coordinates"]

        for polygon in polygons:

            in_exterior_ring = point_inside_polygon(coords, polygon[0])

            for interior_ring in polygon[1:]:
                if point_inside_polygon(coords, interior_ring):
                    in_exterior_ring = False
                    break

            if in_exterior_ring:
                return PRECINCTS_TO_NEIGHBORHOODS[int(precinct["precinct"])]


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

        hotel_search.append(
            {
                "key": hotel["key"],
                "name": hotel["name"],
                "cheapest_rate": min_rate,
                "total_price": (num_nights * min_rate_price),
                "coords": (hotel["geo"]["longitude"], hotel["geo"]["latitude"]),
                "rates": rates,
                "neighborhood": coords_neighborhood(
                    (hotel["geo"]["longitude"], hotel["geo"]["latitude"])
                ),
            }
        )

    return hotel_search


def nearby_hotels(hotels, hotel, radius_km):
    nearby = []
    hotel_coords = hotel["coords"]

    for nearby_hotel in filter(lambda h: h["key"] != hotel["key"], hotels):

        nearby_hotel_coords = nearby_hotel["coords"]

        distance = haversine_distance(hotel_coords, nearby_hotel_coords)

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

    nearby = nearby_hotels(hotel_search, hotel_search[0], 2) + nearby_hotels(
        hotel_search, hotel_search[1], 2
    )

    csv_write_hotels(
        "t4_nearby.csv",
        nearby,
        f"Nearby hotels for #{hotel_search[0]["name"]} and #{hotel_search[1]["name"]}",
    )
