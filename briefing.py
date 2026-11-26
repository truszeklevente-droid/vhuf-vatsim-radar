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

# NATO színkódok: (rangsor_súly, címke, Discord_hex_szín)
NATO_LEVELS = {
    "BLUE":   (0, "🔵 BLUE (VFR korlátozás nélkül)", 0x3498DB),
    "WHITE":  (1, "⚪ WHITE", 0xECF0F1),
    "GREEN":  (2, "🟢 GREEN", 0x2ECC71),
    "YELLOW": (3, "🟡 YELLOW", 0xF1C40F),
    "AMBER":  (4, "🟠 AMBER", 0xE67E22),
    "RED":    (5, "🔴 RED (Minima alatt)", 0xE74C3C),
    "NA":     (-1, "⚫ N/A", 0x95A5A6),
}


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


def evaluate_nato_state(raw_metar):
    """Visszaadja a NATO színkód kulcsát (BLUE..RED) és a rövid részleteket."""
    if not raw_metar or "Nincs elérhető" in raw_metar:
        return "NA", "Nincs adat"

    if "CAVOK" in raw_metar:
        return "BLUE", "CAVOK"

    # Látástávolság (méterben a széladat után)
    vis_m = 9999
    vis_match = re.search(r"(?:KT|MPS)\s+(?:\d{3}V\d{3}\s+)?(\d{4})\b", raw_metar)
    if vis_match:
        vis_m = int(vis_match.group(1))

    # Legalacsonyabb BKN / OVC / VV felhőalap (lábban)
    ceiling_ft = 99999
    cloud_matches = re.findall(r"\b(?:BKN|OVC|VV)(\d{3})\b", raw_metar)
    if cloud_matches:
        ceiling_ft = min(int(c) * 100 for c in cloud_matches)

    vis_txt = "10+ km" if vis_m >= 9999 else f"{vis_m} m"
    cig_txt = "Nincs BKN/OVC" if ceiling_ft >= 99999 else f"{ceiling_ft} ft"
    details = f"Látás: {vis_txt} • Felhőalap: {cig_txt}"

    if vis_m >= 8000 and ceiling_ft >= 2500:
        return "BLUE", details
    if vis_m >= 5000 and ceiling_ft >= 1500:
        return "WHITE", details
    if vis_m >= 3700 and ceiling_ft >= 700:
        return "GREEN", details
    if vis_m >= 1600 and ceiling_ft >= 300:
        return "YELLOW", details
    if vis_m >= 800 and ceiling_ft >= 200:
        return "AMBER", details
    return "RED", details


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

    worst_weight = -1
    embed_color = NATO_LEVELS["BLUE"][2]

    for code, name in BASES:
        raw = metars.get(code, "Nincs elérhető friss METAR adat.")
        state_key, details = evaluate_nato_state(raw)
        weight, label, hex_color = NATO_LEVELS[state_key]

        if weight > worst_weight:
            worst_weight = weight
            embed_color = hex_color

        qnh_match = re.search(r"\bQ(\d{4})\b", raw)
        qnh_str = f"QNH **{qnh_match.group(1)} hPa**" if qnh_match else "QNH N/A"

        fields.append(
            {
                "name": f"🛫 {code} — {name} | {label}",
                "value": f"**{qnh_str}** • {details}\n```{raw}```",
                "inline": False,
            }
        )

    fields.append(
        {
            "name": "🎨 NATO Színkód Jelmagyarázat",
            "value": "🔵 `≥8km / 2500ft` • ⚪ `≥5km / 1500ft` • 🟢 `≥3.7km / 700ft` • 🟡 `≥1.6km / 300ft` • 🟠 `≥800m / 200ft` • 🔴 `<800m / 200ft`",
            "inline": False,
        }
    )

    embed = {
        "title": f"📋 vHUF MŰVELETI ÉS IDŐJÁRÁS-JELENTÉS ({today_str})",
        "description": "Élő repülőtéri időjárási adatok (METAR) és NATO színkód besorolás.",
        "color": embed_color,
        "fields": fields,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "vHUF Operations Command • NATO Color State Aktív"},
    }

    payload = {"embeds": [embed]}
    msg_id = load_message_id()

    if msg_id:
        resp = requests.patch(f"{WEBHOOK_URL}/messages/{msg_id}", json=payload, timeout=10)
        if resp.status_code == 200:
            print("NATO színkódos időjárás-jelentés frissítve.")
            return

    resp = requests.post(f"{WEBHOOK_URL}?wait=true", json=payload, timeout=10)
    resp.raise_for_status()
    save_message_id(resp.json().get("id"))
    print("Új NATO színkódos időjárás-jelentés létrehozva.")


if __name__ == "__main__":
    run_briefing()
