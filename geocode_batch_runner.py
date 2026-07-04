import argparse
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
from tqdm import tqdm


GOOGLE_GEOCODING_URL = "https://maps.googleapis.com/maps/api/geocode/json"

# Safe default; increase only after confirming quota and stability.
SLEEP_SECONDS = 0.10
CHECKPOINT_EVERY_NEW_CALLS = 100
TIMEOUT_SECONDS = 20
MAX_RETRIES = 3


WORKERS = {
    "worker1": {
        "api_key_env": "GOOGLE_GEOCODING_API_KEY_1",
        "output_dir": "outputs_worker1",
        "input_files": [
            "geocoding_input_working1.xlsx",
            "geocoding_input_working3.xlsx",
            "geocoding_input_working5.xlsx",
        ],
    },
    "worker2": {
        "api_key_env": "GOOGLE_GEOCODING_API_KEY_2",
        "output_dir": "outputs_worker2",
        "input_files": [
            "geocoding_input_working2.xlsx",
            "geocoding_input_working4.xlsx",
        ],
    },
}


BUILDING_CANDIDATES = [
    "building_name",
    "building",
    "society_name",
    "society",
    "property_name",
    "name",
]

ADDRESS_CANDIDATES = [
    "address",
    "full_address",
    "location",
    "address_line",
]

PINCODE_CANDIDATES = [
    "pincode",
    "pin_code",
    "pin",
    "postal_code",
    "zipcode",
    "zip_code",
]


def clean_text(value):
    if pd.isna(value):
        return ""
    return re.sub(r"\s+", " ", str(value).strip())


def clean_pincode(value):
    if pd.isna(value):
        return ""
    text = str(value).strip()
    match = re.search(r"\d{6}", text)
    return match.group(0) if match else ""


def normalize_columns(df):
    df = df.copy()
    df.columns = (
        df.columns
        .str.strip()
        .str.lower()
        .str.replace(" ", "_", regex=False)
    )
    return df


def first_existing_column(columns, candidates):
    return next((col for col in candidates if col in columns), None)


def build_query(building_name, address, pincode):
    parts = []
    if building_name:
        parts.append(building_name)
    if address:
        parts.append(address)
    if pincode:
        parts.append(pincode)

    query = ", ".join(parts)
    if "india" not in query.lower():
        query += ", India"

    # Remove common duplicate ", India, India" issue.
    query = re.sub(r"(,\s*India)(\s*,\s*India)+$", r"\1", query, flags=re.IGNORECASE)
    query = re.sub(r"\s+", " ", query).strip(" ,")
    return query


def confidence_bucket(api_status, location_type, pincode, formatted_address, partial_match):
    if api_status != "OK":
        return "NOT_MATCHED_OR_ERROR"

    formatted_address = formatted_address or ""
    pincode_match = bool(pincode and pincode in formatted_address)

    if partial_match:
        return "MEDIUM_PARTIAL_MATCH"

    if location_type == "ROOFTOP" and pincode_match:
        return "HIGH_ROOFTOP_PINCODE_MATCH"

    if location_type == "ROOFTOP" and not pincode_match:
        return "HIGH_ROOFTOP_PINCODE_NOT_VISIBLE"

    if location_type == "APPROXIMATE" and pincode_match:
        return "LOW_APPROXIMATE_PINCODE_MATCH"

    if location_type == "APPROXIMATE" and not pincode_match:
        return "LOW_APPROXIMATE_REVIEW"

    if pincode_match:
        return "MEDIUM_PINCODE_MATCH"

    if location_type in ["GEOMETRIC_CENTER", "RANGE_INTERPOLATED"]:
        return "MEDIUM_REVIEW"

    return "LOW_REVIEW"


