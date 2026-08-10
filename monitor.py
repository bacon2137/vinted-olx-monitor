#!/usr/bin/env python3
"""Monitor Vinted.pl and OLX.pl for new listings and send Ntfy notifications."""

import json
import hashlib
import os
import time
from pathlib import Path
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).parent
CONFIG_PATH = BASE_DIR / "config.json"
SEEN_PATH = BASE_DIR / "data" / "seen.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
}


def load_config():
    with open(CONFIG_PATH) as f:
        return json.load(f)


def load_seen():
    if SEEN_PATH.exists():
        with open(SEEN_PATH) as f:
            return json.load(f)
    return {}


def save_seen(seen):
    with open(SEEN_PATH, "w") as f:
        json.dump(seen, f, indent=2)


def notify(topic: str, title: str, message: str, url: str = None):
    """Send notification via ntfy.sh."""
    data = message.encode("utf-8")
    headers = {"Title": title}
    if url:
        headers["Click"] = url
        headers["Actions"] = f"view, Open, {url}"
    resp = requests.post(
        f"https://ntfy.sh/{topic}",
        data=data,
        headers=headers,
    )
    resp.raise_for_status()


def make_id(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()


# --- Vinted Scraper ---

def search_vinted(query: str, min_price=None, max_price=None) -> list[dict]:
    """Search Vinted.pl and return listings."""
    cookies_str = os.environ.get("VINTED_COOKIES", "")
    if not cookies_str:
        print("[Vinted] WARNING: No VINTED_COOKIES env var set")
        return []

    session = requests.Session()
    session.headers.update(HEADERS)

    # Parse cookies from string
    for cookie in cookies_str.split("; "):
        if "=" in cookie:
            key, val = cookie.split("=", 1)
            session.cookies.set(key.strip(), val.strip())

    params = {
        "search_text": query,
        "order": "newest_first",
        "per_page": 20,
    }
    if min_price:
        params["price_from"] = min_price
    if max_price:
        params["price_to"] = max_price

    url = "https://www.vinted.pl/api/v2/catalog/items"

    try:
        resp = session.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"[Vinted] Error fetching results for '{query}': {e}")
        return []

    listings = []
    for item in data.get("items", []):
        listings.append({
            "title": item.get("title", ""),
            "price": f"{item.get('price', '')} {item.get('currency', 'PLN')}",
            "url": item.get("url", f"https://www.vinted.pl/items/{item.get('id', '')}"),
        })
    return listings


# --- OLX Scraper ---

def search_olx(query: str, min_price=None, max_price=None) -> list[dict]:
    """Search OLX.pl and return listings."""
    cookies_str = os.environ.get("OLX_COOKIES", "")
    if not cookies_str:
        print("[OLX] WARNING: No OLX_COOKIES env var set")
        return []

    session = requests.Session()
    session.headers.update(HEADERS)

    # Parse cookies from string
    for cookie in cookies_str.split("; "):
        if "=" in cookie:
            key, val = cookie.split("=", 1)
            session.cookies.set(key.strip(), val.strip())

    encoded = quote_plus(query)
    url = f"https://www.olx.pl/oferty/q-{encoded}/"

    params = {}
    if min_price:
        params["search[filter_float_price:from]"] = min_price
    if max_price:
        params["search[filter_float_price:to]"] = max_price

    try:
        resp = session.get(url, params=params)
        resp.raise_for_status()
    except Exception as e:
        print(f"[OLX] Error fetching results for '{query}': {e}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    listings = []

    # OLX listing cards
    for card in soup.select("[data-cy='l-card']"):
        link_el = card.select_one("a")
        title_el = card.select_one("h6")
        price_el = card.select_one("[data-testid='ad-price']")

        if not link_el or not title_el:
            continue

        href = link_el.get("href", "")
        if href.startswith("/"):
            href = "https://www.olx.pl" + href

        listings.append({
            "title": title_el.get_text(strip=True),
            "price": price_el.get_text(strip=True) if price_el else "?",
            "url": href,
        })

    return listings


# --- Main ---

def main():
    config = load_config()
    seen = load_seen()
    topic = config["ntfy_topic"]
    new_count = 0

    for search in config["searches"]:
        name = search["name"]
        platform = search["platform"]
        query = search["query"]
        min_price = search.get("min_price")
        max_price = search.get("max_price")

        print(f"[{platform.upper()}] Searching: {query}")

        if platform == "vinted":
            listings = search_vinted(query, min_price, max_price)
        elif platform == "olx":
            listings = search_olx(query, min_price, max_price)
        else:
            print(f"  Unknown platform: {platform}")
            continue

        print(f"  Found {len(listings)} listings")

        for listing in listings:
            lid = make_id(listing["url"])
            if lid in seen:
                continue

            seen[lid] = {
                "title": listing["title"],
                "url": listing["url"],
                "search": name,
            }
            new_count += 1

            # Send notification
            title = f"🆕 {name}"
            message = f"{listing['title']}\n💰 {listing['price']}"
            try:
                notify(topic, title, message, url=listing["url"])
                print(f"  ✓ Notified: {listing['title'][:50]}")
            except Exception as e:
                print(f"  ✗ Notification failed: {e}")

        time.sleep(2)  # Be polite between searches

    save_seen(seen)
    print(f"\nDone. {new_count} new listings found.")


if __name__ == "__main__":
    main()
