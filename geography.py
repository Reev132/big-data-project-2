import requests
import json
from pathlib import Path
from datetime import date, timedelta
from math import radians, sin, cos, sqrt, atan2
import csv

NY_PRECINCT_URL = "https://data.cityofnewyork.us/resource/y76i-bdw7.json"


def load_precincts():
    if Path("cache/precincts.json").exists():
        with open("cache/precincts.json", "r") as f:
            return json.load(f)

    resp = requests.get(NY_PRECINCT_URL).json()

    with open("cache/precincts.json", "w") as f:
        json.dump(resp, f, indent=2)

    return resp


PRECINCTS = load_precincts()

PRECINCTS_TO_NEIGHBORHOODS = {
    1: "Financial District",
    5: "Chinatown/SoHo",
    6: "West Village",
    7: "Lower East Side",
    9: "East Village",
    10: "Chelsea",
    13: "Gramercy",
    14: "Midtown South",
    17: "Midtown E./Murray Hill",
    18: "Midtown North",
    19: "Upper East Side",
    20: "Lincoln Square",
    22: "Central Park",
    23: "East Harlem",
    24: "West Harlem",
    25: "East Harlem N.",
    26: "Morningside Heights",
    28: "Harlem",
    30: "Washington Heights",
    32: "Inwood",
    33: "Washington Heights N.",
    34: "Inwood N.",
    40: "South Bronx",
    41: "Mott Haven",
    42: "Morrisania",
    43: "Melrose",
    44: "Concourse",
    45: "Fordham",
    46: "Morris Heights",
    47: "Tremont",
    48: "Belmont",
    49: "Fordham Rd",
    50: "Riverdale",
    52: "Marble Hill",
    60: "Bath Beach",
    61: "Sheepshead Bay",
    62: "Bath Beach W.",
    63: "Brighton Beach",
    66: "Bensonhurst",
    67: "Flatbush",
    68: "Bay Ridge",
    69: "Flatbush S.",
    70: "Flatbush N.",
    71: "Crown Heights",
    72: "Sunset Park",
    73: "Brownsville",
    75: "East New York",
    76: "Red Hook",
    77: "Crown Heights N.",
    78: "Park Slope",
    79: "Bushwick N.",
    81: "Bushwick S.",
    83: "Bedford-Stuyvesant",
    84: "Downtown Brooklyn",
    88: "Williamsburg",
    90: "Greenpoint",
    94: "Williamsburg S.",
    100: "Rockaway",
    101: "Far Rockaway",
    102: "Ozone Park",
    103: "Jamaica",
    104: "Middle Village",
    105: "Springfield Gardens",
    106: "Howard Beach",
    107: "Jamaica N.",
    108: "Flushing S.",
    109: "Flushing",
    110: "Elmhurst",
    111: "Bayside",
    112: "Forest Hills",
    113: "Jamaica S.",
    114: "Astoria",
    115: "Jackson Heights",
    120: "St. George",
    121: "Tottenville",
    122: "Grasmere",
    123: "Port Richmond",
}


def precinct_to_neighborhood(precinct_number):
    if precinct_number in PRECINCTS_TO_NEIGHBORHOODS:
        return PRECINCTS_TO_NEIGHBORHOODS[precinct_number]
    else:
        return "Unknown"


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


def coords_precinct_neighborhood(coords):

    for precinct in PRECINCTS:
        polygons = precinct["the_geom"]["coordinates"]

        for polygon in polygons:

            in_exterior_ring = point_inside_polygon(coords, polygon[0])

            for interior_ring in polygon[1:]:
                if point_inside_polygon(coords, interior_ring):
                    in_exterior_ring = False
                    break

            precinct_number = int(precinct["precinct"])

            if in_exterior_ring:
                return precinct_number, precinct_to_neighborhood(precinct_number)

    return None, None
