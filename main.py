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
SUPABASE_URL = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
SUPABASE_KEY = (os.getenv("SUPABASE_KEY") or "").strip()

# Official tour announcement feeds that publish Seated, Laylo, Ticketmaster & Live Nation signup links on announcement day
TOUR_NEWS_FEEDS = [
    "https://consequence.net/category/tour-dates/feed/",
    "https://www.brooklynvegan.com/category/tour-dates/feed/",
    "https://www.stereogum.com/category/tour-dates/feed/",
    "https://www.nme.com/news/music/feed"
]

SIGNUP_KEYWORDS = [
    "presale", "pre-sale", "sign up", "signup", "register", "registration",
    "fan club", "fanclub", "verified fan", "seated", "laylo", "artist presale",
    "tickets go on sale", "announces tour", "world tour", "north american tour", "uk tour"
]

EXCLUDE_JUNK = [
    "parking", "lounge access", "hospitality", "merch bundle", "vip upgrade",
    "soundcheck upgrade", "meet & greet upgrade", "hotel package", "tribute",
    "candlelight", "orchestra"
]

def parse_iso(dt_str):
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    except Exception:
        return None

def extract_url_from_text(text):
    """Finds direct Seated, Laylo, Ticketmaster, or Live Nation signup URLs inside text/descriptions."""
    if not text:
        return ""
    urls = re.findall(r'https?://[^\s\'"<>)\]]+', text)
    priority_domains = ["seated.com", "laylo.com", "signup.", "presale", "livenation.com", "ticketmaster.com"]
    for dom in priority_domains:
        for u in urls:
            if dom in u.lower():
                return u.rstrip(".,;")
    return urls[0].rstrip(".,;") if urls else ""

