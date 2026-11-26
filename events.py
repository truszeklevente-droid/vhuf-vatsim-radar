import json
import os
import requests
from datetime import datetime, timedelta, timezone

WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")
VATSIM_EVENTS_URL = "https://my.vatsim.net/api/v2/events/latest"
STATE_FILE = "events_state.json"

# Mely repterekhez/légterekhez kötődő eseményeket figyelje (pl. magyar LH légterek + vSOA)
# Ha az összes globális VATSIM eventet látni szeretnéd, hagyd üresen: WATCHED_AIRPORT_PREFIXES = ()
WATCHED_AIRPORT_PREFIXES = ("LH",)
WATCHED_KEYWORDS = ("HUNGARY", "BUDAPEST", "VSOA", "MILITARY", "NATO")


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"message_id": None, "last_event_end": None}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def parse_iso(dt_str):
    return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))


def is_relevant_event(event):
    if not WATCHED_AIRPORT_PREFIXES and not WATCHED_KEYWORDS:
        return True

    airports = [a.get("icao", "").upper() for a in event.get("airports", [])]
    if any(icao.startswith(WATCHED_AIRPORT_PREFIXES) for icao in airports):
        return True

    text = f"{event.get('name', '')} {event.get('short_description', '')}".upper()
    return any(kw in text for kw in WATCHED_KEYWORDS)


def fetch_upcoming_month_events(now):
    resp = requests.get(VATSIM_EVENTS_URL, timeout=15)
    resp.raise_for_status()
    raw_events = resp.json().get("data", [])

    one_month_later = now + timedelta(days=30)
    filtered = []

    for ev in raw_events:
        try:
            start_dt = parse_iso(ev["start_time"])
            end_dt = parse_iso(ev["end_time"])
        except Exception:
            continue

        # Csak a még nem lejárt, és legfeljebb 30 napon (1 hónapon) belül kezdődő események
        if end_dt <= now or start_dt > one_month_later:
            continue

        if not is_relevant_event(ev):
            continue

        ev["_start_dt"] = start_dt
        ev["_end_dt"] = end_dt
        filtered.append(ev)

    filtered.sort(key=lambda x: x["_start_dt"])
    return filtered


def build_embed(events, now):
    end_range = (now + timedelta(days=30)).strftime("%Y.%m.%d.")
    start_range = now.strftime("%Y.%m.%d.")

    fields = []
    # Discord limit miatt max 20 esemény jelenik meg egy embedben
    for ev in events[:20]:
        start_ts = int(ev["_start_dt"].timestamp())
        end_ts = int(ev["_end_dt"].timestamp())
        airports = ", ".join(a.get("icao", "") for a in ev.get("airports", []) if a.get("icao"))
        airport_str = f" • Repterek: `{airports}`" if airports else ""
        link = ev.get("link", "")
        link_str = f" • [Részletek]({link})" if link else ""

        fields.append(
            {
                "name": f"🗓️ {ev.get('name', 'VATSIM Esemény')}",
                "value": f"🕒 <t:{start_ts}:F> – <t:{end_ts}:t> (<t:{start_ts}:R>){airport_str}{link_str}",
                "inline": False,
            }
        )

    return {
        "title": f"📅 KÖZELGŐ VATSIM ESEMÉNYEK ({start_range} – {end_range})",
        "description": "Az elkövetkező 30 nap releváns eseményei. Új lista az utolsó esemény lejárta után érkezik.",
        "color": 0x3498DB,
        "fields": fields,
        "timestamp": now.isoformat(),
        "footer": {"text": "vHUF Operations • 30 napos eseményfigyelő"},
    }


def run_events():
    if not WEBHOOK_URL:
        print("HIBA: Hiányzik a DISCORD_WEBHOOK_URL!")
        return

    now = datetime.now(timezone.utc)
    state = load_state()
    msg_id = state.get("message_id")
    last_end_str = state.get("last_event_end")

    last_end_dt = None
    if last_end_str:
        try:
            last_end_dt = parse_iso(last_end_str)
        except Exception:
            last_end_dt = None

    events = fetch_upcoming_month_events(now)

    # Ellenőrzés: lejárt-e már a korábban beküldött lista utolsó eseménye?
    batch_expired = (last_end_dt is None) or (now >= last_end_dt)

    if not batch_expired:
        # Még tart vagy hátravan esemény az előző listából -> NEM küldünk új üzenetet, csak frissítjük a meglévőt
        if events and msg_id:
            payload = {"embeds": [build_embed(events, now)]}
            resp = requests.patch(f"{WEBHOOK_URL}/messages/{msg_id}", json=payload, timeout=10)
            if resp.status_code == 200:
                print("A korábbi lista még nem járt le: meglévő üzenet frissítve.")
                return
        print("A korábbi lista még nem járt le, nincs teendő.")
        return

    # Ha ide jutunk, az előző lista utolsó eseménye is lejárt!
    if not events:
        print("Az előző lista lejárt, de a következő 30 napban nincs új esemény.")
        save_state({"message_id": None, "last_event_end": None})
        return

    # Új 30 napos lista beküldése új üzenetként
    payload = {"embeds": [build_embed(events, now)]}
    resp = requests.post(f"{WEBHOOK_URL}?wait=true", json=payload, timeout=10)
    resp.raise_for_status()

    new_msg_id = resp.json().get("id")
    new_last_end = max(ev["_end_dt"] for ev in events).isoformat()

    save_state({
        "message_id": new_msg_id,
        "last_event_end": new_last_end,
    })
    print(f"Új 30 napos eseménylista beküldve ({len(events)} esemény). Lejárat: {new_last_end}")


if __name__ == "__main__":
    run_events()
