# Zip code -> lat/lon -> NWS forecast lookup.
#
# Kept separate from bot.py so the fetching logic can be tested or reused
# without spinning up Discord.

import ctypes
import ctypes.util
import gc

import aiohttp

# NWS requires a descriptive User-Agent with contact info, or requests
# may be throttled/rejected.
USER_AGENT = "weather-discord (https://github.com/DingVersion3/weather-discord)"

ZIPPOPOTAM_URL = "https://api.zippopotam.us/us/{zip_code}"
NWS_POINTS_URL = "https://api.weather.gov/points/{lat},{lon}"

# hard caps on the connection pool. Without these aiohttp sizes the
# pool dynamically and can hold a growing number of idle connections, each
# with its own buffers and TLS state.
POOL_LIMIT = 4           # total simultaneous connections, process-wide
POOL_LIMIT_PER_HOST = 2  # per host (we only ever talk to two hosts)
DNS_CACHE_TTL = 300      # seconds; bounded so stale entries do not accumulate
KEEPALIVE_TIMEOUT = 30   # seconds an idle connection is kept before closing
REQUEST_TIMEOUT = 15     # seconds; prevents hung requests holding buffers

_session = None

# handle to libc so we can hand freed heap back to the OS.
_libc = None


def _get_libc():
    # glibc's allocator keeps freed memory in its own arenas rather than
    # returning it to the kernel, which is why RSS never drops. malloc_trim
    # forces that release. Linux/glibc only -- no-op elsewhere.
    global _libc
    if _libc is None:
        try:
            _libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        except Exception:
            _libc = False
    return _libc


def release_free_memory():
    # Collect unreachable objects, then tell glibc to
    # return the freed arenas to the OS so RSS actually falls.
    gc.collect()
    libc = _get_libc()
    if libc and hasattr(libc, "malloc_trim"):
        try:
            libc.malloc_trim(0)
        except Exception:
            pass


async def get_session() -> aiohttp.ClientSession:
    # session now built with an explicitly bounded connector.
    global _session
    if _session is None or _session.closed:
        connector = aiohttp.TCPConnector(
            limit=POOL_LIMIT,
            limit_per_host=POOL_LIMIT_PER_HOST,
            ttl_dns_cache=DNS_CACHE_TTL,
            keepalive_timeout=KEEPALIVE_TIMEOUT,
            enable_cleanup_closed=True,  # reclaim sockets stuck in closing state
        )
        _session = aiohttp.ClientSession(
            headers={"User-Agent": USER_AGENT},
            connector=connector,
            timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
        )
    return _session


async def close_session():
    global _session
    if _session is not None and not _session.closed:
        await _session.close()
        _session = None
    release_free_memory()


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
    async with session.get(url) as resp:
        if resp.status == 404:
            raise WeatherLookupError("That location is outside NWS coverage (US only).")
        if resp.status != 200:
            raise WeatherLookupError("NWS lookup failed. Try again later.")
        data = await resp.json()

    return data["properties"]["forecast"]


async def get_forecast_periods(session: aiohttp.ClientSession, forecast_url: str) -> list[dict]:
    # Fetch the actual forecast periods from the grid endpoint.
    async with session.get(forecast_url) as resp:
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
    session = await get_session()

    lat, lon, place_name = await get_coords_for_zip(session, zip_code)
    forecast_url = await get_forecast_url(session, lat, lon)
    periods = await get_forecast_periods(session, forecast_url)

    if not periods:
        raise WeatherLookupError("NWS returned no forecast data for that location.")

    # the NWS forecast payload is large and we keep only 3 periods
    # of it. Copy those out so the rest of the parsed JSON can be freed
    # instead of being pinned by references into the original structure.
    result = {
        "place_name": place_name,
        "current": dict(periods[0]),
        "upcoming": [dict(p) for p in periods[1:3]],
    }

    del periods
    return result