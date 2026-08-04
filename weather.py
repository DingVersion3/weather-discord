# Zip code -> lat/lon -> NWS forecast lookup.
#
# Kept separate from bot.py so the fetching logic can be tested or reused
# without spinning up Discord.

import aiohttp

# NWS requires a descriptive User-Agent with contact info, or requests
# may be throttled/rejected.
USER_AGENT = "weather-discord (https://github.com/DingVersion3/weather-discord)"

ZIPPOPOTAM_URL = "https://api.zippopotam.us/us/{zip_code}"
NWS_POINTS_URL = "https://api.weather.gov/points/{lat},{lon}"


class WeatherLookupError(Exception):
    # Raised for any expected failure in the zip -> forecast pipeline.
    pass


async def get_coords_for_zip(session: aiohttp.ClientSession, zip_code: str) -> tuple[float, float, str]:
    # Return (lat, lon, place_name) for a US zip code.
    url = ZIPPOPOTAM_URL.format(zip_code=zip_code)
    async with session.get(url) as resp:
        if resp.status == 404:
            raise WeatherLookupError(f"'{zip_code}' doesn't look like a valid US zip code.")
        if resp.status != 200:
            raise WeatherLookupError("Couldn't look up that zip code right now. Try again later.")
        data = await resp.json()

    place = data["places"][0]
    lat = float(place["latitude"])
    lon = float(place["longitude"])
    place_name = f"{place['place name']}, {place['state abbreviation']}"
    return lat, lon, place_name


async def get_forecast_url(session: aiohttp.ClientSession, lat: float, lon: float) -> str:
    # Given coordinates, ask NWS which grid forecast endpoint to use.
    url = NWS_POINTS_URL.format(lat=lat, lon=lon)
    headers = {"User-Agent": USER_AGENT}
    async with session.get(url, headers=headers) as resp:
        if resp.status == 404:
            raise WeatherLookupError("That location is outside NWS coverage (US only).")
        if resp.status != 200:
            raise WeatherLookupError("NWS lookup failed. Try again later.")
        data = await resp.json()

    return data["properties"]["forecast"]


async def get_forecast_periods(session: aiohttp.ClientSession, forecast_url: str) -> list[dict]:
    # Fetch the actual forecast periods from the grid endpoint.
    headers = {"User-Agent": USER_AGENT}
    async with session.get(forecast_url, headers=headers) as resp:
        if resp.status != 200:
            raise WeatherLookupError("NWS forecast fetch failed. Try again later.")
        data = await resp.json()

    return data["properties"]["periods"]


async def get_weather_for_zip(zip_code: str) -> dict:
    # Full pipeline: zip -> coords -> forecast.
    #
    # Returns a dict with:
    #   - place_name: str
    #   - current: dict (first forecast period, e.g. "Today"/"Tonight")
    #   - upcoming: list[dict] (next couple periods after current)
    async with aiohttp.ClientSession() as session:
        lat, lon, place_name = await get_coords_for_zip(session, zip_code)
        forecast_url = await get_forecast_url(session, lat, lon)
        periods = await get_forecast_periods(session, forecast_url)

    if not periods:
        raise WeatherLookupError("NWS returned no forecast data for that location.")

    return {
        "place_name": place_name,
        "current": periods[0],
        "upcoming": periods[1:3],  # next couple of periods for a short outlook
    }