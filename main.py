import os
import re
import hashlib
import xml.etree.ElementTree as ET
import requests
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from dotenv import load_dotenv

load_dotenv(override=True)

DISCORD_WEBHOOK_URL = (os.getenv("DISCORD_WEBHOOK_URL") or "").strip()
TICKETMASTER_API_KEY = (os.getenv("TICKETMASTER_API_KEY") or "").strip()
SERPER_API_KEY = (os.getenv("SERPER_API_KEY") or "").strip()
SUPABASE_URL = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
SUPABASE_KEY = (os.getenv("SUPABASE_KEY") or "").strip()

UA = {"User-Agent": "Mozilla/5.0 (compatible; PresaleSignupBot/2.0)"}

SIGNUP_DOMAINS = [
    "laylo.com", "signup.seated.com", "app.seated.com", "seated.com",
    "livemu.sc", "signup.ticketmaster", "verifiedfan.ticketmaster",
    "presale.", "register.", "rsvp.", "fans.ticketmaster"
]

EXCLUDE_PATHS = [
    "https://laylo.com", "https://www.laylo.com", "https://laylo.com/events",
    "https://signup.seated.com", "https://www.seated.com", "https://app.seated.com"
]

def parse_iso(dt_str):
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    except Exception:
        return None

def is_valid_signup_url(url):
    if not url or not url.startswith("http"):
        return False
    clean = url.split("?")[0].rstrip("/").lower()
    if clean in EXCLUDE_PATHS:
        return False
    return any(d in clean for d in SIGNUP_DOMAINS)

def extract_signup_urls(text):
    if not text:
        return []
    found = re.findall(r'https?://[^\s\'"<>)\]]+', text)
    return [u.rstrip(".,;)") for u in found if is_valid_signup_url(u)]

def scan_reddit_social_drops():
    """Fetches fresh presale/signup links posted on major music subreddits (mirrors X/IG/TikTok/FB drops)."""
    subreddits = ["Concerts", "popheads", "indieheads", "hiphopheads", "Music"]
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=48)).timestamp()
    results = []
    seen = set()

    for sub in subreddits:
        url = "https://www.reddit.com/r/" + sub + "/new.json?limit=50"
        try:
            r = requests.get(url, headers=UA, timeout=10)
            if r.status_code != 200:
                continue
            for child in r.json().get("data", {}).get("children", []):
                post = child.get("data", {})
                if post.get("created_utc", 0) < cutoff:
                    continue
                title = (post.get("title") or "").strip()
                body = (post.get("selftext") or "") + " " + (post.get("url") or "")
                if not any(k in (title + " " + body).lower() for k in ["presale", "pre-sale", "signup", "sign up", "register", "laylo", "seated", "rsvp"]):
                    continue
                for link in extract_signup_urls(body):
                    clean = link.split("?")[0].rstrip("/")
                    if clean in seen:
                        continue
                    seen.add(clean)
                    results.append({"name": title[:95], "link": clean})
        except Exception:
            continue
    return results

def scan_serper_social_and_web():
    """Searches public X, Instagram, Facebook, TikTok, Reddit, Laylo, and Seated (free-tier compatible)."""
    if not SERPER_API_KEY:
        return []
    queries = [
        "laylo.com/m/ presale tour 2026 2027",
        "signup.seated.com presale tour 2026 2027",
        "instagram laylo presale signup tour 2026 2027",
        "twitter OR x.com seated presale signup 2026 2027",
        "tiktok presale signup laylo seated 2026 2027",
        "facebook presale registration tour 2026 2027",
        "reddit presale signup laylo seated 2026 2027",
    ]
    results = []
    seen = set()

    for q in queries:
        try:
            r = requests.post(
                "https://google.serper.dev/search",
                headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
                json={"q": q, "num": 20},
                timeout=12
            )
            if r.status_code != 200:
                continue
            for item in r.json().get("organic", []):
                title = (item.get("title") or "").strip()
                link = (item.get("link") or "").split("?")[0].rstrip("/")
                snippet = item.get("snippet") or ""

                # Check the result URL first, then any embedded signup URL in the snippet
                candidates = []
                if is_valid_signup_url(link):
                    candidates.append(link)
                candidates.extend(extract_signup_urls(snippet))

                for c in candidates:
                    clean = c.split("?")[0].rstrip("/")
                    if clean in seen:
                        continue
                    seen.add(clean)
                    results.append({"name": title[:95] if title else clean.split("/")[-1], "link": clean})
        except Exception:
            continue
    return results

def scan_tour_announcement_feeds():
    """Extracts direct Seated/Laylo/Registration links from tour announcement RSS feeds (last 48h)."""
    feeds = [
        "https://consequence.net/category/tour-dates/feed/",
        "https://www.brooklynvegan.com/category/tour-dates/feed/",
        "
