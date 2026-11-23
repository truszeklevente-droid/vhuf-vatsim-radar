import json
import os
import requests
from datetime import datetime, timezone

WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "IDE_MASOLD_A_WEBHOOK_URLT")
VATSIM_DATA_URL = "https://data.vatsim.net/v3/vatsim-data.json"
STATE_FILE = "radar_state.json"

# Státusztáblán állandóan figyelt fő állomások
MONITORED_STATIONS = [
    ("LHCC_CTR", "Budapest Control"),
    ("LHKE_TWR", "Kecskemét Tower"),
    ("LHPA_TWR", "Pápa Tower"),
    ("LHSK_TWR", "Szolnok Tower"),
    ("LHBP_APP", "Budapest Approach"),
    ("LHBP_TWR", "Budapest Tower"),
]

# Azonnali riasztáshoz figyelt előtagok
WATCHED_ATC_PREFIXES = ("LHCC_", "LHKE_", "LHPA_", "LHSK_", "LHBP_APP", "LHBP_TWR")
WATCHED_CALLSIGN_PREFIXES = ("PUMA", "HUNAF", "VHUF", "GRIPEN")


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"atc": {}, "pilots": {}, "status_message_id": None}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def send_alert_embed(title, description, color, fields=None):
    embed = {
        "title": title,
        "description": description,
        "color": color,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "vHUF Live Radar • Riasztás"},
    }
    if fields:
        embed["fields"] = fields

    resp = requests.post(WEBHOOK_URL, json={"embeds": [embed]}, timeout=10)
    resp.raise_for_status()


def update_status_board(message_id, current_atc, current_pilots):
    station_lines = []
    for code, label in MONITORED_STATIONS:
        # Keresés pontos egyezésre vagy al-szektorra (pl. LHCC_W_CTR)
        matched = next(
            (info for cs, info in current_atc.items() if cs == code or cs.startswith(code.split("_")[0] + "_")),
            None,
        )
        # Pontos állomás-illesztés prioritással
        exact = current_atc.get(code)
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

    any_online = any(
        cs.startswith(("LHCC_", "LHKE_", "LHPA_", "LHSK_", "LHBP_APP", "LHBP_TWR"))
        for cs in current_atc
    )

    embed = {
        "title": "📡 vHUF ÉLŐ LÉGTÉR- ÉS TORONYFIGYELŐ",
        "color": 0x2ECC71 if any_online else 0x95A5A6,
        "fields": [
            {"name": "Magyar Légiforgalmi Irányítás (ATC)", "value": "\n".join(station_lines), "inline": False},
            {"name": "Aktív vHUF Flotta", "value": "\n".join(pilot_lines), "inline": False},
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "Utolsó frissítés (5 percenként automatikus)"},
    }

    payload = {"embeds": [embed]}

    # Meglévő státusztábla szerkesztése, ha már létezik
    if message_id:
        edit_url = f"{WEBHOOK_URL}/messages/{message_id}"
        resp = requests.patch(edit_url, json=payload, timeout=10)
        if resp.status_code == 200:
            return message_id

    # Ha még nincs (vagy törölték), új státusztábla létrehozása
    resp = requests.post(f"{WEBHOOK_URL}?wait=true", json=payload, timeout=10)
    resp.raise_for_status()
    return resp.json().get("id")


def run_radar():
    if not WEBHOOK_URL or "IDE_MASOLD" in WEBHOOK_URL:
        print("HIBA: Nincs megadva érvényes Discord Webhook URL!")
        return

    state = load_state()
    known_atc = state.get("atc", {})
    known_pilots = state.get("pilots", {})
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
                "cid": str(ctrl.get("cid", "")),
            }

    current_pilots = {}
    for pilot in data.get("pilots", []):
        cs = pilot.get("callsign", "")
        if cs.startswith(WATCHED_CALLSIGN_PREFIXES):
            fp = pilot.get("flight_plan") or {}
            current_pilots[cs] = {
                "name": pilot.get("name", "Ismeretlen"),
                "cid": str(pilot.get("cid", "")),
                "aircraft": fp.get("aircraft_short", "N/A"),
                "dep": fp.get("departure", "----"),
                "arr": fp.get("arrival", "----"),
                "alt": pilot.get("altitude", 0),
                "squawk": pilot.get("transponder", "----"),
            }

    # 1. Élő státusztábla frissítése (ONLINE és OFFLINE állapotokkal együtt)
    new_message_id = update_status_board(status_message_id, current_atc, current_pilots)

    # 2. Azonnali riasztások állapotváltozáskor
    for cs, info in current_atc.items():
        if cs not in known_atc:
            send_alert_embed(
                title=f"🟢 ATC ONLINE: {cs}",
                description=f"Frekvencia: **{info['freq']} MHz**",
                color=0x2ECC71,
                fields=[{"name": "Irányító", "value": f"{info['name']} ({info['cid']})", "inline": True}],
            )

    for cs, info in known_atc.items():
        if cs not in current_atc:
            send_alert_embed(
                title=f"🔴 ATC OFFLINE: {cs}",
                description=f"A frekvencia ({info['freq']} MHz) bezárt.",
                color=0xE74C3C,
            )

    for cs, info in current_pilots.items():
        if cs not in known_pilots:
            send_alert_embed(
                title=f"✈️ vHUF BEJELENTKEZÉS: {cs}",
                description=f"Pilóta: **{info['name']}** (CID: `{info['cid']}`)",
                color=0x3498DB,
                fields=[
                    {"name": "Típus", "value": info["aircraft"], "inline": True},
                    {"name": "Útvonal", "value": f"{info['dep']} ➔ {info['arr']}", "inline": True},
                    {"name": "Squawk", "value": f"`{info['squawk']}`", "inline": True},
                ],
            )

    for cs, info in known_pilots.items():
        if cs not in current_pilots:
            send_alert_embed(
                title=f"🛬 vHUF REPÜLÉS BEFEJEZVE: {cs}",
                description=f"Pilóta: **{info['name']}** ({info['dep']} ➔ {info['arr']}) lecsatlakozott.",
                color=0x95A5A6,
            )

    save_state({
        "atc": current_atc,
        "pilots": current_pilots,
        "status_message_id": new_message_id,
    })
    print("Státusztábla és riasztások frissítve.")


if __name__ == "__main__":
    run_radar()
