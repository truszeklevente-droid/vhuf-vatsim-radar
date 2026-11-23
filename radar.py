import json
import os
import requests
from datetime import datetime, timezone

WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")
VATSIM_DATA_URL = "https://data.vatsim.net/v3/vatsim-data.json"
STATE_FILE = "radar_state.json"

MONITORED_STATIONS = [
    ("LHCC_CTR", "Budapest Control"),
    ("LHKE_TWR", "Kecskemét Tower"),
    ("LHPA_TWR", "Pápa Tower"),
    ("LHSK_TWR", "Szolnok Tower"),
    ("LHBP_APP", "Budapest Approach"),
    ("LHBP_TWR", "Budapest Tower"),
]

WATCHED_ATC_PREFIXES = ("LHCC_", "LHKE_", "LHPA_", "LHSK_", "LHBP_APP", "LHBP_TWR")
WATCHED_CALLSIGN_PREFIXES = ("PUMA", "HUNAF", "VHUF", "GRIPEN")


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"status_message_id": None}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def update_status_board(message_id, current_atc, current_pilots):
    station_lines = []
    for code, label in MONITORED_STATIONS:
        exact = current_atc.get(code)
        matched = next(
            (info for cs, info in current_atc.items() if cs.startswith(code.split("_")[0] + "_")),
            None,
        )
        info = exact if exact else (matched if code == "LHCC_CTR" else None)

        if info:
            station_lines.append(f"🟢 **{code}** ({label}) — `{info['freq']} MHz` ({info['name']})")
        else:
            station_lines.append(f"🔴 **{code}** ({label}) — *OFFLINE*")

    if current_pilots:
        pilot_lines = [
            f"✈️ **{cs}** • {p['aircraft']} • `{p['dep']} ➔ {p['arr']}` • {p['alt']} ft ({p['name']})"
            for cs, p in current_pilots.items()
        ]
    else:
        pilot_lines = ["*Jelenleg nincs aktív vHUF gép a hálózaton.*"]

    any_online = bool(current_atc)

    embed = {
        "title": "📡 vHUF ÉLŐ LÉGTÉR- ÉS TORONYFIGYELŐ",
        "color": 0x2ECC71 if any_online else 0x95A5A6,
        "fields": [
            {"name": "Magyar Légiforgalmi Irányítás (ATC)", "value": "\n".join(station_lines), "inline": False},
            {"name": "Aktív vHUF Flotta", "value": "\n".join(pilot_lines), "inline": False},
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "Élő állapot • Automatikusan frissül"},
    }

    payload = {"embeds": [embed]}

    if message_id:
        resp = requests.patch(f"{WEBHOOK_URL}/messages/{message_id}", json=payload, timeout=10)
        if resp.status_code == 200:
            return message_id

    resp = requests.post(f"{WEBHOOK_URL}?wait=true", json=payload, timeout=10)
    resp.raise_for_status()
    return resp.json().get("id")


def run_radar():
    if not WEBHOOK_URL:
        print("HIBA: Hiányzik a DISCORD_WEBHOOK_URL!")
        return

    state = load_state()
    status_message_id = state.get("status_message_id")

    resp = requests.get(VATSIM_DATA_URL, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    current_atc = {}
    for ctrl in data.get("controllers", []):
        cs = ctrl.get("callsign", "")
        if cs.startswith(WATCHED_ATC_PREFIXES) and ctrl.get("facility", 0) > 0:
            current_atc[cs] = {
                "name": ctrl.get("name", "Ismeretlen"),
                "freq": ctrl.get("frequency", "---"),
            }

    current_pilots = {}
    for pilot in data.get("pilots", []):
        cs = pilot.get("callsign", "")
        if cs.startswith(WATCHED_CALLSIGN_PREFIXES):
            fp = pilot.get("flight_plan") or {}
            current_pilots[cs] = {
                "name": pilot.get("name", "Ismeretlen"),
                "aircraft": fp.get("aircraft_short", "N/A"),
                "dep": fp.get("departure", "----"),
                "arr": fp.get("arrival", "----"),
                "alt": pilot.get("altitude", 0),
            }

    new_message_id = update_status_board(status_message_id, current_atc, current_pilots)
    save_state({"status_message_id": new_message_id})
    print("Radar tábla sikeresen frissítve.")


if __name__ == "__main__":
    run_radar()
