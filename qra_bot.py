import os
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone
import discord
from discord import app_commands
import requests

BOT_TOKEN = os.environ.get("DISCORD_BOT_TOKEN", "")
QRA_ROLE_NAME = "QRA Készenlét"
VATSIM_DATA_URL = "https://data.vatsim.net/v3/vatsim-data.json"
VHUF_PREFIXES = ("PUMA", "HUNAF", "VHUF", "GRIPEN")


# Háttérben futó health-check szerver a Koyeb ingyenes csomagjához
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"vHUF QRA Bot Online")

    def log_message(self, format, *args):
        pass


def start_health_server():
    port = int(os.environ.get("PORT", 8000))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


class QRABot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        await self.tree.sync()


client = QRABot()


def get_vatsim_context(target_callsign: str):
    try:
        resp = requests.get(VATSIM_DATA_URL, timeout=10)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return None, []

    target_info = None
    online_vhuf = []
    target_upper = target_callsign.strip().upper()

    for pilot in data.get("pilots", []):
        cs = pilot.get("callsign", "").upper()
        fp = pilot.get("flight_plan") or {}

        if cs == target_upper:
            target_info = {
                "callsign": cs,
                "aircraft": fp.get("aircraft_short", "Ismeretlen"),
                "dep": fp.get("departure", "----"),
                "arr": fp.get("arrival", "----"),
                "alt": pilot.get("altitude", 0),
                "gs": pilot.get("groundspeed", 0),
                "hdg": pilot.get("heading", 0),
            }

        if cs.startswith(VHUF_PREFIXES):
            online_vhuf.append(
                f"• **{cs}** ({fp.get('aircraft_short', 'N/A')}) — `{pilot.get('altitude', 0)} ft`"
            )

    return target_info, online_vhuf


@client.tree.command(name="scramble", description="QRA elfogási riasztás küldése a vHUF pilótáknak (ATC)")
@app_commands.describe(
    celpont="A célpont hívójele (pl. WZZ123 vagy N123AB)",
    szektor="Légtérszektor vagy irány Kecskeméttől (pl. Kelet / FL340 / Debrecen térsége)",
    ok="Riasztás oka (pl. Rádióhiba / Légtérsértés / Gyakorló elfogás)",
    frekvencia="Taktikai / irányítói frekvencia (pl. 133.200 MHz)",
)
async def scramble(
    interaction: discord.Interaction,
    celpont: str,
    szektor: str,
    ok: str = "Rádiókapcsolat megszakadt (NORDO) / Azonosítás",
    frekvencia: str = "133.200 MHz (LHCC_CTR)",
):
    await interaction.response.defer()

    target_info, online_vhuf = get_vatsim_context(celpont)

    qra_role = discord.utils.get(interaction.guild.roles, name=QRA_ROLE_NAME)
    ping_text = qra_role.mention if qra_role else f"@{QRA_ROLE_NAME}"

    if target_info:
        target_details = (
            f"**Típus:** `{target_info['aircraft']}` • **Útvonal:** `{target_info['dep']} ➔ {target_info['arr']}`\n"
            f"**Magasság:** `{target_info['alt']} ft` • **Sebesség:** `{target_info['gs']} kt` • **Irány:** `{target_info['hdg']}°`"
        )
    else:
        target_details = "*A célpont nem található pontos hívójellel a VATSIM adatbázisban, kövesd az ATC vektorait!*"

    vhuf_list_text = (
        "\n".join(online_vhuf)
        if online_vhuf
        else "*Jelenleg nincs online vHUF gép a levegőben (földi QRA indulás szükséges).*"
    )

    embed = discord.Embed(
        title="🚨 QRA SCRAMBLE — AZONNALI ELFOGÁSI RIASZTÁS 🚨",
        description=f"**Riasztást elrendelte:** {interaction.user.mention}\n**Feladat:** {ok}",
        color=0xE74C3C,
        timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(name=f"🎯 Célpont: {celpont.upper()}", value=target_details, inline=False)
    embed.add_field(name="🧭 Szektor / Pozíció", value=f"**{szektor}**", inline=True)
    embed.add_field(name="📻 Frekvencia", value=f"**{frekvencia}**", inline=True)
    embed.add_field(name="✈️ Online vHUF Egységek", value=vhuf_list_text, inline=False)
    embed.set_footer(text="vHUF Air Defense Command • ALPHA SCRAMBLE")

    await interaction.followup.send(
        content=f"{ping_text} **ALPHA SCRAMBLE! Azonnali felszállás / elfogási vektorok!**",
        embed=embed,
        allowed_mentions=discord.AllowedMentions(roles=True),
    )


if __name__ == "__main__":
    if not BOT_TOKEN:
        print("HIBA: Hiányzik a DISCORD_BOT_TOKEN!")
    else:
        threading.Thread(target=start_health_server, daemon=True).start()
        client.run(BOT_TOKEN)
