# Drone flight conditions lookup: lat/lon -> Open-Meteo HRRR.
#
# Separate from weather.py on purpose. /weather stays on NWS and is not
# affected by anything in this module. The two share only the HTTP session
# so the process keeps one bounded connection pool.
#
# Open-Meteo is used here because NWS surface forecasts stop at 10 m, and
# the whole point of this command is the wind gradient between the ground
# and the 400 ft Part 107 ceiling.

import logging
from datetime import datetime, timedelta, timezone as dt_timezone

from weather import get_session

log = logging.getLogger(__name__)

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

# HRRR: NOAA's high-resolution rapid-refresh model. ~3 km grid, hourly
# updates, CONUS only. The right model near the ground; no fallback by
# design, so coverage gaps surface as a clear error instead of silently
# degrading to a coarse global model.
MODEL = "ncep_hrrr_conus"

# Wind heights we report. HRRR gives 10 m and 80 m natively; 120 m is
# derived by Open-Meteo, scaled from the model's 100 m field with a power
# law. There is no 40 m for this model (that is a GEM Canada field).
# 120 m is ~394 ft, effectively the Part 107 400 ft AGL ceiling.
WIND_HEIGHTS_M = [10, 80, 120]

# Note: precipitation_probability is NOT available from HRRR (it comes from
# GFS025/NBM), so we use precipitation amount instead, which HRRR does have.
HOURLY_VARS = [
    "wind_speed_10m",
    "wind_speed_80m",
    "wind_speed_120m",
    "wind_direction_10m",
    "wind_direction_120m",
    "wind_gusts_10m",
    "temperature_2m",
    "precipitation",
    "visibility",
    "cloud_cover_low",
]

# Offsets offered by the /droneweather "when" dropdown.
WHEN_CHOICES = [
    ("Now", 0),
    ("+1 hour", 1),
    ("+3 hours", 3),
    ("+6 hours", 6),
    ("+12 hours", 12),
]

# HRRR runs out to 18 hours, extending to 48 on the 0/6/12/18Z runs. Cap at
# 18 so a request never silently falls off the end of a short run.
MAX_OFFSET_HOURS = 18


class DroneLookupError(Exception):
    # Raised for any expected failure in the coordinate -> conditions pipeline.
    pass


def m_to_ft(meters: float) -> int:
    return round(meters * 3.28084)


def extrapolate_wind(v_low: float, h_low: int, v_high: float, h_high: int, h_target: int):
    # Wind power law: v(h) = v_ref * (h / h_ref) ** alpha
    #
    # HRRR does not return a 120 m wind, so we fit the exponent from the two
    # heights it DOES give us (10 m and 80 m) and extrapolate. Fitting alpha
    # from real data beats assuming a textbook value, but the result is still
    # a computed estimate and is labelled as such everywhere it is shown.
    if v_low is None or v_high is None:
        return None
    if v_low <= 0 or v_high <= 0:
        # Log is undefined at zero; dead calm extrapolates to dead calm.
        return round(v_high, 1)
    try:
        import math
        alpha = math.log(v_high / v_low) / math.log(h_high / h_low)
        return round(v_high * (h_target / h_high) ** alpha, 1)
    except (ValueError, ZeroDivisionError):
        return None


def degrees_to_compass(degrees) -> str:
    # 16-point compass. Returns empty string if the API gave us nothing.
    if degrees is None:
        return ""
    points = [
        "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
        "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
    ]
    return points[round(degrees / 22.5) % 16]


def parse_coordinates(raw: str) -> tuple[float, float]:
    # Accepts what Google Maps right-click puts on the clipboard:
    #   "34.4208, -119.6982"  /  "34.4208,-119.6982"  /  "34.4208 -119.6982"
    if not raw or not raw.strip():
        raise DroneLookupError("No coordinates given. Example: `34.4208, -119.6982`")

    cleaned = raw.strip().replace(",", " ")
    parts = [p for p in cleaned.split() if p]

    if len(parts) != 2:
        raise DroneLookupError(
            "Couldn't read those coordinates. Expected two numbers, "
            "like `34.4208, -119.6982`"
        )

    try:
        lat = float(parts[0])
        lon = float(parts[1])
    except ValueError:
        raise DroneLookupError(
            "Coordinates must be numbers, like `34.4208, -119.6982`"
        )

    if not (-90 <= lat <= 90):
        raise DroneLookupError(f"Latitude {lat} is out of range (must be -90 to 90).")
    if not (-180 <= lon <= 180):
        raise DroneLookupError(f"Longitude {lon} is out of range (must be -180 to 180).")

    return lat, lon


