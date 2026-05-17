from supabase import create_client, Client
import os
from dotenv import load_dotenv
from pathlib import Path

# Load env vars from standard project-local .env file only.
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(dotenv_path=BASE_DIR / ".env")


def get_supabase_client():
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_KEY")

    if not url or not key:
        return None

    return create_client(url, key)


def upload_to_supabase(results, table_name="listings"):
    if not results:
        print("No results found to upload.")
        return

    supabase: Client | None = get_supabase_client()
    if not supabase:
        print("Supabase upload skipped: missing SUPABASE_URL / SUPABASE_KEY env vars.")
        return None

    try:
        response = (
            supabase.table(table_name)
            .upsert(results, on_conflict="external_id")
            .execute()
        )
        print(f"Results uploaded successfully to '{table_name}'.")
        return response
    except Exception as e:
        print(f"Error uploading to Supabase: {e}")
        return None


def fetch_existing_dedupe_keys(table_name="listings", page_size=1000, max_rows=500000):
    """
    Returns a set of dedupe keys currently in Supabase.
    Key preference matches scraper logic: external_id, fallback to source_url.
    """
    supabase: Client | None = get_supabase_client()
    if not supabase:
        raise ValueError("Missing SUPABASE_URL / SUPABASE_KEY env vars.")

    keys = set()
    offset = 0

    while offset < max_rows:
        end = offset + page_size - 1
        response = (
            supabase.table(table_name)
            .select("external_id,source_url")
            .range(offset, end)
            .execute()
        )
        rows = response.data or []
        if not rows:
            break

        for row in rows:
            external_id = row.get("external_id")
            source_url = row.get("source_url")
            if source_url:
                source_url = str(source_url).split("#")[0].split("?")[0].strip()
            key = external_id or source_url
            if key:
                keys.add(str(key).strip())

        if len(rows) < page_size:
            break
        offset += page_size

    return keys
