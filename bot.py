import logging
import os

import discord
from discord import app_commands
from dotenv import load_dotenv

from drone import (
    get_drone_conditions,
    parse_coordinates,
    DroneLookupError,
    WHEN_CHOICES,
)
from weather import (
    get_weather_for_zip,
    WeatherLookupError,
    close_session,
    release_free_memory,
)

# logging to stdout, which PM2 captures. Previously a generic
# exception in a command handler was swallowed silently and nothing reached
# the logs at all.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[logging.StreamHandler()],
)
log = logging.getLogger("bot")

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()


class WeatherBot(discord.Client):
    async def close(self):
        await close_session()
        await super().close()


client = WeatherBot(
    intents=intents,
    max_messages=None,
    chunk_guilds_at_startup=False,
)
tree = app_commands.CommandTree(client)


@client.event
async def on_ready():
    await tree.sync()
    log.info("Logged in as %s", client.user)


def fmt(value, unit: str = "") -> str:
    # Any field can come back null; show that rather than crashing.
    if value is None:
        return "n/a"
    return f"{value}{unit}"


@tree.command(name="weather", description="Get the current weather and short forecast for a US zip code")
@app_commands.describe(zipcode="A 5-digit US zip code")
async def weather(interaction: discord.Interaction, zipcode: str):
    await interaction.response.defer()

    try:
        result = await get_weather_for_zip(zipcode)
    except WeatherLookupError as e:
        # expected failures now logged as one-liners.
        log.info("/weather zip=%s failed: %s", zipcode, e)
        await interaction.followup.send(f"⚠️ {e}")
        return
    except Exception:
        # full traceback to PM2 instead of silent swallow.
        log.exception("/weather zip=%s unexpected error", zipcode)
        await interaction.followup.send("⚠️ Something went wrong fetching the weather. Try again later.")
        return

    current = result["current"]
    upcoming = result["upcoming"]

    embed = discord.Embed(
        title=f"Weather for {result['place_name']}",
        description=f"**{current['name']}**: {current['detailedForecast']}",
        color=discord.Color.blue(),
    )
    embed.add_field(name="Temperature", value=f"{current['temperature']}°{current['temperatureUnit']}", inline=True)
    embed.add_field(name="Wind", value=f"{current['windSpeed']} {current['windDirection']}", inline=True)
    embed.add_field(name="Conditions", value=current["shortForecast"], inline=True)

    for period in upcoming:
        embed.add_field(
            name=period["name"],
            value=f"{period['shortForecast']}, {period['temperature']}°{period['temperatureUnit']}",
            inline=False,
        )

    embed.set_footer(text="Source: National Weather Service (weather.gov)")

    await interaction.followup.send(embed=embed)

    del result, current, upcoming, embed
    release_free_memory()


@tree.command(
    name="droneweather",
    description="Wind profile from ground to 400 ft for a specific coordinate",
)
@app_commands.describe(
    coordinates="Latitude, longitude. Right-click in Google Maps to copy, e.g. 34.4208, -119.6982",
    when="Which forecast hour to show. Defaults to now.",
)
@app_commands.choices(
    when=[app_commands.Choice(name=label, value=hours) for label, hours in WHEN_CHOICES]
)
async def droneweather(
    interaction: discord.Interaction,
    coordinates: str,
    when: app_commands.Choice[int] = None,
):
    await interaction.response.defer()

    offset = when.value if when is not None else 0
    when_label = when.name if when is not None else "Now"

    try:
        lat, lon = parse_coordinates(coordinates)
        result = await get_drone_conditions(lat, lon, offset)
    except DroneLookupError as e:
        log.info("/droneweather coords=%r offset=%s failed: %s", coordinates, offset, e)
        await interaction.followup.send(f"⚠️ {e}")
        return
    except Exception:
        log.exception("/droneweather coords=%r offset=%s unexpected error", coordinates, offset)
        await interaction.followup.send("⚠️ Something went wrong fetching conditions. Try again later.")
        return

    # Monospace block inside the embed so the gradient columns line up.
    lines = []
    for w in result["winds"]:
        speed = fmt(w["speed_mph"], " mph")
        mark = " *" if w.get("estimated") else "  "
        direction = f" {w['direction']}" if w["direction"] else ""
        lines.append(f"{w['height_m']:>4} m ({w['height_ft']:>3} ft AGL)  {speed:>9}{mark}{direction}")
    gradient = "```\n" + "\n".join(lines) + "\n```"

    time_note = result["local_time"].replace("T", " ")
    if offset:
        time_note = f"{time_note} local ({when_label})"
    else:
        time_note = f"{time_note} local (now)"

    embed = discord.Embed(
        title=f"Flight conditions at {result['latitude']}, {result['longitude']}",
        description=(
            f"{time_note}\n"
            f"Ground elevation {fmt(result['elevation_ft'], ' ft')}\n\n"
            f"**Winds aloft** (above ground level)\n{gradient}"
            + (
                "\\* 120 m is extrapolated from the 10 m and 80 m values "
                "using a power-law fit; HRRR does not forecast it directly.\n"
                if result.get("has_estimate") else ""
            )
            + "120 m is about 394 ft AGL, roughly the Part 107 ceiling."
        ),
        color=discord.Color.dark_teal(),
    )

    embed.add_field(name="Surface gusts", value=fmt(result["gusts_mph"], " mph"), inline=True)
    embed.add_field(name="Temperature", value=fmt(result["temperature_f"], "°F"), inline=True)
    embed.add_field(name="Visibility", value=fmt(result["visibility_mi"], " mi"), inline=True)
    embed.add_field(name="Precipitation (past hr)", value=fmt(result["precip_in"], " in"), inline=True)
    # Labelled as coverage, with the altitude band, so it cannot be read
    # as a cloud ceiling height.
    embed.add_field(
        name="Low cloud cover (below 2 km)",
        value=fmt(result["cloud_cover_low"], "% of sky"),
        inline=True,
    )

    embed.set_footer(
        text=(
            "Model forecast (HRRR), not observed conditions. "
            "Does not check airspace, TFRs, or authorization."
        )
    )

    await interaction.followup.send(embed=embed)

    del result, embed, lines, gradient
    release_free_memory()


if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError("DISCORD_TOKEN not found. Copy .env.example to .env and fill it in.")
    client.run(TOKEN)