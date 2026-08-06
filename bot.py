import os

import discord
from discord import app_commands
from dotenv import load_dotenv

# also import release_free_memory to trim the heap after each command.
from weather import (
    get_weather_for_zip,
    WeatherLookupError,
    close_session,
    release_free_memory,
)

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()


class WeatherBot(discord.Client):
    async def close(self):
        await close_session()
        await super().close()


# max_messages=None disables discord.py's message cache. By default
# it retains up to 1000 messages from your server's traffic -- growth that has
# nothing to do with /weather calls. This bot never reads history, so it is
# pure overhead.
# chunk_guilds_at_startup=False stops the bot downloading and holding
# the full member list of every guild it joins.
client = WeatherBot(
    intents=intents,
    max_messages=None,
    chunk_guilds_at_startup=False,
)
tree = app_commands.CommandTree(client)


@client.event
async def on_ready():
    await tree.sync()
    print(f"Logged in as {client.user}")


@tree.command(name="weather", description="Get the current weather and short forecast for a US zip code")
@app_commands.describe(zipcode="A 5-digit US zip code")
async def weather(interaction: discord.Interaction, zipcode: str):
    await interaction.response.defer()

    try:
        result = await get_weather_for_zip(zipcode)
    except WeatherLookupError as e:
        await interaction.followup.send(f"⚠️ {e}")
        return
    except Exception:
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

    # drop references and hand freed heap back to the OS so RSS
    # falls after each command instead of only ever rising.
    del result, current, upcoming, embed
    release_free_memory()


if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError("DISCORD_TOKEN not found. Copy .env.example to .env and fill it in.")
    client.run(TOKEN)