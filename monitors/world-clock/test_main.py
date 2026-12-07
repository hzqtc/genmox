import datetime
import unittest
from zoneinfo import ZoneInfo

from main import (
    aqi_category,
    build_output,
    compute_work_overlap,
    format_relative_badge,
    format_sun_summary,
    parse_zone_arg,
    time_of_day_icon,
    upcoming_dst_notice,
    weather_icon,
)


class TestWorldClockMonitor(unittest.TestCase):
    def test_parse_zone_arg(self):
        self.assertEqual(parse_zone_arg("Asia/Shanghai"), ("Asia/Shanghai", "Shanghai", "PVG"))
        self.assertEqual(parse_zone_arg("America/New_York"), ("America/New_York", "New York", "NYC"))
        self.assertEqual(parse_zone_arg("SHA=Asia/Shanghai"), ("Asia/Shanghai", "Shanghai", "SHA"))
        self.assertEqual(parse_zone_arg("BLR:Bangalore=Asia/Kolkata"), ("Asia/Kolkata", "Bangalore", "BLR"))
        self.assertEqual(parse_zone_arg("Asia/Bangkok"), ("Asia/Bangkok", "Bangkok", "BAN"))

    def test_time_of_day_icon(self):
        tz = ZoneInfo("Asia/Shanghai")
        sr, ss = "2026-12-07T06:41", "2026-12-07T16:52"
        self.assertEqual(time_of_day_icon(datetime.datetime(2026, 12, 7, 7, 30, tzinfo=tz), sr, ss), ("sunrise.fill", "#FBBF24"))
        self.assertEqual(time_of_day_icon(datetime.datetime(2026, 12, 7, 13, 0, tzinfo=tz), sr, ss), ("sun.max.fill", "#FACC15"))
        self.assertEqual(time_of_day_icon(datetime.datetime(2026, 12, 7, 17, 15, tzinfo=tz), sr, ss), ("sunset.fill", "#FB923C"))
        self.assertEqual(time_of_day_icon(datetime.datetime(2026, 12, 7, 23, 0, tzinfo=tz), sr, ss), ("moon.stars.fill", "#4F46E5"))
        # Fallback without sunrise/sunset
        self.assertEqual(time_of_day_icon(datetime.datetime(2026, 12, 7, 12, 0, tzinfo=tz))[0], "sun.max.fill")
        self.assertEqual(time_of_day_icon(datetime.datetime(2026, 12, 7, 2, 0, tzinfo=tz))[0], "moon.stars.fill")

    def test_format_relative_badge(self):
        la = datetime.datetime(2026, 12, 6, 22, 30, tzinfo=ZoneInfo("America/Los_Angeles"))
        shanghai = la.astimezone(ZoneInfo("Asia/Shanghai"))
        ny = la.astimezone(ZoneInfo("America/New_York"))
        self.assertEqual(format_relative_badge(la, shanghai), "+16h · Tomorrow")
        self.assertEqual(format_relative_badge(la, ny), "+3h · Tomorrow")
        self.assertEqual(format_relative_badge(la, la), "Local")

    def test_upcoming_dst_notice(self):
        # US Pacific springs forward on 2026-03-08
        before_spring = datetime.datetime(2026, 3, 4, 12, 0, tzinfo=ZoneInfo("America/Los_Angeles"))
        self.assertEqual(
            upcoming_dst_notice(before_spring, ZoneInfo("America/Los_Angeles")),
            "DST starts in 4d",
        )
        # Shanghai has no DST
        sh = before_spring.astimezone(ZoneInfo("Asia/Shanghai"))
        self.assertEqual(upcoming_dst_notice(sh, ZoneInfo("Asia/Shanghai")), "")

    def test_compute_work_overlap(self):
        la = datetime.datetime(2026, 12, 6, 10, 0, tzinfo=ZoneInfo("America/Los_Angeles"))
        ny = la.astimezone(ZoneInfo("America/New_York"))
        shanghai = la.astimezone(ZoneInfo("Asia/Shanghai"))
        dubai = la.astimezone(ZoneInfo("Asia/Dubai"))
        self.assertIn("In work overlap now", compute_work_overlap(la, ny))
        self.assertEqual(compute_work_overlap(la, shanghai), "Work overlap: 17:00–18:00 local")
        self.assertEqual(compute_work_overlap(la, dubai), "No 9–6 work overlap")

    def test_format_sun_summary(self):
        self.assertEqual(
            format_sun_summary("2026-12-07T06:41", "2026-12-07T16:52"),
            "↑6:41AM ↓4:52PM (10h11m)",
        )

    def test_weather_icon(self):
        self.assertEqual(weather_icon(0, is_day=True), "\u2600\uFE0E")
        self.assertEqual(weather_icon(0, is_day=False), "\u263E")
        self.assertEqual(weather_icon(2, is_day=True), "\u2601\uFE0E")
        self.assertEqual(weather_icon(45, is_day=True), "\u224B")
        self.assertEqual(weather_icon(63, is_day=True), "\u2602\uFE0E")
        self.assertEqual(weather_icon(73, is_day=False), "\u2744\uFE0E")
        self.assertEqual(weather_icon(95, is_day=True), "\u26A1\uFE0E")

    def test_aqi_category(self):
        self.assertEqual(aqi_category(30), "Good")
        self.assertEqual(aqi_category(80), "Moderate")
        self.assertEqual(aqi_category(133), "Unhealthy for Sensitive")
        self.assertEqual(aqi_category(180), "Unhealthy")
        self.assertEqual(aqi_category(250), "Very Unhealthy")
        self.assertEqual(aqi_category(350), "Hazardous")

    def test_build_output_no_icon_and_compact_bar_text(self):
        la = datetime.datetime(2026, 12, 6, 22, 30, tzinfo=ZoneInfo("America/Los_Angeles"))
        out = build_output(
            ["Asia/Shanghai", "America/New_York"],
            la,
            {
                "Asia/Shanghai": {
                    "temp_c": 14.4,
                    "feels_like_c": 12.8,
                    "humidity": 68,
                    "weather_code": 2,
                    "is_day": 1,
                    "us_aqi": 42,
                    "sunrise": "2026-12-07T06:41",
                    "sunset": "2026-12-07T16:52",
                },
                "America/New_York": None,
            },
        )
        self.assertEqual(out["text"], "PVG 14:30")
        self.assertNotIn("imagesymbol", out)
        self.assertEqual(len(out["menus"]), 2)
        pvg = out["menus"][0]
        self.assertEqual(pvg["text"], "14:30  Shanghai (PVG)")
        self.assertEqual(pvg["imagesymbol"], "sun.max.fill")
        self.assertEqual(pvg["imagecolor"], "#FACC15")
        self.assertEqual(pvg["badge"], "+16h · Tomorrow")
        self.assertIn("\u2601\uFE0E 14°C · AQI 42", pvg["subtext"])
        self.assertIn("↑6:41AM ↓4:52PM (10h11m)", pvg["subtext"])
        sub_texts = [s["text"] for s in pvg["submenus"]]
        self.assertIn("Feels like 13°C · Humidity 68%", sub_texts)
        self.assertIn("AQI 42 · Good", sub_texts)
        self.assertIn("Open forecast", sub_texts)
        self.assertEqual(pvg["submenus"][-1]["text"], "Open on time.is")


if __name__ == "__main__":
    unittest.main()
