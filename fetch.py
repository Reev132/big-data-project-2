from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime 
from pathlib import Path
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

DATE_COLUMN = "cmplnt_fr_dt"
START_INCLUSIVE = datetime(2022, 1, 1)
END_EXCLUSIVE = datetime(2025, 1, 1)

OUT_DIR = Path("raw_complaints")
OUT_DIR.mkdir(exist_ok=True)

def monthRanges():
    """
    Generate out the month ranges for data from January 2022 to December 2024
    """
    for year in (2022, 2023, 2024):
        for month in range(1, 13):
            start = datetime(year, month, 1)
            end = datetime(year + (month == 12), month % 12 + 1, 1)
            yield start, end


def fetchMonth(start, end, bar, columns, schema, page_size):
    """ 
    Download one month, paging with $limit/$offset, and write it straight to its own
    Parquet file. 
    
    Returns only the row count, so no rows pile up in memory.
    """
    
    path = OUT_DIR / f"{start:%Y-%m}.parquet"

    if path.exists():
        n = pq.ParquetFile(path).metadata.num_rows
        bar.update(n)
        return start, n

    whereString = ( 
        f"{DATE_COLUMN} >= '{start.isoformat()}' "
        f"AND {DATE_COLUMN} < '{end.isoformat()}' "
    )

    tmp = path.with_suffix(".tmp")
    offset, n = 0, 0

    with pq.ParquetWriter(tmp, schema) as writer:
        while True:
            params = {"$where": whereString, "$order": ":id", "$limit": page_size, "$offset": offset}
            response = httpSession.get(URL, params=params, timeout=90)
            response.raise_for_status()
            page = response.json()

            if page:
                writer.write_table(rowsToTable(page, columns, schema))
            
            n += len(page)
            bar.update(len(page))

            if len(page) < page_size:
                break
            
            offset += page_size

    os.replace(tmp, path)
    return start, n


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
    Takes in cleaned up JSON rows and column into a PyArrow Table object
    """
    
    arrays = [
        pa.array([clean(r.get(c)) for r in rows], type=pa.string())
        for c in columns
    ]

    return pa.Table.from_arrays(arrays, schema=schema)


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


def downloadIncidentReports(max_worker_threads=2, max_page_size=10000):
    columns = getColumns()
    schema = pa.schema([(c, pa.string()) for c in columns])
    expected = getExpectedCount()
    total, perMonth = 0, {}

    with tqdm(total=expected, unit="rows", unit_scale=True) as bar, ThreadPoolExecutor(max_workers=max_worker_threads) as pool:
        futures = [pool.submit(fetchMonth, s, e, bar, columns, schema, max_page_size) for s, e in monthRanges()]

        for future in as_completed(futures):
            start, n = future.result()
            perMonth[f"{start:%Y-%m}"] = n
            total += n
            tqdm.write(f"{start:%Y-%m}: {n} rows")

    print(f"expected {expected}, downloaded {total}")
    if total != expected:
        raise RuntimeError(f"Row count mismatch: expected {expected}, got {total}")
    return total

def ensureIncidentReportsAvailable():
    if len(list(OUT_DIR.glob("*.parquet"))) == 36:
        print("Raw data found, skipping download.")
        return
    downloadIncidentReports()