import csv
import json
import os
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
DELAY_BETWEEN_SEARCHES_S = 2.0
DELAY_BETWEEN_STORES_S = 1.0

# Headers used for Startpage search
SEARCH_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.5",
    "Accept-Encoding": "gzip, deflate, br",
    "DNT": "1",
    "Connection": "keep-alive",
}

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
    # Also skip if the URL path suggests it's not a homepage/product page
    # by checking if domain itself is in the skip list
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
                product_count,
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
    """Fetch /collections/all/products.json and return product count."""
    try:
        url = f"https://{domain}/collections/all/products.json"
        resp = requests.get(url, headers=SEARCH_HEADERS, timeout=15)
        if resp.status_code != 200:
            return None
        data = resp.json()
        products = data.get("products", [])
        return len(products)
    except Exception:
        return None


def search_startpage(query, max_results=4):
    """Return a list of result URLs from Startpage search."""
    try:
        url = f"https://www.startpage.com/sp/search?q={quote_plus(query)}"
        resp = requests.get(url, headers=SEARCH_HEADERS, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        articles = soup.find_all("div", class_="result")
        urls = []
        for art in articles[:max_results]:
            a = art.find("a")
            if a:
                href = a.get("href")
                if href and href.startswith("http"):
                    urls.append(href)
        return urls
    except Exception as e:
        print(f"    [Startpage search error: {e}]")
        return []


def page_contains_shopify(page, url):
    """Visit a URL with Playwright and return True if HTML contains 'shopify'."""
    try:
        page.goto(url, timeout=PAGE_VISIT_TIMEOUT_MS, wait_until="domcontentloaded")
        # Small extra wait for any JS-rendered content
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
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        )
        page = context.new_page()

        try:
            for idx, store_name in enumerate(remaining, start=1):
                print(f"[{idx}/{len(remaining)}] Searching: '{store_name}'")
                urls = search_startpage(store_name, max_results=MAX_URLS_TO_CHECK)
                time.sleep(DELAY_BETWEEN_SEARCHES_S)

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
            browser.close()

    print("-" * 60)
    print("Done. Check:")
    print(f"  Results -> {OUTPUT_CSV}")
    print(f"  Progress -> {PROGRESS_CSV}")


if __name__ == "__main__":
    main()
