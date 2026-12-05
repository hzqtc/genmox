from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import ephem  # type: ignore

BEIJING_TZ = ZoneInfo("Asia/Shanghai")

# 24节气的名称（按顺序）
SOLAR_TERM_NAMES = [
    "小寒",
    "大寒",
    "立春",
    "雨水",
    "惊蛰",
    "春分",
    "清明",
    "谷雨",
    "立夏",
    "小满",
    "芒种",
    "夏至",
    "小暑",
    "大暑",
    "立秋",
    "处暑",
    "白露",
    "秋分",
    "寒露",
    "霜降",
    "立冬",
    "小雪",
    "大雪",
    "冬至",
]


def angle_diff(a: float, b: float) -> float:
    d = (a - b) % 360
    return min(d, 360 - d)


def solar_longitude(date) -> float:
    # Apparent geocentric ecliptic longitude of date (accounts for precession/nutation)
    sun = ephem.Sun(date)
    ecl = ephem.Ecliptic(sun, epoch=date)
    return (float(ecl.lon) * 180.0 / ephem.pi) % 360.0


def find_solar_term(year) -> dict:
    """计算指定年份24节气并返回北京时间"""
    target_longitudes = [(i * 15 + 285) % 360 for i in range(24)]
    results_utc = {}
    start_date = datetime(year, 1, 1)
    end_date = datetime(year + 1, 1, 1)

    date = start_date
    for idx, term in enumerate(SOLAR_TERM_NAMES):
        target = target_longitudes[idx]

        # Rough search by day
        date = date.replace(hour=0, minute=0)
        step = timedelta(days=1)
        while date < end_date:
            if angle_diff(solar_longitude(date), target) < 5:
                break
            date += step

        # Refine search by hour (Sun moves ~0.042 deg/hour, so < 0.05 gets within ~1h)
        date = max(date - timedelta(days=1), start_date)
        step = timedelta(hours=1)
        while date < end_date:
            if angle_diff(solar_longitude(date), target) < 0.05:
                break
            date += step

        # Finally search by minute in a +/- 60 minute window around the crossing
        step = timedelta(minutes=1)
        window_start = max(date - timedelta(minutes=60), start_date)
        best_date = date
        min_diff = 1e9
        for i in range(121):
            d = window_start + i * step
            diff = angle_diff(solar_longitude(d), target)
            if diff < min_diff:
                min_diff = diff
                best_date = d

        results_utc[term] = best_date

    # Convert UTC timestamps to Beijing time (UTC+8, standard for Chinese solar terms)
    results_beijing = {}
    for term, dt_utc in results_utc.items():
        dt_bj = dt_utc.replace(tzinfo=timezone.utc).astimezone(BEIJING_TZ).replace(tzinfo=None)
        results_beijing[term] = dt_bj

    return results_beijing


def next_solar_term(date: datetime) -> tuple[datetime, str]:
    for term, dt in find_solar_term(date.year).items():
        if dt >= date:
            return dt, term
    for term, dt in find_solar_term(date.year + 1).items():
        if dt >= date:
            return dt, term
    raise RuntimeError(f"Unexpected: no next solar term found from {date}")