def get_pre_onsale_ticketmaster_livenation():
    """Finds newly listed Ticketmaster & Live Nation tours BEFORE any presale or public sale has opened."""
    if not TICKETMASTER_API_KEY:
        print("Missing TICKETMASTER_API_KEY")
        return []

    now_utc = datetime.now(timezone.utc)
    # Only look for events happening in the future where sales haven't opened yet
    event_start_min = (now_utc + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    max_presale_window = now_utc + timedelta(days=30)

    results = []
    seen_tours = set()

    for country in ["US", "GB", "CA", "AU"]:
        params = {
            "apikey": TICKETMASTER_API_KEY,
            "countryCode": country,
            "classificationName": "Music",
            "startDateTime": event_start_min,
            "sort": "date,asc",
            "size": 200
        }
        try:
            r = requests.get("https://app.ticketmaster.com/discovery/v2/events.json", params=params, timeout=15)
            if r.status_code != 200:
                continue

            for ev in r.json().get("_embedded", {}).get("events", []):
                ev_name = ev.get("name", "")
                if any(bad in ev_name.lower() for bad in EXCLUDE_JUNK):
                    continue

                sales = ev.get("sales", {})
                pub_start = parse_iso(sales.get("public", {}).get("startDateTime"))
                presales = sales.get("presales", [])

                # RULE 1: Reject if public sale has ALREADY started or is missing
                if not pub_start or pub_start <= now_utc:
                    continue

                # RULE 2: Reject if ANY presale has ALREADY started (we only want pre-onsale registration windows)
                if any(parse_iso(p.get("startDateTime")) and parse_iso(p.get("startDateTime")) <= now_utc for p in presales):
                    continue

                # Find upcoming presales within next 30 days
                upcoming_presales = []
                for p in presales:
                    p_name = p.get("name", "Presale")
                    if any(bad in p_name.lower() for bad in EXCLUDE_JUNK):
                        continue
                    ps = parse_iso(p.get("startDateTime"))
                    if ps and now_utc < ps <= max_presale_window:
                        direct_u = p.get("url") or extract_url_from_text(p.get("description", ""))
                        upcoming_presales.append((ps, p_name, direct_u))

                if not upcoming_presales and pub_start > max_presale_window:
                    continue

                attractions = ev.get("_embedded", {}).get("attractions", [])
                artist = attractions[0].get("name") if attractions else ev_name
                artist_key = artist.lower().strip() + "_" + country.lower()
                if artist_key in seen_tours:
                    continue
                seen_tours.add(artist_key)

                # Check artist external links for Seated / Laylo / Fan Club signup pages
                artist_signup_url = ""
                if attractions:
                    ext = attractions[0].get("externalLinks", {})
                    for k in ["homepage", "instagram", "twitter"]:
                        for item in ext.get(k, []):
                            u = item.get("url", "")
                            if any(d in u.lower() for d in ["seated.com", "laylo.com", "signup", "register", "fanclub"]):
                                artist_signup_url = u
                                break
                        if artist_signup_url:
                            break

                venues = ev.get("_embedded", {}).get("venues", [])
                v = venues[0] if venues else {}
                city = (v.get("city", {}).get("name", "") + ", " + country).strip(", ")
                venue_name = v.get("name", "")

                upcoming_presales.sort(key=lambda x: x[0])
                if upcoming_presales:
                    ps_dt, ps_name, ps_url = upcoming_presales[0]
                    reg_link = ps_url or artist_signup_url or ev.get("url", "")
                    timing = "Registration Open Now | Presale (" + ps_name + ") Starts: " + ps_dt.strftime("%b %d, %H:%M UTC")
                    source_tag = "Ticketmaster / Live Nation Presale"
                else:
                    reg_link = artist_signup_url or ev.get("url", "")
                    timing = "Pre-Onsale Window | Public Sale Starts: " + pub_start.strftime("%b %d, %H:%M UTC")
                    source_tag = "Ticketmaster / Live Nation Upcoming"

                if not reg_link:
                    continue

                date_id = (upcoming_presales[0][0] if upcoming_presales else pub_start).strftime("%Y%m%d")
                results.append({
                    "id": "pre_" + hashlib.sha256((artist_key + "_" + date_id).encode()).hexdigest()[:16],
                    "artist": artist,
                    "platform": source_tag,
                    "location": city + (" | " + venue_name[:28] if venue_name else ""),
                    "timing": timing,
                    "signup_url": reg_link,
                    "event_url": ev.get("url", reg_link)
                })
        except Exception as e:
            print("TM/LN fetch error:", country, e)

    print("Pre-onsale TM/LN opportunities found:", len(results))
    return results

def get_newly_announced_tour_signups():
    """Scans tour announcement feeds from the last 48h to catch Seated, Laylo & Fan-Club signups on announcement day."""
    now_utc = datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(hours=48)
    results = []
    seen_links = set()

    headers = {"User-Agent": "Mozilla/5.0 (compatible; TourSignupRadar/1.0)"}

    for feed_url in TOUR_NEWS_FEEDS:
        try:
            r = requests.get(feed_url, headers=headers, timeout=12)
            if r.status_code != 200:
                continue

            root = ET.fromstring(r.content)
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                pub_raw = (item.findtext("pubDate") or "").strip()
                desc = (item.findtext("description") or "") + " " + (item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or "")
                article_link = (item.findtext("link") or "").strip()

                if not title or not pub_raw:
                    continue

                try:
                    pub_dt = parsedate_to_datetime(pub_raw)
                    if pub_dt.tzinfo is None:
                        pub_dt = pub_dt.replace(tzinfo=timezone.utc)
                except Exception:
                    continue

                # Only tours announced in the last 48 hours
                if pub_dt < cutoff:
                    continue

                combined_low = (title + " " + desc).lower()
                if not any(k in combined_low for k in SIGNUP_KEYWORDS):
                    continue

                # Extract direct Seated, Laylo, Ticketmaster, or Live Nation registration URL from the announcement
                direct_signup = extract_url_from_text(desc)
                final_url = direct_signup if direct_signup else article_link
                if not final_url or final_url in seen_links:
                    continue
                seen_links.add(final_url)

                platform = "Official Tour Announcement"
                if "seated.com" in final_url.lower():
                    platform = "Seated Registration"
                elif "laylo.com" in final_url.lower():
                    platform = "Laylo RSVP Signup"
                elif "ticketmaster.com" in final_url.lower():
                    platform = "Ticketmaster Presale Signup"
                elif "livenation.com" in final_url.lower():
                    platform = "Live Nation Presale Signup"

                uid = hashlib.sha256(final_url.encode()).hexdigest()[:16]
                results.append({
                    "id": "ann_" + uid,
                    "artist": title[:95],
                    "platform": platform,
                    "location": "Newly Announced Tour",
                    "timing": "Announced: " + pub_dt.strftime("%b %d, %H:%M UTC") + " (Register Before Onsale)",
                    "signup_url": final_url,
                    "event_url": article_link
                })
        except Exception as e:
            print("Feed error:", feed_url, e)

    print("Newly announced tour signups found:", len(results))
    return results

def filter_unseen(items):
    if not SUPABASE_URL or not SUPABASE_KEY:
        return items[:10]

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": "Bearer " + SUPABASE_KEY,
        "Content-Type": "application/json",
        "Prefer": "resolution=ignore-duplicates"
    }
    fresh = []
    for it in items:
        ev_id = it["id"]
        try:
            check = requests.get(
                SUPABASE_URL + "/rest/v1/seen_events?event_id=eq." + requests.utils.quote(ev_id) + "&select=event_id",
                headers=headers,
                timeout=8
            )
            if check.status_code == 200 and len(check.json()) > 0:
                continue

            requests.post(
                SUPABASE_URL + "/rest/v1/seen_events",
                headers=headers,
                json={"event_id": ev_id, "artist": it["artist"][:150], "url": it["signup_url"][:400]},
                timeout=8
            )
            fresh.append(it)
        except Exception as e:
            print("Supabase error:", e)
            fresh.append(it)

    return fresh

