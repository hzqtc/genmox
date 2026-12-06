import json
from datetime import datetime, timezone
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

ZODIACS = "鼠牛虎兔龙蛇马羊猴鸡狗猪"
ZODIAC_EMOJIS = "🐭🐮🐯🐰🐉🐍🐴🐑🐵🐔🐶🐷"

ZH_HOURS = "子丑丑寅寅卯卯辰辰巳巳午午未未申申酉酉戌戌亥亥子"


def main():
    now = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    lunar_date = ZhDate.from_datetime(today)

    lunar_year = format_lunar_year(lunar_date.lunar_year)
    lunar_month = format_lunar_month(lunar_date.lunar_month, lunar_date.leap_month)
    lunar_day = format_lunar_day(lunar_date.lunar_day)
    summary = f"{lunar_month}月{lunar_day}"

    zodiac = ZODIACS[(lunar_date.lunar_year - 1900) % 12]
    zodiac_emoji = ZODIAC_EMOJIS[(lunar_date.lunar_year - 1900) % 12]

    festival_date, festival = next_festival(lunar_date)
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

    solar_term_date, solar_term = solar_terms.next_solar_term(today)
    solar_term_date = solar_term_date.replace(hour=0, minute=0, second=0, microsecond=0)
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

    shichen = chinese_time(now)
    moon = moon_phase_info(lunar_date, now)
    msg = {
        "text": summary,
        "imagesymbol": lunar_moon_symbol(lunar_date.lunar_day),
        "tooltip": f"{lunar_year}年 {lunar_month}月{lunar_day} · {zodiac_emoji} {zodiac}年 · {shichen}",
        "menus": [
            {
                "text": f"月相：{moon['name']} ({moon['illumination']}%)",
                "badge": f"第{moon['day']}/{moon['month_days']}天",
                "subtext": f"下次新月 {moon['next_new']} · 满月 {moon['next_full']}",
                "click": ["/usr/bin/open", "https://www.timeanddate.com/moon/phases/"],
            },
            {"text": "-"},
            {
                "text": f"今天是：{lunar_year}年 {lunar_month}月{lunar_day}",
                "badge": f"{zodiac_emoji} {zodiac}年",
                "subtext": shichen,
                "click": ["/usr/bin/open", wiki_url(f"{lunar_month}月{lunar_day}")],
            },
            {
                "text": festival_text,
                "badge": f"{festival_month}月{festival_day}",
                "subtext": festival_subtext,
                "click": ["/usr/bin/open", wiki_url(festival)],
            },
            {
                "text": solar_term_text,
                "badge": f"{solar_term_month}月{solar_term_day}",
                "subtext": solar_term_subtext,
                "click": ["/usr/bin/open", wiki_url(solar_term)],
            },
        ],
    }

    print(json.dumps(msg))


def format_lunar_year(num: int) -> str:
    num = num - 1900 + 36
    tian = "甲乙丙丁戊己庚辛壬癸"
    di = "子丑寅卯辰巳午未申酉戌亥"
    return f"{tian[num % 10]}{di[num % 12]}"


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


def lunar_moon_symbol(lunar_day: int) -> str:
    if lunar_day <= 1:
        return "moonphase.new.moon"
    if lunar_day <= 6:
        return "moonphase.waxing.crescent"
    if lunar_day <= 9:
        return "moonphase.first.quarter"
    if lunar_day <= 14:
        return "moonphase.waxing.gibbous"
    if lunar_day <= 16:
        return "moonphase.full.moon"
    if lunar_day <= 21:
        return "moonphase.waning.gibbous"
    if lunar_day <= 24:
        return "moonphase.last.quarter"
    return "moonphase.waning.crescent"


def lunar_moon_phase_name(lunar_day: int) -> str:
    if lunar_day <= 1:
        return "朔月"
    if lunar_day <= 6:
        return "蛾眉月"
    if lunar_day <= 9:
        return "上弦月"
    if lunar_day <= 14:
        return "盈凸月"
    if lunar_day <= 16:
        return "望月"
    if lunar_day <= 21:
        return "亏凸月"
    if lunar_day <= 24:
        return "下弦月"
    return "残月"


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


if __name__ == "__main__":
    main()
