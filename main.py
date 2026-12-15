import os
import requests
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv

load_dotenv(override=True)

DISCORD_WEBHOOK_URL = (os.getenv("DISCORD_WEBHOOK_URL") or "").strip()
TICKETMASTER_API_KEY = (os.getenv("TICKETMASTER_API_KEY") or "").strip()
SUPABASE_URL = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
SUPABASE_KEY = (os.getenv("SUPABASE_KEY") or "").strip()

HOT_RESALE_ARTISTS = [
    "taylor swift", "drake", "coldplay", "oasis", "stray kids", "gracie abrams",
    "bruno mars", "the weeknd", "sabrina carpenter", "bad bunny", "morgan wallen",
    "olivia rodrigo", "billie eilish", "kendrick lamar", "lady gaga", "post malone",
    "ed sheeran", "beyonce", "beyoncé", "ariana grande", "travis scott", "dua lipa",
    "tame impala", "eminem", "metallica", "zach bryan", "noah kahan", "charli xcx",
    "chappell roan", "fred again", "adele", "sza", "tate mcrae", "tyler, the creator",
    "playboi carti", "sleep token", "deftones", "linkin park", "blackpink", "bts",
    "harry styles", "lana del rey", "cardi b", "nicki minaj", "justin bieber",
    "shawn mendes", "twenty one pilots", "my chemical romance", "fall out boy",
    "green day", "radiohead", "system of a down", "tool", "iron maiden", "ac/dc",
    "rolling stones", "u2", "bruce springsteen", "elton john", "billy joel",
    "luke combs", "chris stapleton", "jelly roll", "mitski", "laufey",
    "conan gray", "benson boone", "teddy swims", "hozier", "p!nk", "pink",
    "billy strings", "phoebe bridgers", "diljit dosanjh", "karan aujla"
]

HOT_PRESALE_KEYWORDS = [
    "artist presale", "verified fan", "fan club", "fanclub", "signup",
    "register", "spotify", "amex", "american express", "citi", "chase",
    "live nation", "ticketmaster presale", "album presale"
]

LOW_VALUE_ADDONS = [
    "parking", "lounge access", "hospitality", "merch bundle", "vip",
    "soundcheck upgrade", "meet & greet upgrade", "hotel package"
]

def parse_iso(dt_str):
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    except Exception:
        return None

def extract_signup_link(ev, presale_url):
    """Extracts direct presale signup link (Laylo/Seated/Artist Signup) if present."""
    if presale_url and presale_url.startswith("http"):
        return presale_url

    attractions = ev.get("_embedded", {}).get("attractions", [])
    if attractions:
        ext = attractions[0].get("externalLinks", {})
        for key in ["homepage", "instagram", "twitter", "wiki"]:
            for item in ext.get(key, []):
                u = item.get("url", "")
                if "laylo.com" in u or "seated.com" in u or "signup" in u or "presale" in u:
                    return u
        # Fallback to artist official homepage for tour signup
        hp = ext.get("homepage", [])
        if hp and hp[0].get("url"):
            return hp[0]["url"]

    return ev.get("url", "")

def get_todays_upcoming_drops():
    if not TICKETMASTER_API_KEY:
        print("Missing TICKETMASTER_API_KEY")
        return [], []

    now_utc = datetime.now(timezone.utc)
    # Only look for presales/onsales starting strictly in the FUTURE (next 21 days)
    future_limit = now_utc + timedelta(days=21)
    now_str = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    hot_list = []
    general_list = []
    seen = set()

    for country in ["US", "GB", "CA", "AU", "DE"]:
        params = {
            "apikey": TICKETMASTER_API_KEY,
            "countryCode": country,
            "classificationName": "Music",
            "onsaleStartDateTime": now_str,
            "sort": "onSaleStartDate,asc",
            "size": 200
        }
        try:
            r = requests.get("https://app.ticketmaster.com/discovery/v2/events.json", params=params, timeout=15)
            if r.status_code != 200:
                continue

            for ev in r.json().get("_embedded", {}).get("events", []):
                ev_id = ev.get("id")
                if not ev_id or ev_id in seen:
                    continue

                ev_name = ev.get("name", "")
                if any(bad in ev_name.lower() for bad in LOW_VALUE_ADDONS):
                    continue

                sales = ev.get("sales", {})
                pub_start = parse_iso(sales.get("public", {}).get("startDateTime"))
                presales = sales.get("presales", [])

                # STRICT FUTURE ONLY: presale start MUST be > now_utc and within 21 days
                future_presales = []
                for p in presales:
                    p_name = p.get("name", "Presale")
                    p_low = p_name.lower()
                    if any(bad in p_low for bad in LOW_VALUE_ADDONS):
                        continue

                    ps = parse_iso(p.get("startDateTime"))
                    if ps and now_utc < ps <= future_limit:
                        is_hot_ps = any(k in p_low for k in HOT_PRESALE_KEYWORDS)
                        future_presales.append((ps, p_name, p.get("url") or "", is_hot_ps))

                has_fresh_pub = pub_start and (now_utc < pub_start <= future_limit)
                if not future_presales and not has_fresh_pub:
                    continue

                seen.add(ev_id)
                attractions = ev.get("_embedded", {}).get("attractions", [])
                artist = attractions[0].get("name") if attractions else ev_name
                artist_low = artist.lower().strip()

                venues = ev.get("_embedded", {}).get("venues", [])
                v = venues[0] if venues else {}
                venue_name = v.get("name", "")
                city_name = v.get("city", {}).get("name", "")
                location = (city_name + ", " + country).strip(", ")

                is_hot_artist = any(a in artist_low for a in HOT_RESALE_ARTISTS)
                is_big_venue = any(w in venue_name.lower() for w in ["arena", "stadium", "center", "centre", "dome", "garden", "bowl", "amphitheatre"])

                # Sort earliest upcoming presale first, prioritizing hot presales
                future_presales.sort(key=lambda x: (not x[3], x[0]))

                if future_presales:
                    p_dt, p_name, p_url, is_hot_ps = future_presales[0]
                    when_str = "Upcoming Presale (" + p_name + "): " + p_dt.strftime("%b %d, %Y %H:%M UTC")
                    signup_link = extract_signup_link(ev, p_url)
                    event_link = ev.get("url", signup_link)
                    is_presale = True
                else:
                    when_str = "Upcoming Public Sale: " + pub_start.strftime("%b %d, %Y %H:%M UTC")
                    signup_link = extract_signup_link(ev, "")
                    event_link = ev.get("url", signup_link)
                    is_presale = False
                    is_hot_ps = False

                score = 50 + (25 if is_presale else 0) + (50 if is_hot_artist else 0) + (25 if is_hot_ps else 0) + (15 if is_big_venue else 0)

                # Group by Artist + Country so 1 artist doesn't flood 10 cities
                item_obj = {
                    "id": "fresh_" + artist_low + "_" + country.lower() + "_" + (future_presales[0][0].strftime("%Y%m%d") if future_presales else pub_start.strftime("%Y%m%d")),
                    "artist": artist,
                    "city": location + (" | " + venue_name[:28] if venue_name else ""),
                    "when": when_str,
                    "signup_link": signup_link,
                    "event_link": event_link,
                    "score": score
                }

                if is_hot_artist or (is_hot_ps and is_big_venue):
                    hot_list.append(item_obj)
                else:
                    general_list.append(item_obj)

        except Exception as e:
            print("TM error:", country, e)

    print("Fresh Future Drops -> Hot Resale:", len(hot_list), "| General:", len(general_list))
    return hot_list, general_list

