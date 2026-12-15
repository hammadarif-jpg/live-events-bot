import os
import requests
from datetime import datetime, timezone
from dotenv import load_dotenv

load_dotenv(override=True)

DISCORD_WEBHOOK_URL = (os.getenv("DISCORD_WEBHOOK_URL") or "").strip()
TICKETMASTER_API_KEY = (os.getenv("TICKETMASTER_API_KEY") or "").strip()
SUPABASE_URL = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
SUPABASE_KEY = (os.getenv("SUPABASE_KEY") or "").strip()

# High-resale & stadium/arena demand artists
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
    "parking", "lounge access", "hospitality", "merch bundle",
    "soundcheck upgrade", "meet & greet upgrade", "hotel package"
]

def parse_iso(dt_str):
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    except Exception:
        return None

def extract_best_link(ev, presale_url):
    """Returns direct presale/signup URL if available, else artist signup/homepage or event URL."""
    if presale_url and presale_url.startswith("http"):
        return presale_url

    attractions = ev.get("_embedded", {}).get("attractions", [])
    if attractions:
        ext = attractions[0].get("externalLinks", {})
        for key in ["homepage", "instagram", "twitter"]:
            for item in ext.get(key, []):
                u = item.get("url", "")
                if "laylo.com" in u or "seated.com" in u:
                    return u

    return ev.get("url", "")

def get_all_events_ranked():
    if not TICKETMASTER_API_KEY:
        print("Missing TICKETMASTER_API_KEY")
        return [], []

    now_utc = datetime.now(timezone.utc)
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

                active_presales = []
                for p in presales:
                    p_name = p.get("name", "Presale")
                    p_low = p_name.lower()
                    if any(bad in p_low for bad in LOW_VALUE_ADDONS):
                        continue

                    ps = parse_iso(p.get("startDateTime"))
                    pe = parse_iso(p.get("endDateTime"))
                    if (ps and ps > now_utc) or (ps and pe and ps <= now_utc <= pe):
                        is_hot_ps = any(k in p_low for k in HOT_PRESALE_KEYWORDS)
                        is_vip = "vip" in p_low
                        active_presales.append((ps or now_utc, p_name, p.get("url") or "", is_hot_ps, is_vip))

                has_upcoming_pub = pub_start and pub_start > now_utc
                if not active_presales and not has_upcoming_pub:
                    continue

                seen.add(ev_id)
                attractions = ev.get("_embedded", {}).get("attractions", [])
                artist = attractions[0].get("name") if attractions else ev_name
                artist_low = artist.lower()

                venues = ev.get("_embedded", {}).get("venues", [])
                v = venues[0] if venues else {}
                venue_name = v.get("name", "")
                city_name = v.get("city", {}).get("name", "")
                location = (city_name + ", " + country).strip(", ")

                is_hot_artist = any(a in artist_low for a in HOT_RESALE_ARTISTS)
                is_big_venue = any(w in venue_name.lower() for w in ["arena", "stadium", "center", "centre", "dome", "garden", "bowl", "amphitheatre"])

                # Prioritize non-VIP hot presales first
                active_presales.sort(key=lambda x: (x[4], not x[3], x[0]))

                if active_presales:
                    p_dt, p_name, p_url, is_hot_ps, is_vip = active_presales[0]
                    when_str = "Presale (" + p_name + "): " + p_dt.strftime("%b %d, %H:%M UTC")
                    final_link = extract_best_link(ev, p_url)
                    is_presale = True
                else:
                    when_str = "Public Sale: " + pub_start.strftime("%b %d, %H:%M UTC")
                    final_link = extract_best_link(ev, "")
                    is_presale = False
                    is_hot_ps = False
                    is_vip = False

                score = 50 + (20 if is_presale else 0) + (50 if is_hot_artist else 0) + (25 if is_hot_ps else 0) + (15 if is_big_venue else 0)
                if is_vip:
                    score -= 15

                item_obj = {
                    "id": "ev_" + artist_low + "_" + location.lower(),
                    "artist": artist,
                    "city": location + (" | " + venue_name[:30] if venue_name else ""),
                    "when": when_str,
                    "link": final_link,
                    "score": score
                }

                # Tier 1: Hot Resale Market (A-List Artist OR Major Arena/Stadium Presale)
                if is_hot_artist or (is_hot_ps and is_big_venue and not is_vip):
                    hot_list.append(item_obj)
                else:
                    # Tier 2: Standard Upcoming Global Presales & Sales (Purana flow)
                    general_list.append(item_obj)

        except Exception as e:
            print("TM error:", country, e)

    print("Collected -> Hot Resale:", len(hot_list), "| General Upcoming:", len(general_list))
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
                json={"event_id": ev_id, "artist": item["artist"][:150], "url": item["link"][:400]},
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
        line3 = "   [Open Signup / Event Link](" + it["link"] + ")"
        lines.append(line1 + chr(10) + line2 + chr(10) + line3)

    payload = {
        "embeds": [{
            "title": title,
            "description": (chr(10) + chr(10)).join(lines),
            "color": color,
            "footer": {"text": "24/7 Presale & Resale Radar - " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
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
    print("Running 2-Tier Global + Hot Resale Radar...")
    hot_raw, gen_raw = get_all_events_ranked()

    # 1. Tier 1: Hot Resale & High-Demand Signups (Red Card)
    hot_ranked = dedupe_and_rank(hot_raw)
    new_hot = filter_new_ids(hot_ranked)
    print("Brand-new Hot Resale events:", len(new_hot))
    if new_hot:
        post_to_discord("HOT RESALE MARKET: TOP PRESALES & SIGNUPS!", new_hot[:10], color=15158332)

    # 2. Tier 2: General Global Presales & Public Onsales (Green Card - Purana Flow)
    gen_ranked = dedupe_and_rank(gen_raw)
    new_gen = filter_new_ids(gen_ranked)
    print("Brand-new General events:", len(new_gen))
    if new_gen:
        post_to_discord("NEW GLOBAL PRESALES & ONSALES!", new_gen[:10], color=3066993)

    if not new_hot and not new_gen:
        print("No brand-new events this hour - staying quiet.")

if __name__ == "__main__":
    run()
