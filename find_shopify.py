import csv
import json
import os
import random
import sys
import time
from datetime import datetime
from urllib.parse import quote_plus, urlparse

import pandas as pd
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

# ── Configuration ──────────────────────────────────────────────────────────
INPUT_CSV = "dsers-reviews-shortlist(dsers-reviews-5338).csv"
OUTPUT_CSV = "shopify_sites.csv"
PROGRESS_CSV = "progress.csv"
MAX_URLS_TO_CHECK = 4
PAGE_VISIT_TIMEOUT_MS = 15_000
DELAY_BETWEEN_VISITS_S = 1.5
DELAY_BETWEEN_STORES_S = 2.5

# Domains we want to skip because they are not real store homepages
SKIP_DOMAINS = {
    "facebook.com",
    "instagram.com",
    "amazon.com",
    "amazon.co.uk",
    "ebay.com",
    "etsy.com",
    "pinterest.com",
    "youtube.com",
    "wikipedia.org",
    "wiktionary.org",
    "fandom.com",
    "shop.app",
    "twitter.com",
    "x.com",
    "tiktok.com",
    "linkedin.com",
    "reddit.com",
}


def should_skip_url(url):
    """Return True if the URL belongs to a domain we want to ignore."""
    domain = get_domain(url)
    for skip in SKIP_DOMAINS:
        if skip in domain:
            return True
    return False


# ── Helpers ────────────────────────────────────────────────────────────────


def load_progress():
    """Load set of already-processed store names and their status map."""
    if not os.path.exists(PROGRESS_CSV):
        return set(), {}
    df = pd.read_csv(PROGRESS_CSV)
    done = set(df["store_name"].astype(str).tolist())
    status_map = dict(zip(df["store_name"].astype(str), df["status"]))
    return done, status_map


