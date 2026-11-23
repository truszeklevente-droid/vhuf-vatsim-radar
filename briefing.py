import json
import math
import os
import re
import requests
from datetime import datetime, timezone

WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")
STATE_FILE = "briefing_state.json"

BASES = [
    ("LHKE", "Kecskemét Repülőbázis"),
    ("LHPA", "Pápa Bázisrepülőtér"),
    ("LHSK", "Szolnok Helikopter Bázis"),
    ("LHBP", "Budapest Liszt Ferenc"),
]


def load_message_id():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f).get("message_id")
        except Exception:
            pass
    return None


def save_message_id(msg_id):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump({"message_id": msg_id}, f, indent=2)


def get_metars():
    codes = ",".join(code for code, _ in BASES)
    resp = requests.get(f"https://metar.vatsim.net/{codes}", timeout=15)
    resp.raise_for_status()
    metar_map = {}
    for line in resp.text.strip().splitlines():
        line = line.strip()
        if line:
            metar_map[line.split()[0]] = line
    return metar_map


def calc_sun_times_utc(lat=46.9175, lon=19.7492):
    now = datetime.now(timezone.utc)
    n = now.timetuple().tm_yday
    lng_hour = lon / 15.0

    def _calc(is_sunrise):
        t = n + ((6 - lng_hour) / 24.0 if is_sunrise else (18 - lng_hour) / 24.0)
        m = (0.9856 * t) - 3.289
        l = (m + (1.916 * math.sin(math.radians(m))) + (0.020 * math.sin(math.radians(2 * m))) + 282.634) % 360
        ra = math.degrees(math.atan(0.91764 * math.tan(math.radians(l)))) % 360
        ra = (ra + ((math.floor(l / 90.0)) * 90 - (math.floor(ra / 90.0)) * 90)) / 15.0

        sin_dec = 0.39782 * math.sin(math.radians(l))
        cos_dec = math.cos(math.asin(sin_dec))
        cos_h = (math.cos(math.radians(90.833)) - (sin_dec * math.sin(math.radians(lat)))) / (
            cos_dec * math.cos(math.radians(lat))
        )
        if cos_h > 1 or cos_h < -1:
            return "N/A"
        h = (360 - math.degrees(math.acos(cos_h)) if is_sunrise else math.degrees(math.acos(cos_h))) / 15.0
        ut = (h + ra - (0.06571 * t) - 6.622 - lng_hour) % 24
        hours = int(ut)
        minutes = int(round((ut - hours) * 60))
        if minutes == 60:
            hours = (hours + 1) % 24
            minutes = 0
        return f"{hours:02d}:{minutes:02d}Z"

    return _calc(True), _calc(False)


def run_briefing():
    if not WEBHOOK_URL:
        print("HIBA: Hiányzik a DISCORD_WEBHOOK_URL!")
        return

    metars = get_metars()
    sr_utc, ss_utc = calc_sun_times_utc()
    today_str = datetime.now(timezone.utc).strftime("%Y.%m.%d.")

    fields = [
        {
            "name": "☀️ Nappali / Éjszakai Műveleti Idők (LHKE)",
            "value": f"Napkelte (SR): **{sr_utc}**  |  Napnyugta (SS): **{ss_utc}**",
            "inline": False,
        }
    ]

    for code, name in BASES:
        raw = metars.get(code, "Nincs elérhető friss METAR adat.")
        qnh_match = re.search(r"\bQ(\d{4})\b", raw)
        qnh_str = f"QNH **{qnh_match.group(1)} hPa**" if qnh_match else "QNH N/A"
        fields.append(
            {
                "name": f"🛫 {code} — {name} ({qnh_str})",
                "value": f"```{raw}```",
                "inline": False,
            }
        )

    embed = {
        "title": f"📋 vHUF MŰVELETI ÉS IDŐJÁRÁS-JELENTÉS ({today_str})",
        "description": "Élő repülőtéri időjárási adatok (METAR) a kiképzési és műveleti repülések tervezéséhez.",
        "color": 0x1F8B4C,
        "fields": fields,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "vHUF Operations Command • Frissítve"},
    }

    payload = {"embeds": [embed]}
    msg_id = load_message_id()

    if msg_id:
        resp = requests.patch(f"{WEBHOOK_URL}/messages/{msg_id}", json=payload, timeout=10)
        if resp.status_code == 200:
            print("Időjárás-jelentés sikeresen frissítve.")
            return

    resp = requests.post(f"{WEBHOOK_URL}?wait=true", json=payload, timeout=10)
    resp.raise_for_status()
    save_message_id(resp.json().get("id"))
    print("Új időjárás-jelentés létrehozva és elmentve.")


if __name__ == "__main__":
    run_briefing()
