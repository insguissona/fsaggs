"""
Fortnite island alerts (GitHub Actions version).
Runs ONE check and exits. GitHub (triggered by cron-job.org) runs it every ~5 minutes,
so it works even when your PC is off.

Sends a phone notification (ntfy) and a Discord message when any island of the
creator goes above the player threshold.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone
import requests

CREATOR = "marcusz"              # creator code
THRESHOLD = 15                   # alert when an island has MORE players than this
REFRESH_PAGES = 20               # recent catalog pages scanned to find new islands
MAX_PAGES_FIRST_SCAN = 3000      # only used if mis_islas.json does not exist
WINDOW_MIN = 45                  # look at the last 45 min so short peaks are not missed
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")             # GitHub secret
DISCORD_WEBHOOK = os.environ.get("DISCORD_WEBHOOK", "")   # GitHub secret (optional)
ISLANDS_FILE = "mis_islas.json"  # file names kept so your existing repo keeps working
STATE_FILE = "estado.json"

BASE = "https://api.fortnite.com"
API = BASE + "/ecosystem/v1/islands"
session = requests.Session()


def load(path, default):
    if os.path.exists(path):
        try:
            return json.load(open(path, encoding="utf-8"))
        except Exception:
            pass
    return default


def save(path, data):
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)


def get_json(url, **kw):
    for attempt in range(4):
        r = session.get(url, timeout=20, **kw)
        if r.status_code == 429:           # rate limited: wait and retry
            time.sleep(5 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("Too many 429 responses")


def scan_catalog(max_pages, islands):
    """Walk the catalog (newest islands first) and keep the ones owned by CREATOR."""
    url, params, page = API, None, 0
    while url and page < max_pages:
        data = get_json(url, params=params)
        for island in data.get("data", []):
            if str(island.get("creatorCode", "")).lower() == CREATOR.lower():
                islands[island["code"]] = island.get("title", island["code"])
        page += 1
        nxt = (data.get("links") or {}).get("next")
        url = (BASE + nxt) if nxt and nxt.startswith("/") else nxt
        params = None
        time.sleep(0.2)


def peak_players(code):
    """Highest concurrent players in the last WINDOW_MIN minutes (None = no data)."""
    now = datetime.now(timezone.utc)
    start = now - timedelta(minutes=WINDOW_MIN)
    data = get_json(
        f"{API}/{code}/metrics/minute/peak-ccu",
        params={"from": start.isoformat(), "to": now.isoformat()},
    )
    values = [p["value"] for p in data.get("intervals", []) if p.get("value") is not None]
    return max(values) if values else None


def madrid_time():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Madrid")).strftime("%H:%M")
    except Exception:
        return datetime.now().strftime("%H:%M")


def send_ntfy(title, message, code=None, priority="4", tags="fire"):
    print(title, "-", message)
    if not NTFY_TOPIC:
        print("Missing NTFY_TOPIC (GitHub secret)")
        return
    headers = {
        "Title": title.encode("utf-8"),
        "Priority": priority,
        "Tags": tags,
        "Markdown": "yes",
    }
    if code:
        link = f"https://fortnite.gg/island?code={code}"
        headers["Click"] = link                               # tapping the alert opens the island
        headers["Actions"] = f"view, Open island, {link}"     # button under the alert
    try:
        requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data=message.encode("utf-8"),
                      headers=headers, timeout=15)
    except requests.RequestException as e:
        print("Error sending ntfy alert:", e)


def send_discord(code, title, players, emoji, phrase, color):
    if not DISCORD_WEBHOOK:
        return
    link = f"https://fortnite.gg/island?code={code}"
    embed = {
        "title": f"{emoji} {title}",
        "url": link,
        "description": f"{phrase}\n\n[👉 Open the island]({link})",
        "color": color,
        "fields": [
            {"name": "👥 Players", "value": f"**{players}**", "inline": True},
            {"name": "🎯 Threshold", "value": str(THRESHOLD), "inline": True},
            {"name": "🕒 Time", "value": madrid_time(), "inline": True},
        ],
        "footer": {"text": "Fortnite Island Alerts"},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    try:
        r = requests.post(DISCORD_WEBHOOK, json={"embeds": [embed]}, timeout=15)
        if r.status_code >= 300:
            print("Discord responded", r.status_code, r.text[:200])
    except requests.RequestException as e:
        print("Error sending to Discord:", e)


def nice_alert(code, title, players):
    if players >= 50:
        emoji, phrase, prio, tags, color = "🚀", "Your island is exploding!", "5", "rocket,tada", 0xE91E63
    elif players >= 30:
        emoji, phrase, prio, tags, color = "⚡", "It's growing fast!", "4", "zap,chart_with_upwards_trend", 0xFFC107
    else:
        emoji, phrase, prio, tags, color = "🔥", "It's filling up!", "4", "fire", 0xFF6B00
    body = (
        f"{phrase}\n\n"
        f"👥 **{players} players** right now\n"
        f"🎯 Threshold: {THRESHOLD}\n"
        f"🕒 {madrid_time()}\n\n"
        f"👉 Tap to open the island"
    )
    send_ntfy(f"{emoji} {title}", body, code=code, priority=prio, tags=tags)
    send_discord(code, title, players, emoji, phrase, color)


def main():
    islands = load(ISLANDS_FILE, {})
    state = load(STATE_FILE, {"avisado": {}})
    alerted = state.setdefault("avisado", {})   # key name kept for compatibility

    # Discover islands (full scan the first time, then only the newest pages)
    try:
        scan_catalog(REFRESH_PAGES if islands else MAX_PAGES_FIRST_SCAN, islands)
        save(ISLANDS_FILE, islands)
    except Exception as e:
        print("Error discovering islands:", e)

    if not islands:
        print("No islands found")
        return

    for code, title in islands.items():
        try:
            players = peak_players(code)
        except Exception as e:
            print(f"Error with {code}:", e)
            continue
        print(f"{title}: {players}")
        if players is None:
            alerted[code] = False
        elif players > THRESHOLD and not alerted.get(code):
            nice_alert(code, title, players)
            alerted[code] = True
        elif players <= THRESHOLD:
            alerted[code] = False
        time.sleep(0.3)

    # Weekly "heartbeat": keeps the repo active so GitHub does not pause scheduled runs
    state["semana"] = datetime.now(timezone.utc).strftime("%G-W%V")
    save(STATE_FILE, state)


if __name__ == "__main__":
    main()
