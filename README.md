# Smart Real Estate Scraper

Semantic real-estate data pipeline:
- Scrape rental listings from Yad2 with Playwright
- Upsert structured rows into Supabase
- Prepare embedding/search flows with OpenAI + Pinecone

## Project Structure
- `scraper.py` — main scraper runner
- `supabase_pipeline.py` — Supabase upload + server-side dedupe key fetch
- `vectorize.py` — build embeddings and upload vectors
- `test_search.py` — semantic query test flow
- `EMBEDDING_TEXT_PLAN.md` — embedding text design

## Setup
```bash
cd /path/to/smart-real-estate
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
```

## Environment
1. Copy `.env.example` to `.env`
2. Fill your real keys

```bash
cp .env.example .env
```

## Run Scraper (single area)
```bash
source venv/bin/activate
START_URL="https://www.yad2.co.il/realestate/rent/center-and-sharon?area=12" \
TARGET_RECORDS=0 \
MAX_PAGES=500 \
NO_PROGRESS_STOP_PAGES=0 \
RESUME=1 \
SERVER_DEDUPE_REQUIRED=1 \
HEADLESS=0 \
MANUAL_CHALLENGE_MODE=1 \
CHALLENGE_ALERT_SECONDS=10 \
BLOCK_HEAVY_RESOURCES=0 \
python scraper.py
```

## Key Runtime Flags
- `START_URL` — area URL to scrape
- `TARGET_RECORDS` — `0` means crawl until stop condition
- `MAX_PAGES` — hard page cap
- `RESUME` — continue from `data/scrape_state.json`
- `UPLOAD_TO_SUPABASE` — `1`/`0`
- `SERVER_DEDUPE_REQUIRED` — force server-based dedupe preload
- `HEADLESS` — `1` headless, `0` visible
- `MANUAL_CHALLENGE_MODE` — manual captcha handover mode

## Outputs
Written to `data/`:
- `listings_raw.json`
- `listings_clean.csv`
- `failed_listings.json`
- `scrape_report.json`
- `scrape_state.json`

These are ignored by git to keep the repo clean.
