# Smart Real Estate: Semantic Rental Search Pipeline

An end-to-end AI data pipeline for rental listings:
- Crawl structured listing data with Playwright
- Persist normalized records in Supabase (Postgres)
- Generate embeddings with OpenAI
- Index vectors in Pinecone
- Run semantic retrieval tests

## Why This Project
Classic real-estate search is filter-heavy.  
This project enables natural-language discovery such as:
- "דירה מוארת לזוג ליד רכבת"
- "משהו שקט עם מרפסת וחניה בתקציב 7,500"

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

## Repository Structure
- `scraper.py`: main crawler and pipeline orchestrator
- `supabase_pipeline.py`: Supabase client, upsert, server-side dedupe key preload
- `vectorize.py`: embedding text build + vector upload
- `test_search.py`: semantic query smoke test
- `schema.sql`: database schema
- `sample_listings.json`: anonymized sample records
- `EMBEDDING_TEXT_PLAN.md`: embedding text strategy and template

## Engineering Decisions
- Server is source-of-truth for dedupe:
  dedupe keys are preloaded from Supabase at run start.
- Resume support:
  state is checkpointed (`data/scrape_state.json`) to continue after interruptions.
- Anti-bot handling:
  challenge detection + backoff + optional manual handover mode.
- Safety-first data publish:
  `.env` and runtime artifacts are ignored by git.

## Quick Start
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env
```

Populate `.env` with:
- `SUPABASE_URL`
- `SUPABASE_KEY`
- `OPENAI_API_KEY`
- `PINECONE_API_KEY`

## Run: Scrape One Region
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

## Run: Build Embeddings
```bash
source venv/bin/activate
python vectorize.py
```

## Run: Semantic Search Test
```bash
source venv/bin/activate
python test_search.py
```

## Key Runtime Flags
- `START_URL`: target region URL
- `TARGET_RECORDS`: `0` means crawl until stop conditions
- `MAX_PAGES`: hard page cap
- `RESUME`: resume from `data/scrape_state.json`
- `SERVER_DEDUPE_REQUIRED`: fail fast if dedupe preload fails
- `MANUAL_CHALLENGE_MODE`: enables user handover during captcha/challenge

## Runtime Artifacts (git-ignored)
- `data/listings_raw.json`
- `data/listings_clean.csv`
- `data/failed_listings.json`
- `data/scrape_report.json`
- `data/scrape_state.json`

## Security Notes
- No real secrets are committed.
- `.env` is excluded from git.
- Sample data is anonymized.
