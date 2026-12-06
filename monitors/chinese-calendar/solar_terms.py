from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import ephem  # type: ignore

BEIJING_TZ = ZoneInfo("Asia/Shanghai")

# 24节气的名称（按顺序，从每年小寒 285° 开始每 15° 一个节气）
SOLAR_TERM_NAMES = [
    "小寒", "大寒", "立春", "雨水", "惊蛰", "春分",
    "清明", "谷雨", "立夏", "小满", "芒种", "夏至",
    "小暑", "大暑", "立秋", "处暑", "白露", "秋分",
    "寒露", "霜降", "立冬", "小雪", "大雪", "冬至",
]


def solar_longitude(date: datetime) -> float:
    # Apparent geocentric ecliptic longitude of date (accounts for precession/nutation)
    sun = ephem.Sun(date)
    ecl = ephem.Ecliptic(sun, epoch=date)
    return (float(ecl.lon) * 180.0 / ephem.pi) % 360.0


def _signed_angle_diff(lon: float, target: float) -> float:
    """Signed shortest angle in [-180, 180): negative before target, positive after."""
    return ((lon - target + 180.0) % 360.0) - 180.0


def _bisect_solar_term(lo: datetime, hi: datetime, target: float) -> datetime:
    """Binary-search [lo, hi] for the exact UTC timestamp where solar longitude hits `target`."""
    for _ in range(22):  # 20 days / 2^22 < 0.5 seconds
        mid = lo + (hi - lo) / 2
        if _signed_angle_diff(solar_longitude(mid), target) < 0:
            lo = mid
        else:
            hi = mid
    return lo + (hi - lo) / 2


def find_solar_term(year: int) -> dict[str, datetime]:
    """计算指定年份24节气并返回北京时间"""
    results: dict[str, datetime] = {}
    # 小寒 is always Jan 5-6; subsequent terms are 14.7-15.7 days apart.
    lo = datetime(year, 1, 1)
    for idx, term in enumerate(SOLAR_TERM_NAMES):
        target = (idx * 15 + 285) % 360
        dt_utc = _bisect_solar_term(lo, lo + timedelta(days=20), target)
        results[term] = (
            dt_utc.replace(tzinfo=timezone.utc).astimezone(BEIJING_TZ).replace(tzinfo=None)
        )
        lo = dt_utc + timedelta(days=10)
    return results


def next_solar_term(date: datetime) -> tuple[datetime, str]:
    for year in (date.year, date.year + 1):
        for term, dt in find_solar_term(year).items():
            if dt >= date:
                return dt, term
    raise RuntimeError(f"Unexpected: no next solar term found from {date}")
