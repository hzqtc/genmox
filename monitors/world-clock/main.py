#!/usr/bin/env python3
"""GenMoX world clock monitor with availability swatches, live weather, sunrise/sunset, and copy submenus."""

from __future__ import annotations

import datetime
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CACHE_FILE = Path("/tmp/genmox-world-clock-cache.json")
WEATHER_TTL_SECONDS = 1800
HTTP_TIMEOUT = 6

CITY_CODES: dict[str, str] = {
    "Asia/Shanghai": "PVG",
    "Asia/Beijing": "PEK",
    "Asia/Hong_Kong": "HKG",
    "Asia/Taipei": "TPE",
    "Asia/Tokyo": "TYO",
    "Asia/Seoul": "SEL",
    "Asia/Singapore": "SIN",
    "Asia/Kolkata": "DEL",
    "Asia/Dubai": "DXB",
    "Europe/London": "LON",
    "Europe/Zurich": "ZRH",
    "Europe/Paris": "PAR",
    "Europe/Berlin": "BER",
    "Europe/Amsterdam": "AMS",
    "America/New_York": "NYC",
    "America/Los_Angeles": "LAX",
    "America/Chicago": "CHI",
    "America/Denver": "DEN",
    "America/Toronto": "YYZ",
    "America/Vancouver": "YVR",
    "Australia/Sydney": "SYD",
    "Pacific/Auckland": "AKL",
}

def weather_icon(code: int, is_day: bool = True) -> str:
    """Map WMO weather code + day/night flag to a monochrome text symbol."""
    if code in (0, 1):
        return "\u2600\uFE0E" if is_day else "\u263E"  # ☀︎ / ☾
    if code in (2, 3):
        return "\u2601\uFE0E"  # ☁︎
    if code in (45, 48):
        return "\u224B"  # ≋
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
        return "\u2602\uFE0E"  # ☂︎
    if code in (71, 73, 75, 77, 85, 86):
        return "\u2744\uFE0E"  # ❄︎
    if code in (95, 96, 99):
        return "\u26A1\uFE0E"  # ⚡︎
    return ""


def aqi_category(aqi: int | float) -> str:
    """Return US EPA AQI category label."""
    val = round(aqi)
    if val <= 50:
        return "Good"
    if val <= 100:
        return "Moderate"
    if val <= 150:
        return "Unhealthy for Sensitive"
    if val <= 200:
        return "Unhealthy"
    if val <= 300:
        return "Very Unhealthy"
    return "Hazardous"


def parse_zone_arg(arg: str) -> tuple[str, str, str]:
    """Parse `Asia/Shanghai`, `PVG=Asia/Shanghai`, or `BLR:Bangalore=Asia/Kolkata` into `(tz_name, city_name, short_code)`."""
    custom_code = ""
    custom_city = ""
    tz_name = arg.strip()
    if "=" in tz_name:
        prefix, tz_name = tz_name.split("=", 1)
        prefix = prefix.strip()
        tz_name = tz_name.strip()
        if ":" in prefix:
            custom_code, custom_city = prefix.split(":", 1)
            custom_code = custom_code.strip().upper()
            custom_city = custom_city.strip()
        else:
            custom_code = prefix.upper()

    city = custom_city or tz_name.split("/")[-1].replace("_", " ")
    if custom_code:
        code = custom_code
    elif tz_name in CITY_CODES:
        code = CITY_CODES[tz_name]
    else:
        letters = "".join(ch for ch in city if ch.isalpha()).upper()
        code = letters[:3] or tz_name[:3].upper()
    return tz_name, city, code


def time_of_day_icon(
    target_dt: datetime.datetime,
    sunrise_iso: str = "",
    sunset_iso: str = "",
) -> tuple[str, str]:
    """Return `(sf_symbol, hex_tint)` for morning, day, evening, or night."""
    now_mins = target_dt.hour * 60 + target_dt.minute
    sr_mins: int | None = None
    ss_mins: int | None = None
    if sunrise_iso and sunset_iso:
        try:
            sr = datetime.datetime.fromisoformat(sunrise_iso)
            ss = datetime.datetime.fromisoformat(sunset_iso)
            sr_mins = sr.hour * 60 + sr.minute
            ss_mins = ss.hour * 60 + ss.minute
        except ValueError:
            sr_mins = ss_mins = None

    if sr_mins is not None and ss_mins is not None:
        if sr_mins - 30 <= now_mins < sr_mins + 120:
            return "sunrise.fill", "#FBBF24"  # Morning
        if sr_mins + 120 <= now_mins < ss_mins - 60:
            return "sun.max.fill", "#FACC15"  # Day
        if ss_mins - 60 <= now_mins < ss_mins + 90:
            return "sunset.fill", "#FB923C"  # Evening
        return "moon.stars.fill", "#4F46E5"  # Night

    hour = target_dt.hour
    if 6 <= hour < 10:
        return "sunrise.fill", "#FBBF24"
    if 10 <= hour < 17:
        return "sun.max.fill", "#FACC15"
    if 17 <= hour < 21:
        return "sunset.fill", "#FB923C"
    return "moon.stars.fill", "#4F46E5"