def load_cache(cache_path):
    cache_path = Path(cache_path)
    if not cache_path.exists():
        return {}
    with open(cache_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_cache(cache_path, cache):
    """
    Windows-safe cache save:
    writes a temp file, retries locked replace operations,
    and uses a fallback cache file instead of crashing.
    """
    cache_path = Path(cache_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_suffix(".tmp")
    last_error = None

    for attempt in range(1, 8):
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False, indent=2)

            try:
                tmp_path.replace(cache_path)
            except PermissionError:
                if cache_path.exists():
                    cache_path.unlink()
                tmp_path.replace(cache_path)

            return

        except PermissionError as exc:
            last_error = exc
            wait_seconds = attempt * 0.75
            print(f"Cache file locked. Retry {attempt}/7 in {wait_seconds:.1f}s...")
            time.sleep(wait_seconds)

        except Exception as exc:
            last_error = exc
            wait_seconds = attempt * 0.75
            print(f"Cache save issue. Retry {attempt}/7 in {wait_seconds:.1f}s... Error: {exc}")
            time.sleep(wait_seconds)

    fallback_path = cache_path.with_name(
        cache_path.stem + "_fallback_" + str(int(time.time())) + ".json"
    )
    with open(fallback_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)

    print(f"WARNING: Main cache was locked. Fallback cache saved to: {fallback_path}")
    print(f"Last cache save error: {last_error}")


def geocode_query(session, api_key, query, pincode):
    params = {
        "address": query,
        "region": "in",
        "key": api_key,
    }

    # Country/pincode component helps keep results India-specific.
    if pincode:
        params["components"] = f"country:IN|postal_code:{pincode}"
    else:
        params["components"] = "country:IN"

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = session.get(
                GOOGLE_GEOCODING_URL,
                params=params,
                timeout=TIMEOUT_SECONDS,
            )
            data = response.json()
            status = data.get("status", "UNKNOWN")

            if status in ["UNKNOWN_ERROR", "OVER_QUERY_LIMIT"] and attempt < MAX_RETRIES:
                time.sleep(attempt * 3)
                continue

            if status in ["REQUEST_DENIED", "INVALID_REQUEST"]:
                return {
                    "latitude": None,
                    "longitude": None,
                    "formatted_address": "",
                    "place_id": "",
                    "location_type": "",
                    "partial_match": "",
                    "api_status": status,
                    "confidence_bucket": "NOT_MATCHED_OR_ERROR",
                    "error_message": data.get("error_message", ""),
                    "geocoded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }

            if status == "OK" and data.get("results"):
                result = data["results"][0]
                geometry = result.get("geometry", {})
                location = geometry.get("location", {})
                formatted_address = result.get("formatted_address", "")
                location_type = geometry.get("location_type", "")
                partial_match = result.get("partial_match", False)

                return {
                    "latitude": location.get("lat"),
                    "longitude": location.get("lng"),
                    "formatted_address": formatted_address,
                    "place_id": result.get("place_id", ""),
                    "location_type": location_type,
                    "partial_match": partial_match,
                    "api_status": status,
                    "confidence_bucket": confidence_bucket(
                        status,
                        location_type,
                        pincode,
                        formatted_address,
                        partial_match,
                    ),
                    "error_message": "",
                    "geocoded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }

            return {
                "latitude": None,
                "longitude": None,
                "formatted_address": "",
                "place_id": "",
                "location_type": "",
                "partial_match": "",
                "api_status": status,
                "confidence_bucket": "NOT_MATCHED_OR_ERROR",
                "error_message": data.get("error_message", ""),
                "geocoded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }

        except Exception as exc:
            if attempt < MAX_RETRIES:
                time.sleep(attempt * 3)
                continue

            return {
                "latitude": None,
                "longitude": None,
                "formatted_address": "",
                "place_id": "",
                "location_type": "",
                "partial_match": "",
                "api_status": "ERROR",
                "confidence_bucket": "ERROR",
                "error_message": str(exc),
                "geocoded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }


def save_excel_output(df, test_queries, cache, output_path):
    result_df = df[df["full_query"].isin(test_queries)].copy()
    result_df = result_df.join(result_df["full_query"].map(cache).apply(pd.Series))
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    tmp_output = output_path.with_suffix(".tmp.xlsx")
    result_df.to_excel(tmp_output, index=False)

    try:
        tmp_output.replace(output_path)
    except PermissionError:
        # Excel likely has the output file open. Save a timestamped fallback.
        fallback = output_path.with_name(
            output_path.stem + "_fallback_" + str(int(time.time())) + ".xlsx"
        )
        tmp_output.replace(fallback)
        print(f"Output Excel was locked. Fallback Excel saved to: {fallback}")


def prepare_dataframe(input_file):
    raw_df = pd.read_excel(input_file)
    original_columns = raw_df.columns.tolist()
    df = normalize_columns(raw_df)

    building_col = first_existing_column(df.columns, BUILDING_CANDIDATES)
    address_col = first_existing_column(df.columns, ADDRESS_CANDIDATES)
    pincode_col = first_existing_column(df.columns, PINCODE_CANDIDATES)

    print("\nDetected Columns:", original_columns)
    print("Normalized Columns:", list(df.columns))
    print("Detected Mapping:")
    print("Building:", building_col)
    print("Address :", address_col)
    print("Pincode :", pincode_col)

    if address_col is None:
        raise ValueError(f"Address column not found. Available columns: {list(df.columns)}")

    if building_col is None:
        df["temp_building"] = ""
        building_col = "temp_building"

    if pincode_col is None:
        df["temp_pincode"] = ""
        pincode_col = "temp_pincode"

    df[building_col] = df[building_col].apply(clean_text)
    df[address_col] = df[address_col].apply(clean_text)
    df[pincode_col] = df[pincode_col].apply(clean_pincode)

    df["full_query"] = df.apply(
        lambda row: build_query(row[building_col], row[address_col], row[pincode_col]),
        axis=1,
    )

    df["pincode_clean"] = df[pincode_col]
    return df


def process_file(input_file, api_key, output_dir):
    input_file = Path(input_file)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not input_file.exists():
        print(f"SKIPPING: Input file not found: {input_file}")
        return

    print("\n" + "=" * 80)
    print(f"Processing file: {input_file}")
    print("=" * 80)

    df = prepare_dataframe(input_file)

    unique_df = df[["full_query", "pincode_clean"]].drop_duplicates().reset_index(drop=True)
    test_queries = unique_df["full_query"].tolist()

    output_path = output_dir / f"{input_file.stem}_geocoded_output.xlsx"
    cache_path = output_dir / f"{input_file.stem}_geocoding_cache.json"

    cache = load_cache(cache_path)

    pending_queries = [q for q in test_queries if q not in cache]
    print(f"Rows in input          : {len(df)}")
    print(f"Unique queries         : {len(test_queries)}")
    print(f"Already cached         : {len(cache)}")
    print(f"Pending API calls      : {len(pending_queries)}")
    print(f"Output Excel           : {output_path}")
    print(f"Cache JSON             : {cache_path}")

    if not pending_queries:
        save_excel_output(df, test_queries, cache, output_path)
        print("No pending API calls. Output refreshed from cache.")
        return

    session = requests.Session()
    new_calls = 0

    try:
        for query in tqdm(pending_queries, total=len(pending_queries)):
            pincode_series = unique_df.loc[unique_df["full_query"] == query, "pincode_clean"]
            pincode = pincode_series.iloc[0] if not pincode_series.empty else ""

            result = geocode_query(session, api_key, query, pincode)
            cache[query] = result
            new_calls += 1

            save_cache(cache_path, cache)

            if new_calls % CHECKPOINT_EVERY_NEW_CALLS == 0:
                save_excel_output(df, test_queries, cache, output_path)
                print(f"Checkpoint saved: {new_calls} new API calls this run.")

            if result.get("api_status") == "REQUEST_DENIED":
                print("REQUEST_DENIED received. Stop and check API key, billing, or restrictions.")
                save_excel_output(df, test_queries, cache, output_path)
                return

            time.sleep(SLEEP_SECONDS)

    except KeyboardInterrupt:
        print("\nStopped by user. Saving partial output...")
        save_cache(cache_path, cache)
        save_excel_output(df, test_queries, cache, output_path)
        print(f"Partial output saved to: {output_path}")
        return

    save_cache(cache_path, cache)
    save_excel_output(df, test_queries, cache, output_path)

    print("\nCompleted file.")
    print(f"New API calls this run : {new_calls}")
    print(f"Final cached queries   : {len(cache)}")
    print(f"Output saved           : {output_path}")


def main():
    parser = argparse.ArgumentParser(description="Batch geocode Indian address Excel files with checkpoint safety.")
    parser.add_argument("--worker", choices=["worker1", "worker2"], help="Run predefined worker allocation.")
    parser.add_argument("--file", help="Run one specific Excel file.")
    parser.add_argument("--api-key-env", help="Environment variable containing the Google API key.")
    parser.add_argument("--output-dir", help="Output directory for one-file mode.")
    args = parser.parse_args()

    if args.worker:
        config = WORKERS[args.worker]
        api_key = os.getenv(config["api_key_env"])
        if not api_key:
            raise RuntimeError(f"Missing API key environment variable: {config['api_key_env']}")

        for file_name in config["input_files"]:
            process_file(file_name, api_key, config["output_dir"])
        return

    if args.file:
        if not args.api_key_env:
            raise RuntimeError("--api-key-env is required with --file")
        if not args.output_dir:
            raise RuntimeError("--output-dir is required with --file")

        api_key = os.getenv(args.api_key_env)
        if not api_key:
            raise RuntimeError(f"Missing API key environment variable: {args.api_key_env}")

        process_file(args.file, api_key, args.output_dir)
        return

    raise RuntimeError("Use either --worker worker1, --worker worker2, or --file mode.")


if __name__ == "__main__":
    main()
