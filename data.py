from datetime import datetime 
from requests import Session 
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
from tqdm import tqdm 

import json 
import os
import pyarrow as pa
import pyarrow.parquet as pq
import time 

APP_TOKEN = os.getenv("NYC_OPEN_DATA_APP_TOKEN")

if not APP_TOKEN:
    raise ValueError("NYC_OPEN_DATA_APP_TOKEN is not set")

URL = "https://data.cityofnewyork.us/resource/qgea-i56i.json"

httpSession = Session()
httpSession.headers.update({"X-App-Token": APP_TOKEN})

retries = Retry(
    total=6,
    backoff_factor=2,
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=("GET",),
)

httpSession.mount('https://', HTTPAdapter(max_retries=retries))

PAGE_SIZE = 50000

DATE_COLUMN = "cmplnt_fr_dt"
START_INCLUSIVE = datetime(2022, 1, 1)
END_EXCLUSIVE = datetime(2025, 1, 1)

def fetchComplaintDataHistoricPage(lastId):
    """ 
    Does a fetch via GET for a single NYPD Complaint data page with limit (API docs said 1000 is default ceiling of limit) + the last id fetched + where string to filter via dates between January 2022 to December 2024
    """

    whereString = ( 
        f"{DATE_COLUMN} >= '{START_INCLUSIVE.isoformat()}' "
        f"AND {DATE_COLUMN} < '{END_EXCLUSIVE.isoformat()}' "
    )

    if lastId is not None:
        whereString += f" AND cmplnt_num > '{lastId}'"

    params = {"$where": whereString, "$limit": PAGE_SIZE, "$order": "cmplnt_num"}

    response = httpSession.get(URL, params=params, timeout=90)
    response.raise_for_status()
    return response.json()


def clean(value):
    """ 
    Cleanup for JSON to be either a string or none (parquet pre-processing)
    """
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return str(value)


def rowsToTable(rows, columns, schema):
    """ 
    Takes in cleaned up JSON rows and column into a PyArrow Table object needed to make Parquet file
    """
    
    cleaned = [{c: clean(row.get(c)) for c in columns} for row in rows]
    return pa.Table.from_pylist(cleaned, schema=schema)


def getColumns():
    """
    Field names from the dataset's metadata
    """
    httpRequestColumns = httpSession.get(
        "https://data.cityofnewyork.us/api/views/qgea-i56i/columns.json", timeout=60
    )
    httpRequestColumns.raise_for_status()
    return [c["fieldName"] for c in httpRequestColumns.json() if not c["fieldName"].startswith(":")]

def getExpectedCount():
    httpRequestCount = httpSession.get(URL, params={
        "$select": "count(*)",
        "$where": f"{DATE_COLUMN} >= '{START_INCLUSIVE.isoformat()}' "
                  f"AND {DATE_COLUMN} < '{END_EXCLUSIVE.isoformat()}'",
    }, timeout=120)
    httpRequestCount.raise_for_status()
    return int(httpRequestCount.json()[0]["count"])


def downloadAsParquet(path="complaints.parquet"):
    columns = getColumns()
    schema = pa.schema([(c, pa.string()) for c in columns])
    expected = getExpectedCount()
    lastId, total = None, 0

    with pq.ParquetWriter(path, schema) as writer, tqdm(total=expected, unit="rows", unit_scale=True) as bar:
        while True:
            page = fetchComplaintDataHistoricPage(lastId)

            if page:
                writer.write_table(rowsToTable(page, columns, schema))
                lastId = page[-1]["cmplnt_num"]
            
            total += len(page)
            bar.update(len(page))

            if len(page) < PAGE_SIZE:
                break 
    
    if total != expected:
        raise RuntimeError(f"Row count mismatch: expected {expected}, got {total}")

    print(f"expected {expected}, downloaded {total}")
    return total