def format_relative_badge(local_dt: datetime.datetime, target_dt: datetime.datetime) -> str:
    """Format offset relative to local time + day delta (e.g. `+16h · Tomorrow`)."""
    local_off = local_dt.utcoffset() or datetime.timedelta(0)
    target_off = target_dt.utcoffset() or datetime.timedelta(0)
    diff_mins = int((target_off - local_off).total_seconds() // 60)

    if diff_mins == 0:
        off_str = "Local"
    else:
        sign = "+" if diff_mins > 0 else "-"
        abs_mins = abs(diff_mins)
        h, m = divmod(abs_mins, 60)
        off_str = f"{sign}{h}h{m}m" if m else f"{sign}{h}h"

    day_delta = (target_dt.date() - local_dt.date()).days
    if day_delta == 1:
        return f"{off_str} · Tomorrow"
    if day_delta == -1:
        return f"{off_str} · Yesterday"
    if day_delta > 1 or day_delta < -1:
        return f"{off_str} · {target_dt.strftime('%b %-d')}"
    return off_str


def upcoming_dst_notice(target_dt: datetime.datetime, tz: ZoneInfo, horizon_days: int = 14) -> str:
    """Return a short notice if `tz` changes UTC offset within `horizon_days`, else empty."""
    base_off = target_dt.utcoffset()
    if base_off is None:
        return ""
    for days in range(1, horizon_days + 1):
        probe = (target_dt + datetime.timedelta(days=days)).astimezone(tz)
        probe_off = probe.utcoffset()
        if probe_off is not None and probe_off != base_off:
            verb = "starts" if probe_off > base_off else "ends"
            when = "tomorrow" if days == 1 else f"in {days}d"
            return f"DST {verb} {when}"
    return ""


def compute_work_overlap(local_dt: datetime.datetime, target_dt: datetime.datetime) -> str:
    """Describe overlapping 09:00–18:00 work hours between local and target timezones."""
    local_tz = local_dt.tzinfo
    target_tz = target_dt.tzinfo
    if local_tz is None or target_tz is None:
        return ""

    # Check each of the 24 hours starting from today 00:00 local time
    start_local = local_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    overlap_hours: list[int] = []
    for h in range(24):
        probe_local = start_local + datetime.timedelta(hours=h)
        probe_target = probe_local.astimezone(target_tz)
        if 9 <= probe_local.hour < 18 and 9 <= probe_target.hour < 18:
            overlap_hours.append(h)

    if not overlap_hours:
        return "No 9–6 work overlap"

    first_h = overlap_hours[0]
    last_h = overlap_hours[-1] + 1
    if 9 <= local_dt.hour < 18 and 9 <= target_dt.hour < 18:
        return f"In work overlap now ({first_h:02d}:00–{last_h:02d}:00 local)"
    return f"Work overlap: {first_h:02d}:00–{last_h:02d}:00 local"


def _http_get_json(url: str) -> dict[str, Any] | None:
    req = urllib.request.Request(url, headers={"User-Agent": "GenMoX-WorldClock/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return None


def load_cache(path: Path = CACHE_FILE) -> dict[str, Any]:
    if not path.is_file():
        return {"coords": {}, "weather": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "coords": dict(data.get("coords") or {}),
                "weather": dict(data.get("weather") or {}),
            }
    except (OSError, json.JSONDecodeError):
        pass
    return {"coords": {}, "weather": {}}


def save_cache(cache: dict[str, Any], path: Path = CACHE_FILE) -> None:
    try:
        path.write_text(json.dumps(cache), encoding="utf-8")
    except OSError:
        pass


def _city_cache_key(tz_name: str, city: str) -> str:
    return f"{tz_name}:{city}"


def fetch_city_weather(
    tz_name: str,
    city: str,
    cache: dict[str, Any],
    now_ts: float,
) -> tuple[dict[str, Any] | None, dict[str, float] | None]:
    """Return `(weather_dict, new_coords_if_fetched)` using cached Open-Meteo data."""
    key = _city_cache_key(tz_name, city)
    cached_w = cache["weather"].get(key)
    if (
        isinstance(cached_w, dict)
        and (now_ts - float(cached_w.get("fetched_at") or 0)) < WEATHER_TTL_SECONDS
    ):
        return cached_w, None

    coords = cache["coords"].get(key)
    new_coords: dict[str, float] | None = None
    if not (isinstance(coords, dict) and "lat" in coords and "lon" in coords):
        q = urllib.parse.urlencode({"name": city, "count": 1, "language": "en", "format": "json"})
        geo = _http_get_json(f"https://geocoding-api.open-meteo.com/v1/search?{q}")
        results = (geo or {}).get("results") or []
        if not results:
            return cached_w if isinstance(cached_w, dict) else None, None
        lat = float(results[0]["latitude"])
        lon = float(results[0]["longitude"])
        coords = {"lat": lat, "lon": lon}
        new_coords = coords

    params = urllib.parse.urlencode(
        {
            "latitude": coords["lat"],
            "longitude": coords["lon"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,is_day",
            "daily": "sunrise,sunset",
            "timezone": tz_name,
            "forecast_days": 1,
        }
    )
    resp = _http_get_json(f"https://api.open-meteo.com/v1/forecast?{params}")
    if not resp:
        return cached_w if isinstance(cached_w, dict) else None, new_coords

    aqi_params = urllib.parse.urlencode(
        {
            "latitude": coords["lat"],
            "longitude": coords["lon"],
            "current": "us_aqi",
        }
    )
    aqi_resp = _http_get_json(f"https://air-quality-api.open-meteo.com/v1/air-quality?{aqi_params}")
    us_aqi = ((aqi_resp or {}).get("current") or {}).get("us_aqi")

    current = resp.get("current") or {}
    daily = resp.get("daily") or {}
    sunrise_list = daily.get("sunrise") or []
    sunset_list = daily.get("sunset") or []

    weather: dict[str, Any] = {
        "temp_c": current.get("temperature_2m"),
        "feels_like_c": current.get("apparent_temperature"),
        "humidity": current.get("relative_humidity_2m"),
        "weather_code": current.get("weather_code"),
        "is_day": current.get("is_day", 1),
        "us_aqi": us_aqi,
        "sunrise": sunrise_list[0] if sunrise_list else "",
        "sunset": sunset_list[0] if sunset_list else "",
        "fetched_at": now_ts,
    }
    return weather, new_coords


def format_sun_summary(sunrise_iso: str, sunset_iso: str) -> str:
    """Format `2026-12-07T06:41` + `2026-12-07T16:52` into `↑6:41AM ↓4:52PM (10h11m)`."""
    if not sunrise_iso or not sunset_iso:
        return ""
    try:
        sr = datetime.datetime.fromisoformat(sunrise_iso)
        ss = datetime.datetime.fromisoformat(sunset_iso)
    except ValueError:
        return ""
    mins = max(0, int((ss - sr).total_seconds() // 60))
    h, m = divmod(mins, 60)
    sr_str = sr.strftime("%-I:%M%p")
    ss_str = ss.strftime("%-I:%M%p")
    return f"↑{sr_str} ↓{ss_str} ({h}h{m:02d}m)"


def build_output(
    zone_args: list[str],
    now_local: datetime.datetime,
    weather_by_tz: dict[str, dict[str, Any] | None],
) -> dict[str, Any]:
    menus: list[dict[str, Any]] = []
    bar_text = ""

    for idx, arg in enumerate(zone_args):
        tz_name, city, code = parse_zone_arg(arg)
        try:
            tz = ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            menus.append({"text": f"Unknown timezone: {tz_name}", "imagecolor": "#FF9E6D"})
            continue

        target_dt = now_local.astimezone(tz)
        time_24 = target_dt.strftime("%H:%M")
        time_12 = target_dt.strftime("%-I:%M %p")
        tz_abbr = target_dt.tzname() or ""
        local_abbr = now_local.tzname() or ""

        if idx == 0:
            bar_text = f"{code} {time_24}"

        weather = weather_by_tz.get(_city_cache_key(tz_name, city)) or weather_by_tz.get(tz_name)
        sub_parts: list[str] = []
        if isinstance(weather, dict):
            temp_c = weather.get("temp_c")
            wcode = weather.get("weather_code")
            is_day = bool(weather.get("is_day", 1))
            if isinstance(temp_c, (int, float)):
                icon = weather_icon(int(wcode), is_day=is_day) if isinstance(wcode, (int, float)) else ""
                sub_parts.append(f"{icon} {round(temp_c)}°C" if icon else f"{round(temp_c)}°C")
            us_aqi = weather.get("us_aqi")
            if isinstance(us_aqi, (int, float)):
                sub_parts.append(f"AQI {round(us_aqi)}")
            sun = format_sun_summary(str(weather.get("sunrise") or ""), str(weather.get("sunset") or ""))
            if sun:
                sub_parts.append(sun)

        dst_note = upcoming_dst_notice(target_dt, tz)
        if dst_note:
            sub_parts.append(dst_note)

        copy_time = f"{time_12} {tz_abbr} ({target_dt.strftime('%a, %b %-d')})".strip()
        day_suffix = (
            f" ({target_dt.strftime('%a')})"
            if target_dt.date() != now_local.date()
            else ""
        )
        copy_conv = (
            f"{now_local.strftime('%-I:%M %p')} {local_abbr} → "
            f"{time_12} {tz_abbr}{day_suffix}"
        )
        overlap_text = compute_work_overlap(now_local, target_dt)
        time_is_url = f"https://time.is/{city.replace(' ', '_')}"
        forecast_url = f"https://www.google.com/search?q={urllib.parse.quote_plus(f'{city} weather')}"

        info_items: list[dict[str, Any]] = []
        if isinstance(weather, dict):
            detail_parts: list[str] = []
            feels = weather.get("feels_like_c")
            hum = weather.get("humidity")
            if isinstance(feels, (int, float)):
                detail_parts.append(f"Feels like {round(feels)}°C")
            if isinstance(hum, (int, float)):
                detail_parts.append(f"Humidity {round(hum)}%")
            if detail_parts:
                info_items.append({"text": " · ".join(detail_parts)})
            us_aqi = weather.get("us_aqi")
            if isinstance(us_aqi, (int, float)):
                info_items.append({"text": f"AQI {round(us_aqi)} · {aqi_category(us_aqi)}"})
        if overlap_text:
            info_items.append({"text": overlap_text})

        submenus: list[dict[str, Any]] = [
            {"text": "Copy time", "subtext": copy_time, "copy": copy_time},
            {"text": "Copy conversion", "subtext": copy_conv, "copy": copy_conv},
            {"text": "-"},
        ]
        if info_items:
            submenus.extend(info_items)
            submenus.append({"text": "-"})
        submenus.append({"text": "Open forecast", "click": ["/usr/bin/open", forecast_url]})
        submenus.append({"text": "Open on time.is", "click": ["/usr/bin/open", time_is_url]})

        sunrise_iso = str(weather.get("sunrise") or "") if isinstance(weather, dict) else ""
        sunset_iso = str(weather.get("sunset") or "") if isinstance(weather, dict) else ""
        tod_symbol, tod_color = time_of_day_icon(target_dt, sunrise_iso, sunset_iso)
        menus.append(
            {
                "text": f"{time_24}  {city} ({code})",
                "subtext": " · ".join(sub_parts) if sub_parts else target_dt.strftime("%a, %b %-d"),
                "badge": format_relative_badge(now_local, target_dt),
                "imagesymbol": tod_symbol,
                "imagecolor": tod_color,
                "submenus": submenus,
            }
        )

    return {
        "text": bar_text or "Clock",
        "menus": menus,
    }


def main() -> None:
    zone_args = sys.argv[1:]
    if not zone_args:
        print(json.dumps({"text": "No timezones", "menus": [{"text": "Pass timezone args (e.g. Asia/Shanghai)"}]}))
        return

    now_local = datetime.datetime.now().astimezone()
    now_ts = time.time()
    cache = load_cache()
    parsed = [parse_zone_arg(a) for a in zone_args]

    weather_by_tz: dict[str, dict[str, Any] | None] = {}
    cache_dirty = False

    def _worker(item: tuple[str, str, str]) -> tuple[str, dict[str, Any] | None, dict[str, float] | None]:
        tz_name, city, _ = item
        w, new_coords = fetch_city_weather(tz_name, city, cache, now_ts)
        return _city_cache_key(tz_name, city), w, new_coords

    with ThreadPoolExecutor(max_workers=min(8, len(parsed))) as pool:
        for key, w, new_coords in pool.map(_worker, parsed):
            weather_by_tz[key] = w
            if new_coords is not None:
                cache["coords"][key] = new_coords
                cache_dirty = True
            if w is not None and w.get("fetched_at") == now_ts:
                cache["weather"][key] = w
                cache_dirty = True

    if cache_dirty:
        save_cache(cache)

    print(json.dumps(build_output(zone_args, now_local, weather_by_tz)))


if __name__ == "__main__":
    main()
