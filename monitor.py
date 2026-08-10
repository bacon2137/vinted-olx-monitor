#!/usr/bin/env python3
"""Monitor Vinted.pl and OLX.pl for new listings and send Ntfy notifications."""

import json
import hashlib
import os
import re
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
    payload = {"topic": topic, "title": title, "message": message}
    if url:
        payload["click"] = url
        payload["actions"] = [{"action": "view", "label": "Open", "url": url}]
    resp = requests.post(
        "https://ntfy.sh",
        json=payload,
    )
    resp.raise_for_status()


def make_id(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()


# --- Vinted Scraper ---

def get_vinted_session_cookie():
    """Get a fresh Vinted session by visiting the site."""
    session = requests.Session()
    session.headers.update(HEADERS)
    # Visit the main page to get session cookies
    resp = session.get("https://www.vinted.pl", allow_redirects=True)
    return session


def search_vinted(query: str, min_price=None, max_price=None) -> list[dict]:
    """Search Vinted.pl using their web catalog API."""
    session = get_vinted_session_cookie()
    time.sleep(1)

    params = {
        "search_text": query,
        "order": "newest_first",
        "per_page": 20,
    }
    if min_price:
        params["price_from"] = min_price
    if max_price:
        params["price_to"] = max_price

    # Try the catalog API with the session cookies we got
    url = "https://www.vinted.pl/api/v2/catalog/items"
    try:
        resp = session.get(url, params=params)
        if resp.status_code == 401 or resp.status_code == 403:
            # Try alternative: scrape the HTML search page
            print(f"[Vinted] API blocked ({resp.status_code}), trying HTML scrape...")
            return search_vinted_html(session, query, min_price, max_price)
        resp.raise_for_status()
        data = resp.json()
    except requests.exceptions.HTTPError as e:
        print(f"[Vinted] API error, trying HTML: {e}")
        return search_vinted_html(session, query, min_price, max_price)
    except Exception as e:
        print(f"[Vinted] Error: {e}")
        return []

    listings = []
    for item in data.get("items", []):
        listings.append({
            "title": item.get("title", ""),
            "price": f"{item.get('price', '')} {item.get('currency', 'PLN')}",
            "url": item.get("url", f"https://www.vinted.pl/items/{item.get('id', '')}"),
        })
    return listings


def search_vinted_html(session, query: str, min_price=None, max_price=None) -> list[dict]:
    """Fallback: scrape Vinted search results HTML page."""
    params = {"search_text": query, "order": "newest_first"}
    if min_price:
        params["price_from"] = min_price
    if max_price:
        params["price_to"] = max_price

    url = "https://www.vinted.pl/catalog"
    try:
        resp = session.get(url, params=params)
        resp.raise_for_status()
    except Exception as e:
        print(f"[Vinted] HTML scrape failed: {e}")
        return []

    # Try to extract items from embedded JSON in the page
    listings = []

    # Vinted embeds catalog data in script tags
    soup = BeautifulSoup(resp.text, "html.parser")

    # Look for JSON data in script tags
    for script in soup.find_all("script"):
        text = script.string or ""
        if "catalogItems" in text or "items" in text:
            # Try to extract JSON
            match = re.search(r'"items"\s*:\s*(\[.*?\])', text)
            if match:
                try:
                    items = json.loads(match.group(1))
                    for item in items:
                        listings.append({
                            "title": item.get("title", ""),
                            "price": f"{item.get('price', '')}",
                            "url": item.get("url", item.get("path", "")),
                        })
                except json.JSONDecodeError:
                    pass

    # Also try finding item cards in HTML
    if not listings:
        for link in soup.select("a[data-testid*='overlay-link']"):
            href = link.get("href", "")
            if "/items/" not in href:
                continue
            if not href.startswith("http"):
                href = "https://www.vinted.pl" + href

            # Title and price are in the title/alt attributes
            full_title = link.get("title", "")
            # Format: "Przewijak Leander, Marka: Leander, Stan: Bardzo dobry, 345.00 zł, ..."
            parts = [p.strip() for p in full_title.split(",")]
            title = parts[0] if parts else "?"
            price = "?"
            for part in parts:
                if "zł" in part:
                    price = part.strip()
                    break

            listings.append({
                "title": title,
                "price": price,
                "url": href,
            })

    return listings


# --- OLX Scraper ---

def search_olx(query: str, min_price=None, max_price=None) -> list[dict]:
    """Search OLX.pl using their internal API."""
    # OLX has a public-facing API for search
    session = requests.Session()
    session.headers.update({
        "User-Agent": HEADERS["User-Agent"],
        "Accept": "application/json",
    })

    # Try the OLX API endpoint
    params = {
        "offset": 0,
        "limit": 20,
        "query": query,
        "sort_by": "created_at:desc",
    }
    if min_price:
        params["filter_refiners"] = f"spell_checker,price_from:{min_price}"
    if max_price:
        params["filter_refiners"] = f"spell_checker,price_to:{max_price}"

    # OLX mobile API
    api_url = "https://www.olx.pl/api/v1/offers/"
    api_params = {
        "offset": 0,
        "limit": 20,
        "query": query,
        "sort_by": "created_at:desc",
    }
    if max_price:
        api_params["filter_float_price:to"] = max_price
    if min_price:
        api_params["filter_float_price:from"] = min_price

    try:
        resp = session.get(api_url, params=api_params)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"[OLX] API error: {e}")
        # Fallback to HTML with cookies
        return search_olx_html(query, min_price, max_price)

    listings = []
    for item in data.get("data", []):
        title = item.get("title", "")
        url = item.get("url", "")
        price = "?"
        for param in item.get("params", []):
            if param.get("key") == "price":
                price = param.get("value", {}).get("label", "?")
                break
        listings.append({"title": title, "price": price, "url": url})

    return listings


def search_olx_html(query: str, min_price=None, max_price=None) -> list[dict]:
    """Fallback: scrape OLX HTML with cookies."""
    cookies_str = os.environ.get("OLX_COOKIES", "")

    session = requests.Session()
    session.headers.update(HEADERS)

    if cookies_str:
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
        print(f"[OLX] HTML scrape failed: {e}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    listings = []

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
    failed_searches = []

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

        if len(listings) == 0:
            failed_searches.append(f"- {name} ({platform})")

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
                time.sleep(0.5)  # Rate limit for ntfy
            except Exception as e:
                print(f"  ✗ Notification failed: {e}")

        time.sleep(2)  # Be polite between searches

    # Alert if a scraper returned 0 results (possible cookie/auth issue)
    if failed_searches:
        alert_msg = "Scrapers zwrocily 0 wynikow:\n" + "\n".join(failed_searches)
        alert_msg += "\n\nMozliwe ze cookies wygasly. Odswiez je!"
        try:
            notify(topic, "⚠️ Scraper moze nie dzialac", alert_msg)
        except Exception:
            pass

    save_seen(seen)
    print(f"\nDone. {new_count} new listings found.")


if __name__ == "__main__":
    main()