def _find_time_index(times: list[str], utc_offset_seconds: int, offset_hours: int) -> int:
    # Open-Meteo returns local timestamps ("2026-08-08T14:00") because we
    # request timezone=auto. Work out the target local hour and find it.
    now_local = datetime.now(dt_timezone.utc) + timedelta(seconds=utc_offset_seconds)
    target = (now_local + timedelta(hours=offset_hours)).replace(
        minute=0, second=0, microsecond=0, tzinfo=None
    )
    target_str = target.strftime("%Y-%m-%dT%H:00")

    if target_str in times:
        return times.index(target_str)

    # Fall back to the first slot at or after the target, in case the model
    # run starts later than expected.
    for i, t in enumerate(times):
        if t >= target_str:
            return i

    raise DroneLookupError("That time is beyond the available forecast range.")


async def get_drone_conditions(lat: float, lon: float, offset_hours: int = 0) -> dict:
    # Full pipeline: coordinates -> HRRR hourly slice.
    #
    # Returns a dict with elevation, local time, the wind gradient, and
    # surface conditions. No verdict, no thresholds -- just the numbers.
    if not (0 <= offset_hours <= MAX_OFFSET_HOURS):
        raise DroneLookupError(f"Time offset must be 0 to {MAX_OFFSET_HOURS} hours.")

    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": ",".join(HOURLY_VARS),
        "models": MODEL,
        "wind_speed_unit": "mph",
        "temperature_unit": "fahrenheit",
        "timezone": "auto",
        "precipitation_unit": "inch",
        "forecast_days": 2,
    }

    session = await get_session()

    async with session.get(OPEN_METEO_URL, params=params) as resp:
        if resp.status == 400:
            body = await resp.text()
            # Open-Meteo signals an out-of-domain coordinate with a 400 and
            # this reason string, not with an empty result set. Anything else
            # at 400 is a malformed request on our side.
            if "no data is available" in body.lower():
                log.info("Outside HRRR coverage: %s,%s", lat, lon)
                raise DroneLookupError(
                    "No high-resolution data for that location. Coverage is the "
                    "continental US only -- not Hawaii, Alaska, or outside North America."
                )
            log.warning("Open-Meteo rejected request for %s,%s: %s", lat, lon, body[:300])
            raise DroneLookupError(
                "The weather model rejected that request. This is a bug, not "
                "your input -- check the bot logs."
            )
        if resp.status != 200:
            log.warning("Open-Meteo returned HTTP %s for %s,%s", resp.status, lat, lon)
            raise DroneLookupError("Weather model lookup failed. Try again later.")
        data = await resp.json()

    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []

    if not times:
        raise DroneLookupError(
            "No HRRR data for that location. Coverage is the continental US only."
        )

    idx = _find_time_index(times, data.get("utc_offset_seconds", 0), offset_hours)

    def at(var: str):
        series = hourly.get(var) or []
        return series[idx] if idx < len(series) else None

    # HRRR returns nulls rather than an error when a coordinate falls outside
    # the model domain, so an all-null wind column is the real coverage check.
    winds = [at(f"wind_speed_{h}m") for h in WIND_HEIGHTS_M]
    if all(w is None for w in winds):
        raise DroneLookupError(
            "No HRRR data for that location. Coverage is the continental US only."
        )

    # HRRR returns no 120 m wind, so derive it from 10 m and 80 m.
    wind_values = {h: at(f"wind_speed_{h}m") for h in WIND_HEIGHTS_M}
    estimated_heights = set()
    if wind_values.get(120) is None:
        derived = extrapolate_wind(wind_values.get(10), 10, wind_values.get(80), 80, 120)
        if derived is not None:
            wind_values[120] = derived
            estimated_heights.add(120)

    # Visibility comes back in metres; convert to statute miles.
    # Docs confirm visibility is reported in metres.
    # Aviation reports visibility capped at 10 statute miles; beyond that the
    # exact figure carries no useful meaning.
    vis_m = at("visibility")
    if vis_m is None:
        vis_mi = None
    else:
        raw_mi = vis_m / 1609.34
        vis_mi = "10+" if raw_mi >= 10 else round(raw_mi, 1)

    return {
        "latitude": data.get("latitude", lat),
        "longitude": data.get("longitude", lon),
        "elevation_ft": m_to_ft(data["elevation"]) if data.get("elevation") is not None else None,
        "local_time": times[idx],
        "offset_hours": offset_hours,
        "winds": [
            {
                "height_m": h,
                "height_ft": m_to_ft(h),
                "speed_mph": wind_values.get(h),
                "estimated": h in estimated_heights,
                "direction": degrees_to_compass(at(f"wind_direction_{h}m"))
                if h == 10 else "",
            }
            for h in WIND_HEIGHTS_M
        ],
        "has_estimate": bool(estimated_heights),
        "gusts_mph": at("wind_gusts_10m"),
        "temperature_f": at("temperature_2m"),
        "visibility_mi": vis_mi,
        "precip_in": at("precipitation"),
        "cloud_cover_low": at("cloud_cover_low"),
    }