from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime 
from dotenv import load_dotenv
from pathlib import Path
from requests import Session 
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
from tqdm import tqdm 

import json 
import os
import pyarrow as pa
import pyarrow.parquet as pq
import threading
import time 

load_dotenv()

APP_TOKEN = os.getenv("NYC_OPEN_DATA_APP_TOKEN")
if not APP_TOKEN:
    raise ValueError("NYC_OPEN_DATA_APP_TOKEN is not set")

DOMAIN = "https://data.cityofnewyork.us"

_lock, _last = threading.Lock(), 0.0

def throttleRequest(): 
    """ 
    Makes any network request wait at least a second before sending it over the network (to ease on server)
    """
    global _last

    with _lock:
        wait = 1.0 - (time.time() - _last)

        if wait > 0:
            time.sleep(wait)
        
        _last = time.time()

def writeNetworkResponseRetrievalInfo(ds, path="retrieved_at.json"):
    """ 
    For caching purposes and as fetching this data set takes a LONG time, it is best
    for us to speed up resource fetch and only do it if required.
    """

    dataChangedRequest = httpSession.head(ds.url, params={"$limit": 1}, timeout=30)
    dataChangedRequest.raise_for_status()

    retrievalInformation = { 
        "dataset": ds.dataset_id,
        "retrieved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source_last_modified": dataChangedRequest.headers.get("Last-Modified"),
        "etag": dataChangedRequest.headers.get("ETag")
    }

    with open(path, "w") as jsonF:
        json.dump(retrievalInformation, jsonF, indent=4)

@dataclass(frozen=True)
class Dataset: 
    """ 
    Since we're going to be using another dataset, figured I'd make this configurable
    in the sense that we're able to use one dataset and the other without hardcoding 
    anything.
    """
    dataset_id: str
    name: str
    date_column: str
    start: datetime
    end: datetime
    order: str = ":id"
    page_size: int = 10_000

    @property
    def url(self):
        return f"{DOMAIN}/resource/{self.dataset_id}.json"

    @property
    def columns_url(self):
        return f"{DOMAIN}/api/views/{self.dataset_id}/columns.json"

    @property
    def outDirectory(self):
        d = Path("raw") / self.name
        d.mkdir(parents=True, exist_ok=True)
        return d

    def whereClause(self, start, end):
        return (
            f"{self.date_column} >= '{start.isoformat()}' "
            f"AND {self.date_column} < '{end.isoformat()}'"
        )

COMPLAINTS = Dataset(
    dataset_id="qgea-i56i",
    name="complaints",
    date_column="cmplnt_fr_dt",
    start=datetime(2022, 1, 1),
    end=datetime(2025, 1, 1),
)

httpSession = Session()
httpSession.headers.update({"X-App-Token": APP_TOKEN})

retries = Retry(
    total=6,
    backoff_factor=2,
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=("GET", "HEAD"),
)

httpSession.mount('https://', HTTPAdapter(max_retries=retries))

DATE_COLUMN = "cmplnt_fr_dt"
START_INCLUSIVE = datetime(2022, 1, 1)
END_EXCLUSIVE = datetime(2025, 1, 1)

def monthRanges(start, end):
    """
    Generate out the month ranges for data from a provided start and end date times
    """
    cur = start
    while cur < end:
        nxt = datetime(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
        yield cur, min(nxt, end)
        cur = nxt


def fetchMonth(ds, start, end, bar, columns, schema):
    """ 
    Download one month, paging with $limit/$offset, and write it straight to its own
    Parquet file. 
    
    Returns only the row count, so no rows pile up in memory.
    """
    
    path = ds.outDirectory / f"{start:%Y-%m}.parquet"

    if path.exists():
        n = pq.ParquetFile(path).metadata.num_rows
        bar.update(n)
        return start, n

    where = ds.whereClause(start, end)
    tmp = path.with_suffix(".tmp")
    offset, n = 0, 0

    with pq.ParquetWriter(tmp, schema) as writer:
        while True:
            params = {
                "$where": where,
                "$order": ds.order,
                "$limit": ds.page_size,
                "$offset": offset,
            }

            throttleRequest()
            response = httpSession.get(ds.url, params=params, timeout=90)
            response.raise_for_status()
            page = response.json()

            if page:
                writer.write_table(rowsToTable(page, columns, schema))
            
            n += len(page)
            bar.update(len(page))

            if len(page) < ds.page_size:
                break
            
            offset += ds.page_size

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


def getColumns(ds):
    throttleRequest()
    colRequest = httpSession.get(ds.columns_url, timeout=60)
    colRequest.raise_for_status()
    return [c["fieldName"] for c in colRequest.json() if not c["fieldName"].startswith(":")]


def getExpectedCount(ds):
    throttleRequest()
    countRequest = httpSession.get(ds.url, params={
        "$select": "count(*)",
        "$where": ds.whereClause(ds.start, ds.end),
    }, timeout=120)
    countRequest.raise_for_status()
    return int(countRequest.json()[0]["count"])


def downloadDataset(ds, max_worker_threads):
    columns = getColumns(ds)
    schema = pa.schema([(c, pa.string()) for c in columns])
    expected = getExpectedCount(ds)
    total = 0

    with tqdm(total=expected, unit="rows", unit_scale=True) as bar, ThreadPoolExecutor(max_workers=max_worker_threads) as pool:
        futures = [
            pool.submit(fetchMonth, ds, s, e, bar, columns, schema)
            for s, e in monthRanges(ds.start, ds.end)
        ]

        for future in as_completed(futures):
            start, n = future.result()
            total += n
            tqdm.write(f"{ds.name} {start:%Y-%m}: {n} rows")

    print(f"{ds.name}: expected {expected}, downloaded {total}")

    if total != expected:
        raise RuntimeError(f"{ds.name} row count mismatch: expected {expected}, got {total}")
    
    writeNetworkResponseRetrievalInfo(ds)
    return total

def ensureDatasetIsNotStale(ds, path="retrieved_at.json"):
    """
    Check to ensure that network does not need to re-fetch data if we data did not change 
    from upstream
    """

    if not os.path.exists(path):
        print(f"{ds.name} did not have retrieval information saved")
        return 
    
    with open(path) as retrievalJson:
        saved = json.load(retrievalJson)
    
    try:
        dataChangedRequest = httpSession.head(ds.url, params={"$limit": 1}, timeout=30)
        dataChangedRequest.raise_for_status()
    except Exception as e: 
        print(f"{ds.name} failed to check source data changed because of {type(e).__name__}")
        return
    
    current = dataChangedRequest.headers.get("Last-Modified")

    if current != saved.get("source_last_modified"):
        print(f"{ds.name} data changed where instead of {saved.get("source_last_modified")}, it is now {current}")
    

def ensureDatasetAvailable(ds, threads=2):
    expected_files = {f"{s:%Y-%m}.parquet" for s, _ in monthRanges(ds.start, ds.end)}
    existing = {p.name for p in ds.outDirectory.glob("*.parquet")}
    
    if expected_files <= existing:
        print(f"{ds.name}: raw data found, skipping download.")
        ensureDatasetIsNotStale(ds)
        return
    
    downloadDataset(ds, threads)
    writeNetworkResponseRetrievalInfo(ds)