def send_discord_alert(title, items, color):
    if not DISCORD_WEBHOOK_URL or not items:
        return
    lines = []
    for idx, it in enumerate(items[:10], 1):
        l1 = "**" + str(idx) + ". " + it["artist"] + "**"
        l2 = "   Platform: `" + it["platform"] + "` | `" + it["location"] + "`"
        l3 = "   " + it["timing"]
        if it["signup_url"] != it["event_url"] and it["event_url"]:
            l4 = "   [Direct Signup / Registration Link](" + it["signup_url"] + ")  |  [Source / Event Details](" + it["event_url"] + ")"
        else:
            l4 = "   [Direct Signup / Registration Link](" + it["signup_url"] + ")"
        lines.append(l1 + chr(10) + l2 + chr(10) + l3 + chr(10) + l4)

    payload = {
        "embeds": [{
            "title": title,
            "description": (chr(10) + chr(10)).join(lines),
            "color": color,
            "footer": {"text": "Pre-Onsale Tour & Signup Radar - " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
        }]
    }
    r = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=12)
    print("Discord post status:", title, r.status_code)

def run():
    print("Scanning for newly announced tours & pre-onsale registration windows...")

    # 1. Newly Announced Tours (Seated, Laylo, Fan Club & Official Announcements)
    announced = get_newly_announced_tour_signups()
    new_announced = filter_unseen(announced)
    print("New tour announcements to post:", len(new_announced))
    if new_announced:
        send_discord_alert("NEWLY ANNOUNCED TOURS: SIGNUP & REGISTRATION OPEN!", new_announced, color=10181046)

    # 2. Ticketmaster & Live Nation Pre-Onsale Windows (Before tickets go on sale)
    pre_onsale = get_pre_onsale_ticketmaster_livenation()
    new_pre_onsale = filter_unseen(pre_onsale)
    print("New pre-onsale TM/LN signups to post:", len(new_pre_onsale))
    if new_pre_onsale:
        send_discord_alert("UPCOMING PRESALE SIGNUPS (BEFORE ONSALE)!", new_pre_onsale, color=3066993)

    if not new_announced and not new_pre_onsale:
        print("No new pre-onsale signup opportunities found this hour.")

if __name__ == "__main__":
    run()
