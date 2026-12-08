import unittest

from config import deep_merge_print
from render import (
    build_output,
    clean_job_name,
    extract_ams_trays,
    format_remaining_minutes,
    format_temp,
)


class TestBambuPrinterMonitor(unittest.TestCase):
    def test_format_remaining_minutes(self):
        self.assertEqual(format_remaining_minutes(0), "")
        self.assertEqual(format_remaining_minutes(45), "45m")
        self.assertEqual(format_remaining_minutes(60), "1h")
        self.assertEqual(format_remaining_minutes(132), "2h 12m")

    def test_format_temp(self):
        self.assertEqual(format_temp(219.6, 220), "220°C / 220°C")
        self.assertEqual(format_temp(25.2, 0), "25°C")
        self.assertEqual(format_temp(None, 60), "")

    def test_clean_job_name(self):
        self.assertEqual(
            clean_job_name({"subtask_name": "plate_1.gcode.3mf"}),
            "plate_1",
        )
        self.assertEqual(
            clean_job_name({"gcode_file": "/data/Metadata/Benchy.gcode"}),
            "Benchy",
        )

    def test_deep_merge_print_preserves_prior_fields(self):
        base = {"gcode_state": "RUNNING", "subtask_name": "Benchy.3mf", "total_layer_num": 200}
        delta = {"mc_percent": 42, "layer_num": 84}
        merged = deep_merge_print(base, delta)
        self.assertEqual(merged["subtask_name"], "Benchy.3mf")
        self.assertEqual(merged["total_layer_num"], 200)
        self.assertEqual(merged["mc_percent"], 42)
        self.assertEqual(merged["layer_num"], 84)

    def test_extract_ams_trays(self):
        trays = extract_ams_trays(
            {
                "ams": {
                    "tray_now": "0",
                    "ams": [
                        {
                            "id": "0",
                            "tray": [
                                {
                                    "id": "0",
                                    "tray_type": "PLA",
                                    "tray_sub_brands": "PLA Basic",
                                    "tray_color": "FF0000FF",
                                    "remain": 80,
                                },
                                {"id": "1", "tray_type": ""},
                                {
                                    "id": "2",
                                    "tray_type": "PETG",
                                    "tray_color": "00FF00FF",
                                },
                            ],
                        }
                    ],
                }
            }
        )
        self.assertEqual(
            trays,
            [
                {"label": "A1 · PLA Basic", "color": "#FF0000", "active": True},
                {"label": "A3 · PETG", "color": "#00FF00", "active": False},
            ],
        )

    def test_build_output_running(self):
        out = build_output(
            "P1S",
            {
                "gcode_state": "RUNNING",
                "mc_percent": 42,
                "mc_remaining_time": 72,
                "layer_num": 84,
                "total_layer_num": 200,
                "subtask_name": "Gridfinity_Bin.gcode.3mf",
                "nozzle_temper": 220,
                "nozzle_target_temper": 220,
                "bed_temper": 60,
                "bed_target_temper": 60,
                "spd_lvl": 2,
                "wifi_signal": "-52dBm",
            },
            online=True,
        )
        self.assertEqual(out["imagesymbol"], "cube.fill")
        self.assertEqual(out["text"], "42% · 1h 12m")
        self.assertIn("Gridfinity_Bin", out["tooltip"])
        job_menu = out["menus"][1]
        self.assertEqual(job_menu["text"], "Gridfinity_Bin")
        self.assertEqual(job_menu["subtext"], "Layer 84/200 · 1h 12m left")
        self.assertEqual(job_menu["badge"], "42%")

    def test_build_output_offline(self):
        out = build_output("P1S", None, online=False, script_path="/path/main.py")
        self.assertEqual(out["imagesymbol"], "cube.transparent")
        self.assertEqual(out["text"], "")
        self.assertEqual(out["menus"][0]["badge"], "Offline")
        self.assertEqual(out["menus"][-1]["text"], "Rediscover & Refresh")
        self.assertEqual(out["menus"][-1]["click"][2], "--rediscover")
        self.assertTrue(out["menus"][-1]["refresh"])

    def test_fetch_printer_report_fails_fast_on_closed_port(self):
        from mqtt_client import fetch_printer_report

        merged, pushall = fetch_printer_report(
            ip="127.0.0.1",
            serial="03900D572401691",
            access_code="12345678",
            cached_print={},
            last_pushall=0.0,
            port=1,
            timeout=1.0,
        )
        self.assertIsNone(merged)
        self.assertEqual(pushall, 0.0)

    def test_offline_cache_30m_and_fresh_discovery_without_reusing_old_ip(self):
        from config import OFFLINE_CACHE_SECONDS
        from main import poll_printer

        env = {"BAMBU_SERIAL": "03900D572401691", "BAMBU_ACCESS_CODE": "12345678"}

        # 1. Within 30-min offline window: neither discover nor fetch is called
        called = {"discover": 0, "fetch_ips": []}

        def fake_discover(_serial):
            called["discover"] += 1
            return "192.168.86.27"

        def fake_fetch(**kwargs):
            called["fetch_ips"].append(kwargs["ip"])
            return {"gcode_state": "IDLE"}, 100.0

        state = {
            "offline_since": 1000.0,
            "discovered_ip": "192.168.86.53",
            "discovered_name": "Bambu A1",
        }
        new_state, merged, _ = poll_printer(
            env=env,
            state=state,
            now=1000.0 + OFFLINE_CACHE_SECONDS - 10,
            discover_fn=fake_discover,
            fetch_fn=fake_fetch,
        )
        self.assertIsNone(merged)
        self.assertEqual(called["discover"], 0)
        self.assertEqual(called["fetch_ips"], [])

        # 2. After 30-min offline window expires: discovers fresh IP without probing old .53
        new_state, merged, _ = poll_printer(
            env=env,
            state=state,
            now=1000.0 + OFFLINE_CACHE_SECONDS + 1,
            discover_fn=fake_discover,
            fetch_fn=fake_fetch,
        )
        self.assertIsNotNone(merged)
        self.assertEqual(called["discover"], 1)
        self.assertEqual(called["fetch_ips"], ["192.168.86.27"])
        self.assertEqual(new_state["offline_since"], 0.0)
        self.assertEqual(new_state["discovered_ip"], "192.168.86.27")

        # 3. Transient failures while online keep cached state until 3rd consecutive failure
        def fail_discover(_serial):
            return None

        def fail_fetch(**_kwargs):
            return None, 0.0

        st = new_state
        for attempt in (1, 2):
            st, merged_blip, _ = poll_printer(
                env=env,
                state=st,
                now=5000.0 + attempt * 15,
                discover_fn=fail_discover,
                fetch_fn=fail_fetch,
            )
            self.assertIsNotNone(merged_blip)
            self.assertEqual(st["consecutive_failures"], attempt)
            self.assertEqual(st["offline_since"], 0.0)
            self.assertEqual(st["discovered_ip"], "192.168.86.27")

        # 3rd consecutive failure triggers discovery and enters 30-min offline cache
        off_state, merged_off, _ = poll_printer(
            env=env,
            state=st,
            now=5060.0,
            discover_fn=fail_discover,
            fetch_fn=fail_fetch,
        )
        self.assertIsNone(merged_off)
        self.assertEqual(off_state["offline_since"], 5060.0)
        self.assertEqual(off_state["discovered_ip"], "")


if __name__ == "__main__":
    unittest.main()
