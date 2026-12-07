import json
from datetime import date, datetime, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

import ephem  # type: ignore
from zhdate import ZhDate  # type: ignore

import solar_terms

BEIJING_TZ = ZoneInfo("Asia/Shanghai")

LUNAR_FESTIVALS = {
    1: {
        1: "春节",
        15: "元宵节",
    },
    2: {
        2: "龙抬头",
    },
    5: {
        5: "端午节",
    },
    7: {
        7: "七夕节",
        15: "中元节",
    },
    8: {
        15: "中秋节",
    },
    9: {
        9: "重阳节",
    },
    12: {
        8: "腊八节",
        23: "小年",
    },
}

ZH_NUMS = "〇一二三四五六七八九十"
TIAN = "甲乙丙丁戊己庚辛壬癸"
DI = "子丑寅卯辰巳午未申酉戌亥"
_JIE_SOLAR_TERMS = (
    "立春",
    "惊蛰",
    "清明",
    "立夏",
    "芒种",
    "小暑",
    "立秋",
    "白露",
    "寒露",
    "立冬",
    "大雪",
    "小寒",
)

ZODIACS = "鼠牛虎兔龙蛇马羊猴鸡狗猪"

ZH_HOURS = "子丑丑寅寅卯卯辰辰巳巳午午未未申申酉酉戌戌亥亥子"

SHICHEN_INFO: dict[str, tuple[str, str]] = {
    "子": ("23:00–01:00", "夜半"),
    "丑": ("01:00–03:00", "鸡鸣"),
    "寅": ("03:00–05:00", "平旦"),
    "卯": ("05:00–07:00", "日出"),
    "辰": ("07:00–09:00", "食时"),
    "巳": ("09:00–11:00", "隅中"),
    "午": ("11:00–13:00", "日中"),
    "未": ("13:00–15:00", "日昳"),
    "申": ("15:00–17:00", "晡时"),
    "酉": ("17:00–19:00", "日入"),
    "戌": ("19:00–21:00", "黄昏"),
    "亥": ("21:00–23:00", "人定"),
}


def main():
    now = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    lunar_date = ZhDate.from_datetime(today)

    lunar_year = format_lunar_year(lunar_date.lunar_year)
    lunar_month = format_lunar_month(lunar_date.lunar_month, lunar_date.leap_month)
    lunar_day = format_lunar_day(lunar_date.lunar_day)
    summary = f"{lunar_month}月{lunar_day}"

    zodiac = ZODIACS[(lunar_date.lunar_year - 1900) % 12]

    festivals = upcoming_festivals(lunar_date, count=4)
    festival_date, festival = festivals[0]
    festival_month = format_lunar_month(
        festival_date.lunar_month, festival_date.leap_month
    )
    festival_day = format_lunar_day(festival_date.lunar_day)
    festival_gregorian = festival_date.to_datetime()
    festival_days_away = festival_date - lunar_date
    festival_text = (
        "今天是：" if festival_date == lunar_date else "下一个节日是："
    ) + festival
    festival_date_str = f"{festival_gregorian.month}月{festival_gregorian.day}日"
    festival_subtext = (
        f"{festival_date_str} · {festival_days_away}天后"
        if festival_days_away > 0
        else festival_date_str
    )
    if festival_date == lunar_date:
        summary += f" {festival}"

    festival_submenus = []
    for f_date, f_name in festivals:
        f_month = format_lunar_month(f_date.lunar_month, f_date.leap_month)
        f_day = format_lunar_day(f_date.lunar_day)
        f_greg = f_date.to_datetime()
        f_away = f_date - lunar_date
        f_gstr = f"{f_greg.month}月{f_greg.day}日"
        festival_submenus.append(
            {
                "text": f_name,
                "badge": f"{f_month}月{f_day}",
                "subtext": f"{f_gstr} · {f_away}天后" if f_away > 0 else f"{f_gstr} · 今天",
                "click": ["/usr/bin/open", wiki_url(f_name)],
            }
        )

    terms = upcoming_solar_terms(today, count=4)
    solar_term_date, solar_term = terms[0]
    solar_term_lunar_date = ZhDate.from_datetime(solar_term_date)
    solar_term_month = format_lunar_month(
        solar_term_lunar_date.lunar_month, solar_term_lunar_date.leap_month
    )
    solar_term_day = format_lunar_day(solar_term_lunar_date.lunar_day)
    solar_term_days_away = solar_term_lunar_date - lunar_date
    solar_term_text = (
        "今天是：" if solar_term_date == today else "下一个节气是："
    ) + solar_term
    solar_term_date_str = f"{solar_term_date.month}月{solar_term_date.day}日"
    solar_term_subtext = (
        f"{solar_term_date_str} · {solar_term_days_away}天后"
        if solar_term_days_away > 0
        else solar_term_date_str
    )
    if solar_term_date == today:
        summary += f" {solar_term}"

    solar_term_submenus = []
    for t_date, t_name in terms:
        t_lunar = ZhDate.from_datetime(t_date)
        t_month = format_lunar_month(t_lunar.lunar_month, t_lunar.leap_month)
        t_day = format_lunar_day(t_lunar.lunar_day)
        t_away = t_lunar - lunar_date
        t_gstr = f"{t_date.month}月{t_date.day}日"
        solar_term_submenus.append(
            {
                "text": t_name,
                "badge": f"{t_month}月{t_day}",
                "subtext": f"{t_gstr} · {t_away}天后" if t_away > 0 else f"{t_gstr} · 今天",
                "click": ["/usr/bin/open", wiki_url(t_name)],
            }
        )

    gz_month = format_ganzhi_month(today)
    gz_day = format_ganzhi_day(today)
    shichen = chinese_time(now)
    shichen_char = ZH_HOURS[now.hour]
    shichen_range, shichen_alias = SHICHEN_INFO[shichen_char]
    moon = moon_phase_info(lunar_date, now)
    msg = {
        "text": summary,
        "imagesymbol": lunar_moon_symbol(lunar_date.lunar_day),
        "tooltip": f"{lunar_year}年 {lunar_month}月{lunar_day} · {zodiac}年 · {shichen}",
        "menus": [
            {
                "text": f"今天是：{lunar_year}年 {lunar_month}月{lunar_day}",
                "subtext": f"{zodiac}年 · {gz_month}月 · {gz_day}日",
                "click": ["/usr/bin/open", wiki_url(f"{lunar_month}月{lunar_day}")],
            },
            {
                "text": f"当前时辰：{shichen_char}时 ({shichen_range})",
                "subtext": f"{shichen_alias} · {shichen}",
                "click": ["/usr/bin/open", wiki_url(f"{shichen_char}时")],
            },
            {
                "text": f"月相：{moon['name']} ({moon['illumination']}%)",
                "badge": f"第{moon['day']}/{moon['month_days']}天",
                "subtext": f"下次新月 {moon['next_new']} · 满月 {moon['next_full']}",
                "click": ["/usr/bin/open", "https://www.timeanddate.com/moon/phases/"],
            },
            {"text": "-"},
            {
                "text": festival_text,
                "badge": f"{festival_month}月{festival_day}",
                "subtext": festival_subtext,
                "submenus": festival_submenus,
            },
            {
                "text": solar_term_text,
                "badge": f"{solar_term_month}月{solar_term_day}",
                "subtext": solar_term_subtext,
                "submenus": solar_term_submenus,
            },
        ],
    }

    print(json.dumps(msg))


