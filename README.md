# India Geocoding Batch Project

## Purpose

This project converts large Indian address datasets into latitude and longitude using official geocoding APIs instead of manual Google Maps lookup or scraping.

The completed activity processed approximately 50,000 rows where each row contained:

- Building name
- Address / locality / road / city / state
- Pincode

The goal was to enrich each record with:

- Latitude
- Longitude
- Formatted address
- Place ID
- Location type
- API status
- Confidence bucket
- Error remarks, where applicable

## Why this was required

The source data had location information in text form but did not contain coordinates. Coordinates are needed for:

- Map plotting
- Distance calculations
- Branch / field-force planning
- Clustering by geography
- Catchment analysis
- Territory mapping
- Route planning
- De-duplication and location validation
- Data quality improvement

## Why use an API instead of scraping Google Maps

API-based geocoding is the recommended operational approach for this type of work.

Benefits of API-based processing:

1. **Official and scalable**  
   API calls are designed for automated workloads and can be monitored through Google Cloud.

2. **Structured output**  
   The response includes latitude, longitude, formatted address, place ID, API status, and location type.

3. **Checkpoint and resume support**  
   The script can safely stop and resume without losing already processed records.

4. **Auditability**  
   The output file keeps the original query, result status, confidence bucket, and timestamp.

5. **Reduced manual effort**  
   Around 50,000 rows can be processed in hours instead of days/weeks of manual lookup.

6. **Better compliance posture**  
   Scraping Google Maps pages can be unstable, blocked, and difficult to justify for production use.

## API options considered

### 1. Google Geocoding API

Best for converting complete postal addresses into coordinates.

Use when the input is mostly:

```text
Building / address / pincode / India
```

Typical strengths:

- Strong address matching
- Structured response
- Location type such as ROOFTOP, GEOMETRIC_CENTER, APPROXIMATE
- Good integration with Google Cloud quota and billing controls

Limitation:

- If the building name is ambiguous or not part of a complete postal address, the result may be approximate.

### 2. Google Places API / Text Search fallback

Best for building names, business names, markets, complexes, apartments, and landmarks.

Use as a second-pass fallback for:

- ZERO_RESULTS
- Partial match
- Approximate result
- Wrong locality / city / pincode
- Business or building names that are better treated as "places" than postal addresses

### 3. Geoapify / other geocoding APIs

Useful alternative if cost, quota, or provider independence is important.

Typical usage:

- Bulk geocoding
- Non-Google fallback
- Cost comparison
- Secondary validation

## India-only geolocation benefit

For this project, restricting and biasing requests to India gives major practical benefits:

1. **Lower ambiguity**  
   Queries such as `Ring Road`, `Vesu`, `Katargam`, or `Rajkot` can exist in multiple regions. Adding India, state, city, and pincode reduces wrong-country or wrong-city matches.

2. **Better pincode validation**  
   The script compares returned address text against the input pincode where possible.

3. **Better cost control under India billing**  
   Google Maps Platform India pricing has India-specific free usage caps for eligible India-billed accounts. This can materially reduce the cost of a 50,000-row run compared with global pricing, provided the billing account and usage qualify.

4. **Higher operational accuracy**  
   Adding `region=in` and country/pincode components helps bias the result toward India and reduces irrelevant global matches.

5. **Cleaner reporting**  
   All output can be classified using India-oriented checks such as pincode match, city/state match, and location type.

## Confidence bucket meaning

| Confidence bucket | Meaning |
|---|---|
| `HIGH_ROOFTOP_PINCODE_MATCH` | Best-quality result: rooftop-level coordinate and visible pincode match. |
| `HIGH_ROOFTOP_PINCODE_NOT_VISIBLE` | Rooftop-level coordinate, but returned address does not visibly show the pincode. |
| `MEDIUM_PINCODE_MATCH` | Pincode matches, but the result is not rooftop-level. |
| `MEDIUM_PARTIAL_MATCH` | Google matched only part of the query; review recommended. |
| `MEDIUM_REVIEW` | Usable result but not enough evidence for direct acceptance. |
| `LOW_APPROXIMATE_PINCODE_MATCH` | Approximate area-level result with pincode match. |
| `LOW_APPROXIMATE_REVIEW` | Approximate result without reliable pincode confirmation. |
| `LOW_REVIEW` | Weak result; manual review or fallback API recommended. |
| `NOT_MATCHED_OR_ERROR` | API did not return a usable result. |
| `ERROR` | Script/network/file-level error occurred. |

