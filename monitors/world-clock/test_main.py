import datetime
import unittest
from zoneinfo import ZoneInfo

from main import (
    availability_color,
    build_output,
    compute_work_overlap,
    format_relative_badge,
    format_sun_summary,
    parse_zone_arg,
    upcoming_dst_notice,
    weather_emoji,
)


class TestWorldClockMonitor(unittest.TestCase):
    def test_parse_zone_arg(self):
        self.assertEqual(parse_zone_arg("Asia/Shanghai"), ("Asia/Shanghai", "Shanghai", "PVG"))
        self.assertEqual(parse_zone_arg("America/New_York"), ("America/New_York", "New York", "NYC"))
        self.assertEqual(parse_zone_arg("SHA=Asia/Shanghai"), ("Asia/Shanghai", "Shanghai", "SHA"))
        self.assertEqual(parse_zone_arg("Asia/Bangkok"), ("Asia/Bangkok", "Bangkok", "BAN"))

    def test_availability_color(self):
        self.assertEqual(availability_color(10), "#66CC99")
        self.assertEqual(availability_color(17), "#66CC99")
        self.assertEqual(availability_color(8), "#F59E0B")
        self.assertEqual(availability_color(20), "#F59E0B")
        self.assertEqual(availability_color(23), "#636366")
        self.assertEqual(availability_color(3), "#636366")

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

    def test_weather_emoji(self):
        self.assertEqual(weather_emoji(0, is_day=True), "☀️")
        self.assertEqual(weather_emoji(0, is_day=False), "🌙")
        self.assertEqual(weather_emoji(2, is_day=True), "⛅")
        self.assertEqual(weather_emoji(63, is_day=True), "🌧️")
        self.assertEqual(weather_emoji(73, is_day=False), "❄️")

    def test_build_output_no_icon_and_compact_bar_text(self):
        la = datetime.datetime(2026, 12, 6, 22, 30, tzinfo=ZoneInfo("America/Los_Angeles"))
        out = build_output(
            ["Asia/Shanghai", "America/New_York"],
            la,
            {
                "Asia/Shanghai": {
                    "temp_c": 14.4,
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
        self.assertEqual(pvg["imagecolor"], "#66CC99")
        self.assertEqual(pvg["badge"], "+16h · Tomorrow")
        self.assertIn("⛅ 14°C · AQI 42", pvg["subtext"])
        self.assertIn("↑6:41AM ↓4:52PM (10h11m)", pvg["subtext"])
        self.assertEqual(pvg["submenus"][0]["text"], "Copy time")
        self.assertEqual(pvg["submenus"][1]["text"], "Copy conversion")
        self.assertEqual(pvg["submenus"][-1]["text"], "Open on time.is")


if __name__ == "__main__":
    unittest.main()
