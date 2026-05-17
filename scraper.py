from playwright.sync_api import sync_playwright
from urllib.parse import urljoin, urlparse, parse_qsl, urlencode, urlunparse
import csv
import json
import os
import random
import re
import sys
import subprocess
import time
from pathlib import Path
from supabase_pipeline import upload_to_supabase, fetch_existing_dedupe_keys


def extract_external_id_from_url(url):
    if not url:
        return None
    m = re.search(r"/realestate/item/[^/]+/([^/?#]+)", url)
    if m:
        return m.group(1)
    m = re.search(r"/realestate/item/([^/?#]+)", url)
    if m:
        return m.group(1)
    m = re.search(r"/item/(\d{6,})", url)
    if m:
        return m.group(1)
    m = re.search(r"(\d{6,})", url)
    if m:
        return m.group(1)
    return None


def canonicalize_url(url):
    if not url:
        return None
    return url.split("#")[0].split("?")[0].strip()


def extract_listing_url_from_card(ad, base_url):
    selectors = [
        "a[href*='/realestate/item/']",
        "a[href*='/yad1/project/']",
        "a[href]",
    ]
    for selector in selectors:
        nodes = ad.locator(selector)
        for i in range(nodes.count()):
            href = nodes.nth(i).get_attribute("href")
            if not href:
                continue
            href = href.strip()
            if not href or href.startswith("#") or href.lower().startswith("javascript:"):
                continue
            return urljoin(base_url, href)

    # Fallback to common data-* attributes that may hold a URL.
    for attr in ("data-url", "data-href", "href"):
        try:
            v = ad.get_attribute(attr)
            if v and "/realestate/" in v:
                return urljoin(base_url, v.strip())
        except Exception:
            pass
    return None


def extract_listing_url_via_popup(list_page, ad):
    try:
        with list_page.expect_popup(timeout=5000) as popup_info:
            ad.click()
        popup = popup_info.value
        popup.wait_for_load_state("domcontentloaded", timeout=10000)
        url = popup.url
        popup.close()
        return canonicalize_url(url)
    except Exception:
        return None


def adaptive_delay_seconds(error_streak):
    if error_streak >= 3:
        return random.uniform(2.5, 4.0)
    return random.uniform(0.8, 1.6)


def is_bot_challenge_page(page):
    try:
        url = (page.url or "").lower()
    except Exception:
        url = ""
    if "validate.perfdrive.com" in url or "hcvalidate.perfdrive.com" in url:
        return True
    try:
        title = (page.title() or "").lower()
        if "radware block page" in title or "bot manager captcha" in title:
            return True
    except Exception:
        pass
    return False


def manual_challenge_handover(page, context_label):
    try:
        page.bring_to_front()
    except Exception:
        pass

    print(f"🧩 נדרשת התערבות ידנית ({context_label}). פתור Captcha/Challenge ואז לחץ Enter להמשך...")
    if sys.stdin and sys.stdin.isatty():
        try:
            input("▶️ לאחר שסיימת, לחץ Enter להמשך...")
            return
        except Exception:
            pass

    # Non-interactive fallback
    time.sleep(15)


