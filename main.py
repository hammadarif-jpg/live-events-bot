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

UA = {"User-Agent": "Mozilla/5.0 (compatible; PresaleSignupBot/3.0)"}

SIGNUP_DOMAINS = [
    "laylo.com", "signup.seated.com", "app.seated.com", "seated.com",
    "livemu.sc", "signup.ticketmaster", "verifiedfan.ticketmaster",
    "presale.", "register.", "rsvp.", "fans.ticketmaster"
]

EXCLUDE_PATHS = [
    "https://laylo.com", "https://www.laylo.com", "https://laylo.com/events",
    "https://signup.seated.com", "https://www.seated.com", "https://app.seated.com"
]

SPACE = chr(32)
NL = chr(10)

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
    found = re.findall(r"https?://[^\s<>]+", text)
    cleaned = []
    for u in found:
        u = u.strip(".,;)('\"")
        if is_valid_signup_url(u):
            cleaned.append(u)
    return cleaned

def scan_reddit_social_drops():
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
                body = SPACE.join([(post.get("selftext") or ""), (post.get("url") or "")])
                low_text = SPACE.join([title, body]).lower()
                if not any(k in low_text for k in ["presale", "pre-sale", "signup", "sign up", "register", "laylo", "seated", "rsvp"]):
                    continue
                for link in extract_signup_urls(body):
                    clean = link.split("?")[0].rstrip("/")
                    if clean in seen:
                        continue
