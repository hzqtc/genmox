import unittest
from datetime import datetime

from zhdate import ZhDate  # type: ignore

import main
import solar_terms


class TestChineseCalendar(unittest.TestCase):
    def test_format_lunar_year(self):
        self.assertEqual(main.format_lunar_year(2026), "丙午")
        self.assertEqual(main.format_lunar_year(2025), "乙巳")

    def test_format_lunar_month(self):
        self.assertEqual(main.format_lunar_month(1), "正")
        self.assertEqual(main.format_lunar_month(12), "腊")
        self.assertEqual(main.format_lunar_month(6, leap=True), "闰六")

    def test_format_lunar_day(self):
        self.assertEqual(main.format_lunar_day(1), "初一")
        self.assertEqual(main.format_lunar_day(15), "十五")
        self.assertEqual(main.format_lunar_day(20), "二十")
        self.assertEqual(main.format_lunar_day(26), "廿六")
        self.assertEqual(main.format_lunar_day(30), "三十")

    def test_lunar_moon_symbol(self):
        self.assertEqual(main.lunar_moon_symbol(1), "moonphase.new.moon")
        self.assertEqual(main.lunar_moon_symbol(4), "moonphase.waxing.crescent")
        self.assertEqual(main.lunar_moon_symbol(8), "moonphase.first.quarter")
        self.assertEqual(main.lunar_moon_symbol(12), "moonphase.waxing.gibbous")
        self.assertEqual(main.lunar_moon_symbol(15), "moonphase.full.moon")
        self.assertEqual(main.lunar_moon_symbol(19), "moonphase.waning.gibbous")
        self.assertEqual(main.lunar_moon_symbol(23), "moonphase.last.quarter")
        self.assertEqual(main.lunar_moon_symbol(27), "moonphase.waning.crescent")

    def test_moon_phase_info(self):
        dt = datetime(2026, 12, 6, 12, 0)
        lunar = ZhDate.from_datetime(datetime(2026, 12, 6))
        info = main.moon_phase_info(lunar, dt)
        self.assertEqual(info["name"], "残月")
        self.assertEqual(info["day"], lunar.lunar_day)
        self.assertIn(info["month_days"], (29, 30))
        self.assertTrue(0 <= info["illumination"] <= 100)
        self.assertRegex(str(info["next_new"]), r"^\d+月\d+日$")
        self.assertRegex(str(info["next_full"]), r"^\d+月\d+日$")

    def test_chinese_time(self):
        self.assertEqual(main.chinese_time(datetime(2026, 12, 5, 0, 0)), "子时五刻")
        self.assertEqual(main.chinese_time(datetime(2026, 12, 5, 12, 0)), "午时五刻")
        self.assertEqual(main.chinese_time(datetime(2026, 12, 5, 11, 0)), "午时一刻")

    def test_next_festival_includes_chuxi(self):
        # 2026-02-16 is 除夕 (day before 2026-02-17 春节)
        chuxi = ZhDate.from_datetime(datetime(2026, 2, 16))
        dt, name = main.next_festival(chuxi)
        self.assertEqual(name, "除夕")
        self.assertEqual(dt, chuxi)

        day_before = ZhDate.from_datetime(datetime(2026, 2, 15))
        dt2, name2 = main.next_festival(day_before)
        self.assertEqual(name2, "除夕")
        self.assertEqual(dt2 - day_before, 1)

    def test_solar_terms_2026_beijing_dates(self):
        terms = solar_terms.find_solar_term(2026)
        self.assertEqual(len(terms), 24)
        # Known 2026 Beijing-time solar term dates
        self.assertEqual((terms["立春"].month, terms["立春"].day), (2, 4))
        self.assertEqual((terms["清明"].month, terms["清明"].day), (4, 5))
        self.assertEqual((terms["大雪"].month, terms["大雪"].day), (12, 7))
        self.assertEqual((terms["冬至"].month, terms["冬至"].day), (12, 22))


if __name__ == "__main__":
    unittest.main()