def filter_new_ids(items):
    if not SUPABASE_URL or not SUPABASE_KEY:
        return items[:10]

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": "Bearer " + SUPABASE_KEY,
        "Content-Type": "application/json",
        "Prefer": "resolution=ignore-duplicates"
    }
    new_items = []
    for item in items:
        ev_id = item["id"]
        try:
            check = requests.get(
                SUPABASE_URL + "/rest/v1/seen_events?event_id=eq." + requests.utils.quote(ev_id) + "&select=event_id",
                headers=headers,
                timeout=8
            )
            if check.status_code == 200 and len(check.json()) > 0:
                continue

            ins = requests.post(
                SUPABASE_URL + "/rest/v1/seen_events",
                headers=headers,
                json={"event_id": ev_id, "artist": item["artist"][:150], "url": item["event_link"][:400]},
                timeout=8
            )
            if ins.status_code in (200, 201, 204):
                new_items.append(item)
            else:
                new_items.append(item)
        except Exception as e:
            print("Supabase error:", e)
            new_items.append(item)

    return new_items

def post_to_discord(title, items, color=3066993):
    if not DISCORD_WEBHOOK_URL or not items:
        return
    lines = []
    for i, it in enumerate(items[:10], 1):
        line1 = "**" + str(i) + ". " + it["artist"] + "** — `" + it["city"] + "`"
        line2 = "   " + it["when"]
        if it["signup_link"] and it["signup_link"] != it["event_link"]:
            line3 = "   [Signup / Artist Page](" + it["signup_link"] + ")  |  [Ticketmaster Event](" + it["event_link"] + ")"
        else:
            line3 = "   [Presale / Event Link](" + it["event_link"] + ")"
        lines.append(line1 + chr(10) + line2 + chr(10) + line3)

    payload = {
        "embeds": [{
            "title": title,
            "description": (chr(10) + chr(10)).join(lines),
            "color": color,
            "footer": {"text": "Today's New Drops Radar - " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
        }]
    }
    r = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=12)
    print("Discord status:", title, r.status_code)

def dedupe_and_rank(raw_list):
    unique = {}
    for it in raw_list:
        k = it["id"]
        if k not in unique or it["score"] > unique[k]["score"]:
            unique[k] = it
    return sorted(unique.values(), key=lambda x: x["score"], reverse=True)

def run():
    print("Running Today's Fresh Future Presale & Signup Radar...")
    hot_raw, gen_raw = get_todays_upcoming_drops()

    hot_ranked = dedupe_and_rank(hot_raw)
    new_hot = filter_new_ids(hot_ranked)
    print("New Hot Resale drops today:", len(new_hot))
    if new_hot:
        post_to_discord("TODAY'S HOT RESALE & SIGNUP DROPS!", new_hot[:10], color=15158332)

    gen_ranked = dedupe_and_rank(gen_raw)
    new_gen = filter_new_ids(gen_ranked)
    print("New General drops today:", len(new_gen))
    if new_gen:
        post_to_discord("TODAY'S NEW GLOBAL PRESALES & ONSALES!", new_gen[:10], color=3066993)

    if not new_hot and not new_gen:
        print("No brand-new upcoming drops this hour - staying quiet.")

if __name__ == "__main__":
    run()