def save_progress_row(store_name, status):
    """Append a single progress row to the progress file."""
    exists = os.path.exists(PROGRESS_CSV)
    with open(PROGRESS_CSV, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not exists:
            writer.writerow(["store_name", "status", "processed_at"])
        writer.writerow([store_name, status, datetime.now().isoformat()])


def save_result_row(
    store_name, website_url, google_ads_lib, meta_ads_lib, trustpilot_url, product_count
):
    """Append a result row to the output file."""
    exists = os.path.exists(OUTPUT_CSV)
    with open(OUTPUT_CSV, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not exists:
            writer.writerow(
                [
                    "store_name",
                    "website_url",
                    "google_ads_lib",
                    "meta_ads_lib",
                    "trustpilot_url",
                    "product_count",
                ]
            )
        writer.writerow(
            [
                store_name,
                website_url,
                google_ads_lib,
                meta_ads_lib,
                trustpilot_url,
                product_count if product_count is not None else "",
            ]
        )


def get_domain(url):
    """Extract domain.tld from a URL, stripping www if present."""
    parsed = urlparse(url)
    netloc = parsed.netloc or parsed.path
    netloc = netloc.split(":")[0]  # strip port
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return netloc


def count_shopify_products(domain):
    """Fetch Shopify product count via storefront JSON.
    Uses ?limit=250 and paginates up to 2 pages (500 products max) for accuracy.
    Returns integer count, or None if unavailable.
    """
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
    }
    for path in ("/products.json", "/collections/all/products.json"):
        total = 0
        try:
            for page in range(1, 3):  # max 2 pages = 500 products
                url = f"https://{domain}{path}?limit=250&page={page}"
                resp = requests.get(url, headers=headers, timeout=15)
                if resp.status_code != 200:
                    break
                data = resp.json()
                products = data.get("products", [])
                if not isinstance(products, list):
                    break
                count = len(products)
                total += count
                if count < 250:
                    return total
            if total > 0:
                return total
        except Exception:
            continue
    return None


def search_google(page, query, max_results=4):
    """Use Playwright (visible browser) to search Google and return result URLs."""
    try:
        page.goto(
            "https://www.google.com/", timeout=30000, wait_until="domcontentloaded"
        )
        page.wait_for_load_state("networkidle")
        time.sleep(random.uniform(0.8, 1.5))

        # Accept cookies if prompted (EU / cookie banner)
        try:
            cookie_btn = page.query_selector('button[aria-label*="Accept"]')
            if cookie_btn:
                cookie_btn.click()
                time.sleep(0.5)
        except Exception:
            pass

        # Find the search box (various selectors for robustness)
        for sel in ('textarea[name="q"]', 'input[name="q"]', '[title="Search"]'):
            try:
                box = page.query_selector(sel)
                if box:
                    box.click()
                    box.fill(query)
                    break
            except Exception:
                continue
        else:
            print("    [Could not find Google search box]")
            return []

        page.press(sel, "Enter")
        page.wait_for_load_state("networkidle")
        time.sleep(random.uniform(1.0, 2.0))

        # Extract organic result URLs
        urls = []
        for a in page.query_selector_all("a[jsname='UWckNb']"):
            href = a.get_attribute("href")
            if href and href.startswith("http"):
                urls.append(href)
                if len(urls) >= max_results:
                    break

        # Fallback selectors if the primary one misses
        if not urls:
            for a in page.query_selector_all("#search a[href]"):
                href = a.get_attribute("href")
                if href and href.startswith("http"):
                    urls.append(href)
                    if len(urls) >= max_results:
                        break

        return urls
    except Exception as e:
        print(f"    [Google search error: {e}]")
        return []


def page_contains_shopify(page, url):
    """Visit a URL with Playwright and return True if HTML contains 'shopify'."""
    try:
        page.goto(url, timeout=PAGE_VISIT_TIMEOUT_MS, wait_until="domcontentloaded")
        time.sleep(1)
        html_content = page.content().lower()
        return "shopify" in html_content
    except PlaywrightTimeout:
        print(f"      -> Timeout visiting {url}")
        return False
    except Exception as e:
        print(f"      -> Error visiting {url}: {e}")
        return False


def build_ads_urls(store_name, website_url):
    """Construct Meta Ads Library, Google Ads Transparency, and Trustpilot URLs."""
    domain = get_domain(website_url)
    meta = (
        f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=ALL"
        f"&is_targeted_country=false&media_type=all&q={store_name.replace(' ', '+')}"
        f"&search_type=keyword_unordered&sort_data[direction]=desc&sort_data[mode]=total_impressions"
    )
    google = f"https://adstransparency.google.com/?region=anywhere&domain={domain}"
    trustpilot = f"https://www.trustpilot.com/review/{domain}"
    return google, meta, trustpilot


# ── Main ───────────────────────────────────────────────────────────────────


def main():
    if not os.path.exists(INPUT_CSV):
        print(f"Input file not found: {INPUT_CSV}")
        sys.exit(1)

    df = pd.read_csv(INPUT_CSV, encoding="latin1")
    if "store_name" not in df.columns:
        print(f"Column 'store_name' not found in {INPUT_CSV}")
        sys.exit(1)

    store_names = df["store_name"].dropna().astype(str).unique().tolist()
    processed, _ = load_progress()
    remaining = [s for s in store_names if s not in processed]

    print(f"Total stores: {len(store_names)}")
    print(f"Already processed: {len(processed)}")
    print(f"Remaining to process: {len(remaining)}")
    print("-" * 60)

    if not remaining:
        print("Nothing left to process.")
        return

    with sync_playwright() as p:
        # VISIBLE browser with persistent context (saves cookies/login across runs)
        user_data_dir = os.path.join(os.path.dirname(__file__), "playwright_data")
        context = p.chromium.launch_persistent_context(
            user_data_dir,
            headless=False,
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.new_page()

        try:
            for idx, store_name in enumerate(remaining, start=1):
                print(f"[{idx}/{len(remaining)}] Searching: '{store_name}'")
                urls = search_google(page, store_name, max_results=MAX_URLS_TO_CHECK)
                time.sleep(random.uniform(1.5, 3.0))

                if not urls:
                    print("    No search results found. Skipping.")
                    save_progress_row(store_name, "no_search_results")
                    time.sleep(DELAY_BETWEEN_STORES_S)
                    continue

                found = False
                for url in urls:
                    if should_skip_url(url):
                        print(f"    Skipping (non-store): {url}")
                        continue
                    print(f"    Checking: {url}")
                    if page_contains_shopify(page, url):
                        print(f"      -> Shopify detected!")
                        google_ads, meta_ads, trustpilot = build_ads_urls(
                            store_name, url
                        )
                        domain = get_domain(url)
                        print(f"      -> Checking product count for {domain}...")
                        product_count = count_shopify_products(domain)
                        if product_count is not None:
                            print(f"      -> Products: {product_count}")
                        else:
                            print(f"      -> Could not fetch product count")
                        save_result_row(
                            store_name,
                            url,
                            google_ads,
                            meta_ads,
                            trustpilot,
                            product_count,
                        )
                        save_progress_row(store_name, "shopify_found")
                        found = True
                        break
                    time.sleep(DELAY_BETWEEN_VISITS_S)

                if not found:
                    print("    -> Shopify not found in first 4 URLs.")
                    save_progress_row(store_name, "not_found")

                time.sleep(DELAY_BETWEEN_STORES_S)
        finally:
            context.close()

    print("-" * 60)
    print("Done. Check:")
    print(f"  Results -> {OUTPUT_CSV}")
    print(f"  Progress -> {PROGRESS_CSV}")


if __name__ == "__main__":
    main()
