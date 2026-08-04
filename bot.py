import os

import discord
from discord import app_commands
from dotenv import load_dotenv

# import close_session so the shared HTTP session shuts down cleanly.
from weather import get_weather_for_zip, WeatherLookupError, close_session

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()


# subclassed Client so we can hook shutdown and close the session.
class WeatherBot(discord.Client):
    async def close(self):
        await close_session()
        await super().close()


client = WeatherBot(intents=intents)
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


if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError("DISCORD_TOKEN not found. Copy .env.example to .env and fill it in.")
    client.run(TOKEN)