## Repository policy

Do not commit:

- Input Excel files
- Output Excel files
- Cache JSON files
- API keys
- Old one-off Python files
- Local virtual environment files

The `.gitignore` file is configured accordingly.

## Folder structure

Recommended local structure:

```text
MyGeotagAPI/
│
├── geocode_batch_runner.py
├── README.md
├── requirements.txt
├── .gitignore
│
├── geocoding_input_working1.xlsx   # ignored by git
├── geocoding_input_working2.xlsx   # ignored by git
├── geocoding_input_working3.xlsx   # ignored by git
├── geocoding_input_working4.xlsx   # ignored by git
├── geocoding_input_working5.xlsx   # ignored by git
│
├── outputs_lenish/                 # ignored by git
├── outputs_anurag/                 # ignored by git
└── .venv/                          # ignored by git
```

## Setup

Create and activate virtual environment:

```cmd
cd C:\Users\Anura\MyGeotagAPI

python -m venv .venv

.venv\Scripts\activate.bat

python -m pip install --upgrade pip

python -m pip install -r requirements.txt
```

## API key setup

Do not hardcode API keys in Python files.

Set API keys in CMD.

For Lenish / API Key 1:

```cmd
set GOOGLE_GEOCODING_API_KEY_1=YOUR_API_KEY_1
```

For Anurag / API Key 2:

```cmd
set GOOGLE_GEOCODING_API_KEY_2=YOUR_API_KEY_2
```

## Running the single consolidated script

### Run Lenish allocation

Processes:

- `geocoding_input_working1.xlsx`
- `geocoding_input_working3.xlsx`
- `geocoding_input_working5.xlsx`

```cmd
python geocode_batch_runner.py --worker lenish
```

### Run Anurag allocation

Processes:

- `geocoding_input_working2.xlsx`
- `geocoding_input_working4.xlsx`

```cmd
python geocode_batch_runner.py --worker anurag
```

### Run one specific file only

```cmd
python geocode_batch_runner.py --file geocoding_input_working1.xlsx --api-key-env GOOGLE_GEOCODING_API_KEY_1 --output-dir outputs_lenish
```

## Safety behavior

The script saves:

- JSON cache after each successful/failed query
- Excel checkpoint every 100 new API calls
- Final Excel after each file
- Partial Excel if stopped using Ctrl+C

This means a restart resumes from the saved cache instead of starting from zero.

## Output

Each input file creates:

```text
outputs_lenish/<input_file_name>_geocoded_output.xlsx
outputs_lenish/<input_file_name>_geocoding_cache.json
```

or:

```text
outputs_anurag/<input_file_name>_geocoded_output.xlsx
outputs_anurag/<input_file_name>_geocoding_cache.json
```

## Final business impact

This project converts static address data into geo-enriched operational data.

Key impact:

- Eliminates manual coordinate lookup for approx. 50,000 rows
- Improves location intelligence for Indian addresses
- Enables downstream analytics, maps, route planning, territory planning, and field execution
- Creates reusable automation for future datasets
- Adds confidence classification instead of blindly accepting all coordinates
- Keeps client data and API keys out of GitHub
- Provides checkpoint safety for long-running runs

## Official references

- Google Geocoding API Overview: https://developers.google.com/maps/documentation/geocoding/guides-v3/overview
- Google Geocoding API Usage and Billing: https://developers.google.com/maps/documentation/geocoding/usage-and-billing
- Google Geocoding Best Practices: https://developers.google.com/maps/documentation/geocoding/best-practices
- Google Maps Platform India pricing / billing FAQ: https://developers.google.com/maps/billing-and-pricing/india
- Google Maps Platform March 2025 pricing changes: https://developers.google.com/maps/billing-and-pricing/march-2025