def format_lunar_year(num: int) -> str:
    num = num - 1900 + 36
    return f"{TIAN[num % 10]}{DI[num % 12]}"


def format_ganzhi_day(dt: datetime) -> str:
    """Return the 60-cycle GanZhi day (1900-01-01 = 甲戌, index 10)."""
    days = (dt.date() - date(1900, 1, 1)).days
    idx = (10 + days) % 60
    return f"{TIAN[idx % 10]}{DI[idx % 12]}"


def format_ganzhi_month(dt: datetime) -> str:
    """Return the astronomical GanZhi month (Five Tigers rule, switching on the 12 节)."""
    d = dt.date()
    terms_cur = solar_terms.find_solar_term(d.year)
    lichun = terms_cur["立春"].date()
    gz_year = d.year if d >= lichun else d.year - 1
    terms_year = terms_cur if gz_year == d.year else solar_terms.find_solar_term(gz_year)
    terms_next = solar_terms.find_solar_term(gz_year + 1)

    month_idx = 0
    for i, name in enumerate(_JIE_SOLAR_TERMS):
        term_date = (terms_next[name] if name == "小寒" else terms_year[name]).date()
        if d >= term_date:
            month_idx = i

    year_stem = (gz_year - 1900 + 36) % 10
    first_month_stem = ((year_stem % 5) * 2 + 2) % 10
    stem = (first_month_stem + month_idx) % 10
    branch = (2 + month_idx) % 12
    return f"{TIAN[stem]}{DI[branch]}"


def format_lunar_month(num: int, leap: bool = False) -> str:
    if leap:
        lunar_month = "闰"
    else:
        lunar_month = ""

    if num == 1:
        lunar_month += "正"
    elif num == 12:
        lunar_month += "腊"
    elif num <= 10:
        lunar_month += ZH_NUMS[num]
    else:
        lunar_month += f"十{ZH_NUMS[num - 10]}"

    return lunar_month


def format_lunar_day(num: int) -> str:
    if num <= 10:
        lunar_day = f"初{ZH_NUMS[num]}"
    elif num < 20:
        lunar_day = f"十{ZH_NUMS[num - 10]}"
    elif num == 20:
        lunar_day = "二十"
    elif num < 30:
        lunar_day = f"廿{ZH_NUMS[num - 20]}"
    else:
        lunar_day = "三十"

    return lunar_day


