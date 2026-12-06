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
import time 

load_dotenv()

APP_TOKEN = os.getenv("NYC_OPEN_DATA_APP_TOKEN")
if not APP_TOKEN:
    raise ValueError("NYC_OPEN_DATA_APP_TOKEN is not set")

DOMAIN = "https://data.cityofnewyork.us"

def saveRetrievalInfo(ds, path="retrieved_at.json"):
    dataChangedRequest = httpSession.head(ds.url, params={"$limit": 1}, timeout=30)
    dataChangedRequest.raise_for_status()

    retrievalInformation = { 
        "dataset": ds.datasetId,
        "retrieved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source_last_modified": dataChangedRequest.headers.get("Last-Modified"),
        "etag": dataChangedRequest.headers.get("ETag")
    }

    with open(path, "w") as jsonF:
        json.dump(retrievalInformation, jsonF, indent=4)


@dataclass(frozen=True)
class Dataset: 
    """ 
    Helps retain dataset-specific settings together so that we're not writing more code 
    for each dataset we might want to download
    """
    datasetId: str
    name: str
    dateColumn: str
    start: datetime
    end: datetime
    order: str = ":id"
    pageSize: int = 10_000

    @property
    def url(self):
        return f"{DOMAIN}/resource/{self.datasetId}.json"

    @property
    def columnsUrl(self):
        return f"{DOMAIN}/api/views/{self.datasetId}/columns.json"

    @property
    def outDirectory(self):
        d = Path("raw") / self.name
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property 
    def retrievalInfoPath(self):
        return self.outDirectory / "_retrieved_at.json"
    
    def whereClause(self, start, end):
        return (
            f"{self.dateColumn} >= '{start.isoformat()}' "
            f"AND {self.dateColumn} < '{end.isoformat()}'"
        )

COMPLAINTS = Dataset(
    datasetId="qgea-i56i",
    name="complaints",
    dateColumn="cmplnt_fr_dt",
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

def monthRanges(start, end):
    currentDate = start

    while currentDate < end:
        nextDate = datetime(
            currentDate.year + (currentDate.month == 12), 
            currentDate.month % 12 + 1,
            1
        )

        yield currentDate, min(nextDate, end)
        currentDate = nextDate

def fetchMonth(ds, start, end, bar, columns, schema, force=False):    
    path = ds.outDirectory / f"{start:%Y-%m}.parquet"

    if path.exists() and not force:
        n = pq.ParquetFile(path).metadata.num_rows
        bar.update(n)
        return start, n

    where = ds.whereClause(start, end)
    tmpPath = path.with_suffix(".tmp")
    offset, n= 0, 0

    with pq.ParquetWriter(tmpPath, schema) as writer:
        while True:
            params = {
                "$where": where,
                "$order": ds.order,
                "$limit": ds.pageSize,
                "$offset": offset,
            }

            response = httpSession.get(ds.url, params=params, timeout=90)
            response.raise_for_status()
            page = response.json()

            if page:
                writer.write_table(rowsToTable(page, columns, schema))
            
            n += len(page)
            bar.update(len(page))

            if len(page) < ds.pageSize:
                break
            
            offset += ds.pageSize

    os.replace(tmpPath, path)
    return start, n

def clean(value):
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return str(value)

def rowsToTable(rows, columns, schema):    
    arrays = [
        pa.array([clean(r.get(c)) for r in rows], type=pa.string())
        for c in columns
    ]

    return pa.Table.from_arrays(arrays, schema=schema)

def getColumns(ds):
    colRequest = httpSession.get(ds.columnsUrl, timeout=60)
    colRequest.raise_for_status()
    return [c["fieldName"] for c in colRequest.json() if not c["fieldName"].startswith(":")]

def getExpectedCount(ds):
    countRequest = httpSession.get(ds.url, params={
        "$select": "count(*)",
        "$where": ds.whereClause(ds.start, ds.end),
    }, timeout=120)
    countRequest.raise_for_status()
    return int(countRequest.json()[0]["count"])

def checkIfStale(ds, path="retrieved_at.json"):
    if not os.path.exists(path):
        print(f"{ds.name}: no retrieval information found")
        return True

    with open(path) as retrievalJson:
        savedMetadata = json.load(retrievalJson)

    try:
        stalenessCheckResponse = httpSession.head(ds.url, timeout=30)
        stalenessCheckResponse.raise_for_status()
    except Exception as e:
        print(f"{ds.name}: failed to check for updates ({type(e).__name__})")
        return None

    currentLastModified = stalenessCheckResponse.headers.get("Last-Modified")
    previousLastModified = savedMetadata.get("source_last_modified")

    if currentLastModified != previousLastModified:
        print(f"{ds.name}: source data has changed")
        return True

    return False
    
def downloadDataset(ds, threads=2):
    """ 
    downloads out the NYC Socrata dataset where we check to see if we have raw data already downloaded
    to which we then check if it is stale and that downloads it fresh again or it falls through and 
    skips.

    If we are downloading, then we're parallizing the workload as from my discovery...it took a while 
    for the entire dataset to download BUT if in a docker container, you're constrained by resources
    so you can adjust worker threads to parallelize more of the downloading. 
    """

    expectedFiles = {f"{s:%Y-%m}.parquet" for s, _ in monthRanges(ds.start, ds.end)}
    existingFiles = {p.name for p in ds.outDirectory.glob("*.parquet")}
    
    needRefresh = not expectedFiles <= existingFiles

    if not needRefresh:
        stale = checkIfStale(ds, ds.retrievalInfoPath)

        if stale is None:
            print(f"{ds.name}: unable to verify freshness, skipping download.")
            return

        needRefresh = stale

        if not needRefresh:
            print(f"{ds.name}: raw data found, skipping download.")
            return

        print(f"{ds.name}: raw data is stale, downloading again.")
    
    columns = getColumns(ds)
    schema = pa.schema([(c, pa.string()) for c in columns])
    expected = getExpectedCount(ds)
    total = 0

    with tqdm(total=expected, unit="rows", unit_scale=True) as bar, ThreadPoolExecutor(max_workers=threads) as pool:
        futures = [
            pool.submit(fetchMonth, ds, start, end, bar, columns, schema, needRefresh)
            for start, end in monthRanges(ds.start, ds.end)
        ]

        for future in as_completed(futures):
            start, n = future.result()
            total += n
            tqdm.write(f"{ds.name} {start:%Y-%m}: {n} rows")

    print(f"{ds.name}: expected {expected}, downloaded {total}")

    if total != expected:
        raise RuntimeError(f"{ds.name} row count mismatch: expected {expected}, got {total}")
    
    saveRetrievalInfo(ds, ds.retrievalInfoPath)
    return total