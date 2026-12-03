import requests
import json
from pathlib import Path
from datetime import date, timedelta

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


def get_hotel_rate(hotel_key, chk_in, chk_out, adults=1):

    url = f"{URL}/rates?hotel_key={hotel_key}&chk_in={chk_in}&chk_out={chk_out}&adults={adults}"

    return get_json_with_cache(url, f"rates_{hotel_key}_{chk_in}_{chk_out}.json")


def hotel_search(hotels, check_in_date, num_nights, num_guests, nightly_budget):

    hotel_search = []

    for hotel in hotels:

        rates = get_hotel_rate(
            hotel["key"],
            check_in_date,
            check_in_date + timedelta(days=num_nights),
            adults=num_guests,
        )["rates"]

        min_rate = min(rates, key=lambda x: x["rate"]) if rates else None
        min_rate_price = min_rate["rate"] if min_rate else float("inf")

        hotel_search.append(
            {
                "key": hotel["key"],
                "name": hotel["name"],
                "cheapest_rate": min_rate if min_rate_price < nightly_budget else None,
                "total_price": (
                    num_nights * min_rate_price
                    if min_rate_price < nightly_budget
                    else None
                ),
                "rates": rates,
            }
        )

    return hotel_search


def alternative_hotels():
    pass


if __name__ == "__main__":
    hotels_resp = get_hotel_list("g60763")

    hotels = hotels_resp["list"]
    print(hotel_search(hotels, date(2026, 12, 15), 3, 2, 200))