def chinese_time(dt: datetime) -> str:
    chinese_hour = ZH_HOURS[dt.hour]
    minute_passed = dt.minute
    # A Chinese hour is 2 hours
    if chinese_hour == ZH_HOURS[(dt.hour - 1) % 24]:
        minute_passed += 60
    quarters = minute_passed // 15 + 1
    return f"{chinese_hour}时{ZH_NUMS[quarters]}刻"


# (max_lunar_day, SF Symbol, traditional Chinese moon phase name)
MOON_PHASES = (
    (1, "moonphase.new.moon", "朔月"),
    (6, "moonphase.waxing.crescent", "蛾眉月"),
    (9, "moonphase.first.quarter", "上弦月"),
    (14, "moonphase.waxing.gibbous", "盈凸月"),
    (16, "moonphase.full.moon", "望月"),
    (21, "moonphase.waning.gibbous", "亏凸月"),
    (24, "moonphase.last.quarter", "下弦月"),
    (30, "moonphase.waning.crescent", "残月"),
)


def _moon_phase(lunar_day: int) -> tuple[str, str]:
    for max_day, symbol, name in MOON_PHASES:
        if lunar_day <= max_day:
            return symbol, name
    return MOON_PHASES[-1][1], MOON_PHASES[-1][2]


def lunar_moon_symbol(lunar_day: int) -> str:
    return _moon_phase(lunar_day)[0]


def lunar_moon_phase_name(lunar_day: int) -> str:
    return _moon_phase(lunar_day)[1]


def lunar_month_length(lunar_date: ZhDate) -> int:
    """Return the number of days (29 or 30) in `lunar_date`'s lunar month."""
    day29 = lunar_date + (29 - lunar_date.lunar_day)
    next_day = day29 + 1
    if (
        next_day.lunar_month == lunar_date.lunar_month
        and next_day.leap_month == lunar_date.leap_month
    ):
        return 30
    return 29


def moon_phase_info(lunar_date: ZhDate, now: datetime) -> dict[str, str | int]:
    now_utc = (
        now.astimezone(timezone.utc)
        if now.tzinfo is not None
        else now.astimezone().astimezone(timezone.utc)
    )
    ephem_now = ephem.Date(now_utc.replace(tzinfo=None))
    moon = ephem.Moon(ephem_now)
    illumination = round(float(moon.phase))

    next_new_bj = (
        ephem.next_new_moon(ephem_now)
        .datetime()
        .replace(tzinfo=timezone.utc)
        .astimezone(BEIJING_TZ)
    )
    next_full_bj = (
        ephem.next_full_moon(ephem_now)
        .datetime()
        .replace(tzinfo=timezone.utc)
        .astimezone(BEIJING_TZ)
    )

    return {
        "name": lunar_moon_phase_name(lunar_date.lunar_day),
        "illumination": illumination,
        "day": lunar_date.lunar_day,
        "month_days": lunar_month_length(lunar_date),
        "next_new": f"{next_new_bj.month}月{next_new_bj.day}日",
        "next_full": f"{next_full_bj.month}月{next_full_bj.day}日",
    }


def wiki_url(title: str) -> str:
    return f"https://zh.wikipedia.org/wiki/{quote(title)}"


def next_festival(lunar_date: ZhDate) -> tuple[ZhDate, str]:
    while True:
        if (
            not lunar_date.leap_month
            and lunar_date.lunar_month in LUNAR_FESTIVALS
            and lunar_date.lunar_day in LUNAR_FESTIVALS[lunar_date.lunar_month]
        ):
            return lunar_date, LUNAR_FESTIVALS[lunar_date.lunar_month][lunar_date.lunar_day]
        tomorrow = lunar_date + 1
        if not tomorrow.leap_month and tomorrow.lunar_month == 1 and tomorrow.lunar_day == 1:
            return lunar_date, "除夕"
        lunar_date = tomorrow


def upcoming_festivals(lunar_date: ZhDate, count: int = 4) -> list[tuple[ZhDate, str]]:
    results: list[tuple[ZhDate, str]] = []
    cursor = lunar_date
    for _ in range(count):
        f_date, f_name = next_festival(cursor)
        results.append((f_date, f_name))
        cursor = f_date + 1
    return results


def upcoming_solar_terms(today: datetime, count: int = 4) -> list[tuple[datetime, str]]:
    today_d = today.date()
    candidates: list[tuple[datetime, str]] = []
    for yr in (today.year, today.year + 1):
        for name, dt in solar_terms.find_solar_term(yr).items():
            if dt.date() >= today_d:
                candidates.append((dt.replace(hour=0, minute=0, second=0, microsecond=0), name))
    candidates.sort(key=lambda pair: pair[0])
    return candidates[:count]


if __name__ == "__main__":
    main()
