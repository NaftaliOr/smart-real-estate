# Smart Real Estate: Semantic Rental Search Pipeline

End-to-end pipeline for building a semantic rental search experience:
- scrape rental listings from Yad2
- store structured data in Supabase
- generate embeddings with OpenAI
- index vectors in Pinecone
- run semantic retrieval tests

## What This Repository Demonstrates
- production-style scraping flow with retries, checkpointing, and resume
- server-based deduplication (`external_id` + `source_url` fallback)
- practical handling for anti-bot challenge interruptions
- embedding text strategy for Hebrew real-estate queries

## Architecture
```mermaid
flowchart LR
  A["Yad2 Listings"] --> B["scraper.py"]
  B --> C["Supabase (listings table)"]
  C --> D["vectorize.py"]
  D --> E["OpenAI Embeddings"]
  E --> F["Pinecone Index"]
  G["test_search.py (query)"] --> E
  G --> F
  F --> G
  G --> C
```

## Project Layout
- `scraper.py` — main crawler (Playwright)
- `supabase_pipeline.py` — DB client, upsert, and dedupe-key preload
- `vectorize.py` — build embeddings and push vectors to Pinecone
- `test_search.py` — semantic query tester (retrieval quality sanity check)
- `schema.sql` — Supabase/Postgres table schema
- `sample_listings.json` — anonymized sample records for quick inspection
- `EMBEDDING_TEXT_PLAN.md` — text-template plan for embedding quality

## Quick Start
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env
```

Fill `.env` with real keys:
- `SUPABASE_URL`
- `SUPABASE_KEY`
- `OPENAI_API_KEY`
- `PINECONE_API_KEY`

## Run Scraper (Single Region Example)
```bash
source venv/bin/activate
START_URL="https://www.yad2.co.il/realestate/rent/center-and-sharon?area=12" \
TARGET_RECORDS=0 \
MAX_PAGES=500 \
NO_PROGRESS_STOP_PAGES=0 \
RESUME=1 \
SERVER_DEDUPE_REQUIRED=1 \
UPLOAD_TO_SUPABASE=1 \
HEADLESS=0 \
MANUAL_CHALLENGE_MODE=1 \
CHALLENGE_ALERT_SECONDS=10 \
BLOCK_HEAVY_RESOURCES=0 \
python scraper.py
```

## Important Runtime Flags
- `START_URL` — region URL
- `TARGET_RECORDS` — `0` means scrape until stop conditions
- `MAX_PAGES` — hard cap to prevent infinite runs
- `RESUME` — continue from `data/scrape_state.json`
- `UPLOAD_TO_SUPABASE` — `1`/`0`
- `SERVER_DEDUPE_REQUIRED` — fail-fast if server dedupe preload fails
- `HEADLESS` — `1` headless, `0` visible browser
- `MANUAL_CHALLENGE_MODE` — manual captcha handoff mode

## Data Outputs
Runtime artifacts are generated under `data/`:
- `listings_raw.json`
- `listings_clean.csv`
- `failed_listings.json`
- `scrape_report.json`
- `scrape_state.json`

They are git-ignored to keep the repository clean.

## Security Notes
- secrets are not committed (`.env` is ignored)
- this repo includes only `.env.example`
- sample data is anonymized and non-sensitive
