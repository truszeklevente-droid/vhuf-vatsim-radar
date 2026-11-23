import json
import os
import requests
from datetime import datetime, timezone

# GitHub Actions-ből környezeti változóból olvassa, helyi tesztnél írd be az idézőjelek közé:
WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "IDE_MASOLD_A_WEBHOOK_URLT")

VATSIM_DATA_URL = "https://data.vatsim.net/v3/vatsim-data.json"
STATE_FILE = "radar_state.json"

# Figyelt magyar katonai és körzeti ATC állomások
WATCHED_ATC_PREFIXES = (
    "LHCC_",      # Budapest Control
    "LHKE_",      # Kecskemét
    "LHPA_",      # Pápa
    "LHSK_",      # Szolnok
    "LHBP_APP",   # Budapest Approach
    "LHBP_TWR",   # Budapest Tower
)

# Figyelt vHUF pilóta hívójelek
WATCHED_CALLSIGN_PREFIXES = ("PUMA", "HUNAF", "VHUF", "GRIPEN")


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"atc": {}, "pilots": {}}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def send_embed(title, description, color, fields=None):
    if not WEBHOOK_URL or "IDE_MASOLD" in WEBHOOK_URL:
        print("HIBA: Nincs megadva érvényes Discord Webhook URL!")
        return

    embed = {
        "title": title,
        "description": description,
        "color": color,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "vHUF Live Radar • VATSIM Network"},
    }
    if fields:
        embed["fields"] = fields

    resp = requests.post(WEBHOOK_URL, json={"embeds": [embed]}, timeout=10)
    resp.raise_for_status()


def run_radar():
    state = load_state()
    known_atc = state.get("atc", {})
    known_pilots = state.get("pilots", {})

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
                "gs": pilot.get("groundspeed", 0),
                "squawk": pilot.get("transponder", "----"),
            }

    # 1. Új ATC belépés
    for cs, info in current_atc.items():
        if cs not in known_atc:
            send_embed(
                title=f"🟢 ATC ONLINE: {cs}",
                description=f"Frekvencia: **{info['freq']} MHz**",
                color=0x2ECC71,
                fields=[
                    {"name": "Irányító", "value": f"{info['name']} ({info['cid']})", "inline": True},
                ],
            )
            print(f"[+] ATC Online: {cs}")

    # 2. ATC kilépés
    for cs, info in known_atc.items():
        if cs not in current_atc:
            send_embed(
                title=f"🔴 ATC OFFLINE: {cs}",
                description=f"A frekvencia ({info['freq']} MHz) bezárt.",
                color=0xE74C3C,
            )
            print(f"[-] ATC Offline: {cs}")

    # 3. Új vHUF gép a hálózaton
    for cs, info in current_pilots.items():
        if cs not in known_pilots:
            send_embed(
                title=f"✈️ vHUF BEJELENTKEZÉS: {cs}",
                description=f"Pilóta: **{info['name']}** (CID: `{info['cid']}`)",
                color=0x3498DB,
                fields=[
                    {"name": "Típus", "value": info["aircraft"], "inline": True},
                    {"name": "Útvonal", "value": f"{info['dep']} ➔ {info['arr']}", "inline": True},
                    {"name": "Squawk", "value": f"`{info['squawk']}`", "inline": True},
                ],
            )
            print(f"[+] Pilóta Online: {cs}")

    # 4. vHUF gép leszállt / lecsatlakozott
    for cs, info in known_pilots.items():
        if cs not in current_pilots:
            send_embed(
                title=f"🛬 vHUF REPÜLÉS BEFEJEZVE: {cs}",
                description=f"Pilóta: **{info['name']}** ({info['dep']} ➔ {info['arr']}) lecsatlakozott a hálózatról.",
                color=0x95A5A6,
            )
            print(f"[-] Pilóta Offline: {cs}")

    save_state({"atc": current_atc, "pilots": current_pilots})
    print("Ellenőrzés kész.")


if __name__ == "__main__":
    run_radar()
