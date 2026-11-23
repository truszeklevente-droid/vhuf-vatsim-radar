import json
import os
import requests
from datetime import datetime, timezone

WEBHOOK_URL = os.environ.get("DISCORD_EVENTS_WEBHOOK_URL", "")
EVENTS_API_URL = "https://my.vatsim.net/api/v2/events/latest"
STATE_FILE = "events_state.json"

HU_KEYWORDS = ("lhbp", "lhke", "lhpa", "lhsk", "lhcc", "lhdc", "lhpr", "hungary", "budapest", "vacchun")
MIL_KEYWORDS = ("military", "air force", "nato", "fighter", "scramble", "tactical", "airshow")


def load_notified():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f).get("notified_ids", []))
        except Exception:
            pass
    return set()


def save_notified(notified_ids):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump({"notified_ids": sorted(list(notified_ids))}, f, indent=2)


def is_relevant_event(ev):
    text_blob = " ".join(
        [
            str(ev.get("name", "")),
            str(ev.get("short_description", "")),
            str(ev.get("description", "")),
            " ".join(a.get("icao", "") for a in ev.get("airports", [])),
        ]
    ).lower()

    if any(k in text_blob for k in HU_KEYWORDS):
        return "🇭🇺 VACCHUN / Magyar Légtér Esemény"
    if any(k in text_blob for k in MIL_KEYWORDS):
        return "🎖️ Nemzetközi Katonai / Légierős Event"
    return None


def format_utc(iso_str):
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%Y.%m.%d. %H:%MZ")
    except Exception:
        return iso_str


def run_events():
    if not WEBHOOK_URL:
        print("HIBA: Hiányzik a DISCORD_EVENTS_WEBHOOK_URL!")
        return

    notified = load_notified()
    resp = requests.get(EVENTS_API_URL, timeout=15)
    resp.raise_for_status()
    events = resp.json().get("data", [])

    new_count = 0
    for ev in events:
        ev_id = ev.get("id")
        if not ev_id or ev_id in notified:
            continue

        category_label = is_relevant_event(ev)
        if not category_label:
            continue

        airports = ", ".join(a.get("icao", "") for a in ev.get("airports", [])) or "Nincs megadva"
        start_str = format_utc(ev.get("start_time", ""))
        end_str = format_utc(ev.get("end_time", ""))
        link = ev.get("link") or f"https://my.vatsim.net/events/{ev_id}"
        desc = (ev.get("short_description") or ev.get("description") or "")[:350]

        embed = {
            "title": f"📅 {ev.get('name', 'VATSIM Event')}",
            "url": link,
            "description": f"**{category_label}**\n\n{desc}",
            "color": 0xE67E22,
            "fields": [
                {"name": "🕒 Kezdés (UTC)", "value": start_str, "inline": True},
                {"name": "🏁 Vége (UTC)", "value": end_str, "inline": True},
                {"name": "🛫 Érintett repterek", "value": airports, "inline": False},
            ],
            "footer": {"text": "vHUF Operations • VATSIM Event Figyelő"},
        }
        if ev.get("banner"):
            embed["image"] = {"url": ev["banner"]}

        r = requests.post(WEBHOOK_URL, json={"embeds": [embed]}, timeout=10)
        r.raise_for_status()
        notified.add(ev_id)
        new_count += 1
        print(f"[+] Új event kiküldve: {ev.get('name')}")

    save_notified(notified)
    print(f"Event ellenőrzés kész ({new_count} új esemény).")


if __name__ == "__main__":
    run_events()
