from datetime import datetime 
from requests import Session 
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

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
    total=3,
    backoff_factor=0.1
)

httpSession.mount('https://', HTTPAdapter(max_retries=retries))

PAGE_SIZE = 1000

DATE_COLUMN = "CMPLNT_FR_DT"
START_INCLUSIVE = datetime(2022, 1, 1)
END_EXCLUSIVE = datetime(2025, 1, 1)

def fetchComplaintDataHistoricPage(nextRow):
    """ 
    Does a fetch via GET for a single NYPD Complaint data page with limit (API docs said 1000 is ceiling of limit) + nextRow after reading nextRow - 1 entries + order automatically via id + where for dates between Jan 2022 to December 2024

    Exponential backoff up to three here if we get Too Many Requests of an HTTP 5XX Server Errors (could be transient failures?)
    """
    whereString = ( 
        f"{DATE_COLUMN} >= '{START_INCLUSIVE.isoformat()}' "
        f"AND {DATE_COLUMN} < '{END_EXCLUSIVE.isoformat()}' "
    )

    params = {"$limit": PAGE_SIZE, "$offset": nextRow, "$order": ":id"}

    for attempt in range(3):
        response = httpSession.get(URL, params=params, timeout=30)

        if response.status_code == 200:
            return response.json() 
        
        elif response.status_code in (429, 500, 502, 503, 504):
            time.sleep(2 ** attempt)
            continue 
        
        else:
            response.raise_for_status()
    
    raise RuntimeError(f"Failed at next row count: {nextRow}")


def fetchAllComplaintDataHistoricPage():
    """ 
    Fetches all complaint data historic pages until empty/short page comes back.
    """

    complaintDataHistoricAll = []
    nextRow = 0 

    while True:
        complaintDataHistoricPage = fetchComplaintDataHistoricPage(nextRow)
        complaintDataHistoricAll.extend(complaintDataHistoricPage)

        print(f"On row: {nextRow}")

        if len(complaintDataHistoricPage) < PAGE_SIZE:
            break
        
        nextRow += PAGE_SIZE
    
    return complaintDataHistoricPage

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


def toParquet(rows, path="complaints.parquet", columns=None):
    """ 
    List of JSON row dicts and writes them to Parquet file 

    If columns aren't supplied, then we build from every key that appears in row
    """

    if columns is None: 
        columns = list(dict.fromkeys(k for rows in rows for k in row))
    
    table = rowsToTable(rows, columns)
    pq.write_table(table, path)

    return path