def alert_attention(seconds=6):
    end_ts = time.time() + max(1, seconds)
    while time.time() < end_ts:
        try:
            # Terminal bell (works in many terminals)
            sys.stdout.write("\a")
            sys.stdout.flush()
        except Exception:
            pass
        try:
            # macOS audible beep
            subprocess.run(["osascript", "-e", "beep"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        time.sleep(1)


def with_page_param(url, page_num):
    parsed = urlparse(url)
    q = dict(parse_qsl(parsed.query, keep_blank_values=True))
    q["page"] = str(page_num)
    new_query = urlencode(q, doseq=True)
    return urlunparse(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment)
    )


def extract_description(page):
    selectors = [
        '[data-testid="property-description"]',
        '[data-testid="description"]',
    ]
    for selector in selectors:
        loc = page.locator(selector).first
        if loc.count() == 0:
            continue
        try:
            loc.wait_for(state="visible", timeout=3500)
            text = (loc.inner_text() or "").strip()
            if text:
                return text
        except Exception:
            continue
    return ""


def extract_amenities(new_tab):
    amenities = []
    amenities_section = new_tab.get_by_test_id("whats-in-property-section-section")

    if amenities_section.count():
        # Prefer enabled features only.
        amenity_text_nodes = amenities_section.locator(
            '[data-testid$="-item"]:not(.in-property-item_disabled__gc5Gt) .in-property-item_text__aLvx0'
        )
        amenities = [
            t.strip()
            for t in amenity_text_nodes.all_inner_texts()
            if t and t.strip()
        ]

    return amenities


def extract_images(new_tab):
    images = []
    # Exact selectors from provided HTML.
    image_nodes = new_tab.locator(
        "ul.gallery-grid_grid__9Yaw2 li.gallery-grid_gridItem__4glNz [data-testid='image-box'] img[data-testid='image']"
    )

    if image_nodes.count() == 0:
        return images

    for i in range(min(image_nodes.count(), 5)):
        src = image_nodes.nth(i).get_attribute("src")
        if not src or src.startswith("data:"):
            continue
        full_url = urljoin(new_tab.url, src.strip())
        if full_url not in images:
            images.append(full_url)

    return images[:5]


def extract_building_details(new_tab):
    rooms = None
    floor = None
    building_top_floor = None
    square_meter_build = None

    building_details = new_tab.get_by_test_id("building-details")
    if building_details.count():
        items = building_details.get_by_test_id("property-detail-item")
        for i in range(items.count()):
            item = items.nth(i)
            left_node = item.locator('[data-testid="building-text"]')
            right_node = item.locator('.property-detail_itemValue__V0z6l')
            if left_node.count() == 0 or right_node.count() == 0:
                continue

            # Use text_content to avoid long Playwright visibility waits for optional nodes.
            left_text = (left_node.first.text_content() or "").strip()
            right_text = (right_node.first.text_content() or "").strip()

            if right_text == "חדרים":
                try:
                    rooms = float(left_text.replace(",", "."))
                except Exception:
                    pass
            elif left_text == "קומה":
                parts = right_text.split("/")
                if parts:
                    try:
                        floor = int(parts[0].strip())
                    except Exception:
                        pass
                if len(parts) > 1:
                    try:
                        building_top_floor = int(parts[1].strip())
                    except Exception:
                        pass
            elif "מ" in right_text and "ר" in right_text:
                digits = "".join(ch for ch in left_text if ch.isdigit())
                if digits:
                    square_meter_build = int(digits)

    return rooms, floor, building_top_floor, square_meter_build


def normalize_price(raw_price):
    if not raw_price:
        return None
    digits = re.sub(r"[^\d]", "", raw_price)
    return int(digits) if digits else None


def try_extract_external_id(new_tab):
    # Primary extraction from URL.
    url = new_tab.url or ""
    from_url = extract_external_id_from_url(url)
    if from_url:
        return from_url

    selector_candidates = [
        '[data-testid="ad-number-value"]',
        '[data-testid="ad-id-value"]',
        '[data-testid*="ad-number"]',
        '[data-testid*="ad-id"]',
    ]
    for selector in selector_candidates:
        loc = new_tab.locator(selector)
        if loc.count():
            text = (loc.first.inner_text() or "").strip()
            m = re.search(r"(\d{6,})", text)
            if m:
                return m.group(1)
    return None


def extract_city_neighborhood(ad, new_tab):
    city = None
    neighborhood = None

    # Exact selector from provided HTML.
    address_text = (new_tab.get_by_test_id("address").first.inner_text() or "").strip()
    # Example: "דירה, א' / צפון מזרח העיר, רחובות"
    if address_text:
        parts = [p.strip() for p in address_text.split(",") if p.strip()]
        # Last part is city.
        if len(parts) >= 1:
            city = parts[-1]
        # Middle part often contains neighborhood in the form "<street> / <neighborhood>".
        if len(parts) >= 2 and "/" in parts[1]:
            maybe_neighborhood = parts[1].split("/", 1)[1].strip()
            neighborhood = maybe_neighborhood or None

    return city, neighborhood


def save_outputs(results, failed_records, stats, output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_json_path = output_dir / "listings_raw.json"
    clean_csv_path = output_dir / "listings_clean.csv"
    failed_json_path = output_dir / "failed_listings.json"
    report_json_path = output_dir / "scrape_report.json"

    with raw_json_path.open("w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    fieldnames = [
        "external_id",
        "source_url",
        "price",
        "city",
        "neighborhood",
        "rooms",
        "floor",
        "total_floors",
        "sqm",
        "description",
        "amenities",
        "images",
    ]

    with clean_csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in results:
            writer.writerow({
                "external_id": row.get("external_id"),
                "source_url": row.get("source_url"),
                "price": row.get("price"),
                "city": row.get("city"),
                "neighborhood": row.get("neighborhood"),
                "rooms": row.get("rooms"),
                "floor": row.get("floor"),
                "total_floors": row.get("total_floors"),
                "sqm": row.get("sqm"),
                "description": row.get("description"),
                "amenities": json.dumps(row.get("amenities", []), ensure_ascii=False),
                "images": json.dumps(row.get("images", []), ensure_ascii=False),
            })

    with failed_json_path.open("w", encoding="utf-8") as f:
        json.dump(failed_records, f, ensure_ascii=False, indent=2)

    with report_json_path.open("w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)

    return raw_json_path, clean_csv_path, failed_json_path, report_json_path


def load_existing_results(output_dir):
    path = output_dir / "listings_raw.json"
    if not path.exists():
        return []
    try:
        data = json.load(path.open("r", encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def build_seen_keys_from_results(results):
    seen = set()
    for row in results:
        external_id = row.get("external_id")
        source_url = canonicalize_url(row.get("source_url"))
        dedupe_key = external_id or source_url
        if dedupe_key:
            seen.add(dedupe_key)
    return seen


def load_resume_state(output_dir):
    path = output_dir / "scrape_state.json"
    if not path.exists():
        return None
    try:
        return json.load(path.open("r", encoding="utf-8"))
    except Exception:
        return None


def save_resume_state(output_dir, start_url, next_page, stats):
    path = output_dir / "scrape_state.json"
    payload = {
        "start_url": start_url,
        "next_page": next_page,
        "stats": stats,
        "updated_at_epoch": int(time.time()),
    }
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def run_test_scraper():
    # TARGET_RECORDS=0 means "crawl all available listings until exhaustion".
    target_records = int(os.getenv("TARGET_RECORDS", "1000"))
    headless = os.getenv("HEADLESS", "0") == "1"
    upload_enabled = os.getenv("UPLOAD_TO_SUPABASE", "1") == "1"
    start_url = os.getenv(
        "START_URL",
        "https://www.yad2.co.il/realestate/rent/center-and-sharon",
    )
    output_dir = Path("/Users/mambo/Desktop/smart-real-estate/data")
    checkpoint_every = int(os.getenv("CHECKPOINT_EVERY", "100"))
    block_heavy_resources = os.getenv("BLOCK_HEAVY_RESOURCES", "1") == "1"
    max_pages = int(os.getenv("MAX_PAGES", "300"))
    no_progress_stop_pages = int(os.getenv("NO_PROGRESS_STOP_PAGES", "0"))
    resume_enabled = os.getenv("RESUME", "1") == "1"
    start_page = int(os.getenv("START_PAGE", "1"))
    server_dedupe_required = os.getenv("SERVER_DEDUPE_REQUIRED", "1") == "1"
    list_page_retries_on_empty = int(os.getenv("LIST_PAGE_RETRIES_ON_EMPTY", "5"))
    challenge_backoff_min = int(os.getenv("CHALLENGE_BACKOFF_MIN_SECONDS", "12"))
    challenge_backoff_max = int(os.getenv("CHALLENGE_BACKOFF_MAX_SECONDS", "25"))
    manual_challenge_mode = os.getenv("MANUAL_CHALLENGE_MODE", "1") == "1"
    detail_challenge_retries = int(os.getenv("DETAIL_CHALLENGE_RETRIES", "3"))
    challenge_alert_seconds = int(os.getenv("CHALLENGE_ALERT_SECONDS", "6"))

    with sync_playwright() as p:
        print("פותח דפדפן כרום....")
        try:
            browser = p.chromium.launch(headless=headless)
        except Exception as e:
            if headless:
                print(f"⚠️ Headless launch נכשל ({type(e).__name__}), מנסה channel='chrome'...")
                browser = p.chromium.launch(channel="chrome", headless=True)
            else:
                raise

        # During manual challenge solving we must allow full page assets,
        # otherwise captcha/challenge pages may render as bare HTML.
        effective_block_heavy = block_heavy_resources and not (manual_challenge_mode and not headless)
        if manual_challenge_mode and not headless and block_heavy_resources:
            print("ℹ️ MANUAL_CHALLENGE_MODE פעיל: מבטל חסימת משאבים כדי לאפשר פתרון Captcha.")

        if manual_challenge_mode and not headless:
            context = browser.new_context()
        else:
            context = browser.new_context(service_workers="block")

        if effective_block_heavy:
            blocked_types = {"image", "font", "media", "stylesheet"}
            context.route(
                "**/*",
                lambda route: route.abort()
                if route.request.resource_type in blocked_types
                else route.continue_(),
            )

        list_page = context.new_page()
        detail_page = context.new_page()

        print(f"מנווט לאתר יד 2 ({start_url})")
        list_page.goto(start_url, wait_until="domcontentloaded")
        list_page.wait_for_timeout(2500)

        print("🧹 מנקה מודעות מפריעות באמצעות JavaScript...")
        for frame in list_page.frames:
            try:
                frame.evaluate("""
                    const closeBtn = document.querySelector('.bz-close-btn');
                    if (closeBtn) {
                        closeBtn.click();
                        const modal = closeBtn.closest('[class*="modal"]') || closeBtn.parentElement;
                        if (modal) modal.remove();
                    }
                """)
            except Exception:
                continue

        results = []
        run_results = []
        failed_records = []
        seen_keys = set()
        try:
            seen_keys = fetch_existing_dedupe_keys(table_name="listings")
            print(f"🌐 נטענו {len(seen_keys)} מזהים קיימים מהשרת לצורך dedupe.")
        except Exception as e:
            if server_dedupe_required:
                raise RuntimeError(f"Server dedupe is required but failed: {e}") from e
            print(f"⚠️ לא ניתן לטעון dedupe מהשרת, ממשיך ללא preload: {e}")
        attempted_counter = 0
        error_streak = 0
        stats = {
            "attempted": 0,
            "saved": 0,
            "saved_total_local": len(results),
            "duplicates": 0,
            "non_item_skipped": 0,
            "missing_card_url": 0,
            "challenge_hits": 0,
            "errors": 0,
            "error_types": {},
            "pages_visited": 0,
            "stop_reason": None,
        }

        state = load_resume_state(output_dir) if resume_enabled else None
        if state and state.get("start_url") == start_url and isinstance(state.get("next_page"), int):
            current_page_num = max(1, state["next_page"])
            print(f"♻️ ממשיך מהריצה הקודמת מעמוד {current_page_num}")
        else:
            current_page_num = max(1, start_page)

        if current_page_num > 1:
            list_page.goto(with_page_param(start_url, current_page_num), wait_until="domcontentloaded")
            list_page.wait_for_timeout(1200)

        consecutive_no_progress_pages = 0
        while True:
            if target_records > 0 and len(results) >= target_records:
                stats["stop_reason"] = f"target_records_reached:{target_records}"
                break
            if max_pages > 0 and current_page_num > max_pages:
                print(f"ℹ️ הגעת לתקרת MAX_PAGES={max_pages}. מסיים.")
                stats["stop_reason"] = f"max_pages_reached:{max_pages}"
                break

            listings = list_page.locator('div[class*="item-data-content_itemDataContentBox"]').all()
            print(f"✅ נמצאו {len(listings)} מודעות בעמוד הנוכחי.")
            stats["pages_visited"] += 1
            if not listings:
                retried = False
                # Retry current page if empty due to transient load or bot challenge.
                for retry_i in range(1, list_page_retries_on_empty + 1):
                    if is_bot_challenge_page(list_page):
                        stats["challenge_hits"] += 1
                        if manual_challenge_mode and not headless:
                            print(f"🛡️ זוהתה חסימת Bot בעמוד רשימה (ניסיון {retry_i}/{list_page_retries_on_empty})")
                            alert_attention(challenge_alert_seconds)
                            manual_challenge_handover(list_page, "list_page")
                        else:
                            wait_s = random.uniform(challenge_backoff_min, challenge_backoff_max)
                            print(f"🛡️ זוהתה חסימת Bot בעמוד רשימה. המתנה {wait_s:.1f}s (ניסיון {retry_i}/{list_page_retries_on_empty})")
                            time.sleep(wait_s)
                    else:
                        time.sleep(2.0)
                    try:
                        list_page.reload(wait_until="domcontentloaded", timeout=20000)
                    except Exception:
                        pass
                    listings = list_page.locator('div[class*="item-data-content_itemDataContentBox"]').all()
                    if listings:
                        retried = True
                        print(f"✅ התאוששות: נמצאו {len(listings)} מודעות אחרי retry")
                        break
                if not retried:
                    stats["stop_reason"] = "no_listings_after_retries"
                    break

            progress_before_page = len(results)
            for ad in listings:
                if target_records > 0 and len(results) >= target_records:
                    break

                attempted_counter += 1
                stats["attempted"] += 1
                raw_price = None
                street = None
                source_url = None
                external_id = None

                try:
                    raw_price = ad.locator('[data-testid="price"]').first.text_content() or ""
                    raw_price = raw_price.strip()
                    street = ad.locator('[data-testid="street-name"]').first.text_content() or ""
                    street = street.strip()
                    price = normalize_price(raw_price)

                    source_url = extract_listing_url_from_card(ad, list_page.url)
                    if not source_url:
                        source_url = extract_listing_url_via_popup(list_page, ad)
                    if not source_url:
                        stats["missing_card_url"] += 1
                        failed_records.append({
                            "attempt_no": attempted_counter,
                            "reason": "missing_card_url",
                            "street": street,
                            "price_raw": raw_price,
                            "source_url": None,
                            "external_id": None,
                            "error": "Could not extract listing URL from card.",
                        })
                        continue

                    source_url = canonicalize_url(source_url)
                    external_id = extract_external_id_from_url(source_url)

                    # Skip ads/project pages early.
                    if "/realestate/item/" not in source_url:
                        stats["non_item_skipped"] += 1
                        failed_records.append({
                            "attempt_no": attempted_counter,
                            "reason": "non_item_page",
                            "street": street,
                            "price_raw": raw_price,
                            "source_url": source_url,
                            "external_id": external_id,
                            "error": "Skipped because URL is not /realestate/item/",
                        })
                        continue

                    dedupe_key = external_id or source_url
                    if dedupe_key in seen_keys:
                        stats["duplicates"] += 1
                        failed_records.append({
                            "attempt_no": attempted_counter,
                            "reason": "duplicate",
                            "street": street,
                            "price_raw": raw_price,
                            "source_url": source_url,
                            "external_id": external_id,
                        })
                        continue

                    print(f"🏠 ניסיון {attempted_counter} | נשמרו {len(results)}: {street} ({raw_price})")
                    detail_page.goto(source_url, wait_until="domcontentloaded", timeout=15000)
                    challenge_cleared = False
                    for d_try in range(1, detail_challenge_retries + 1):
                        if not is_bot_challenge_page(detail_page):
                            challenge_cleared = True
                            break
                        stats["challenge_hits"] += 1
                        if manual_challenge_mode and not headless:
                            print(f"🛡️ זוהתה חסימת Bot בדף מודעה ({d_try}/{detail_challenge_retries})")
                            alert_attention(challenge_alert_seconds)
                            manual_challenge_handover(detail_page, "detail_page")
                        else:
                            wait_s = random.uniform(challenge_backoff_min, challenge_backoff_max)
                            print(f"🛡️ חסימת Bot בדף מודעה. המתנה {wait_s:.1f}s ({d_try}/{detail_challenge_retries})")
                            time.sleep(wait_s)
                        try:
                            detail_page.reload(wait_until="domcontentloaded", timeout=20000)
                        except Exception:
                            pass

                    if not challenge_cleared:
                        failed_records.append({
                            "attempt_no": attempted_counter,
                            "reason": "bot_challenge",
                            "street": street,
                            "price_raw": raw_price,
                            "source_url": source_url,
                            "external_id": external_id,
                            "error": "detail_page bot challenge not cleared",
                        })
                        print(f"🛡️ דילוג מודעה עקב חסימת Bot שלא נפתרה: {source_url}")
                        error_streak += 1
                        continue

                    description = extract_description(detail_page)
                    heading_street = (detail_page.get_by_test_id("heading").first.text_content() or "").strip()
                    if heading_street:
                        street = heading_street

                    amenities = extract_amenities(detail_page)
                    images = extract_images(detail_page)
                    rooms, floor, total_floors, sqm = extract_building_details(detail_page)
                    city, neighborhood = extract_city_neighborhood(ad, detail_page)

                    # Re-read external_id from live URL as final truth.
                    source_url = canonicalize_url(detail_page.url)
                    external_id = try_extract_external_id(detail_page)
                    dedupe_key = external_id or source_url
                    if dedupe_key in seen_keys:
                        stats["duplicates"] += 1
                        continue

                    seen_keys.add(dedupe_key)
                    row = {
                        "external_id": external_id,
                        "source_url": source_url,
                        "price": price,
                        "street": street,
                        "city": city,
                        "neighborhood": neighborhood,
                        "rooms": rooms,
                        "floor": floor,
                        "total_floors": total_floors,
                        "sqm": sqm,
                        "description": description,
                        "amenities": amenities,
                        "images": images,
                    }
                    results.append(row)
                    run_results.append(row)
                    stats["saved"] += 1
                    stats["saved_total_local"] = len(results)
                    error_streak = 0

                    if checkpoint_every > 0 and stats["saved"] % checkpoint_every == 0:
                        save_outputs(results, failed_records, stats, output_dir)
                        save_resume_state(output_dir, start_url, current_page_num + 1, stats)
                        print(f"💾 Checkpoint נשמר ({stats['saved']} מודעות).")
                except Exception as e:
                    error_text = str(e)
                    error_key = error_text.splitlines()[0][:200] if error_text else "UnknownError"
                    stats["errors"] += 1
                    stats["error_types"][error_key] = stats["error_types"].get(error_key, 0) + 1
                    failed_records.append({
                        "attempt_no": attempted_counter,
                        "reason": "exception",
                        "street": street,
                        "price_raw": raw_price,
                        "source_url": source_url,
                        "external_id": external_id,
                        "error": error_text,
                    })
                    error_streak += 1
                    print(f"❌ שגיאה בניסיון {attempted_counter}: {error_key}")

                time.sleep(adaptive_delay_seconds(error_streak))

            if target_records > 0 and len(results) >= target_records:
                stats["stop_reason"] = f"target_records_reached:{target_records}"
                break

            if len(results) == progress_before_page:
                consecutive_no_progress_pages += 1
            else:
                consecutive_no_progress_pages = 0

            # Stop only after many no-progress pages (duplicates/non-item-heavy pages are expected).
            if no_progress_stop_pages > 0 and consecutive_no_progress_pages >= no_progress_stop_pages:
                print(f"⚠️ {no_progress_stop_pages} עמודים רצופים ללא התקדמות. עוצר.")
                stats["stop_reason"] = f"no_progress_pages:{no_progress_stop_pages}"
                break

            current_page_num += 1
            save_resume_state(output_dir, start_url, current_page_num, stats)
            next_page_url = with_page_param(start_url, current_page_num)
            try:
                list_page.goto(next_page_url, wait_until="domcontentloaded", timeout=20000)
                list_page.wait_for_timeout(1200)
                print(f"➡️ מעבר לעמוד {current_page_num}")
            except Exception as e:
                print(f"⚠️ מעבר לעמוד {current_page_num} נכשל: {e}")
                stats["stop_reason"] = f"next_page_navigation_failed:{current_page_num}"
                break

        if not stats.get("stop_reason"):
            stats["stop_reason"] = "loop_finished"

        raw_json_path, clean_csv_path, failed_json_path, report_json_path = save_outputs(
            results, failed_records, stats, output_dir
        )

        print("\n📊 סיכום הנתונים שנאספו:")
        for res in results[:20]:
            short_description = (res.get("description") or "")[:100]
            print(
                f"--- \nמחיר: {res.get('price')} | רחוב: {res.get('street')} "
                f"| עיר: {res.get('city')} \nתיאור: {short_description}..."
            )

        print(f"\n💾 JSON נשמר: {raw_json_path}")
        print(f"💾 CSV נשמר: {clean_csv_path}")
        print(f"💾 כשלים נשמרו: {failed_json_path}")
        print(f"💾 דוח ריצה נשמר: {report_json_path}")
        print(
            "📈 סטטיסטיקה: "
            f"attempted={stats['attempted']} saved={stats['saved']} "
            f"duplicates={stats['duplicates']} non_item={stats['non_item_skipped']} "
            f"errors={stats['errors']} challenges={stats['challenge_hits']} "
            f"pages={stats['pages_visited']} local_total={stats['saved_total_local']} "
            f"stop_reason={stats['stop_reason']}"
        )

        if upload_enabled:
            upload_response = upload_to_supabase(run_results, table_name="listings")
            if upload_response is None:
                print("ℹ️ Supabase upload דולג/נכשל (ראה לוג למעלה).")
        else:
            print("ℹ️ UPLOAD_TO_SUPABASE=0, דילוג על העלאה ל-Supabase.")

        context.close()
        browser.close()


if __name__ == "__main__":
    run_test_scraper()
