import unittest

from main import (
    build_output,
    format_bytes,
    format_rate,
    format_uptime,
    parse_battery,
    parse_gpu,
    parse_processes,
    parse_sysctl_bundle,
    parse_vm_stat,
)


class TestSysinfoMonitor(unittest.TestCase):
    def test_formatters(self):
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(1536), "2 KB")
        self.assertEqual(format_bytes(2.5 * 1024**3), "2.5 GB")
        self.assertEqual(format_rate(512), "512 B/s")
        self.assertEqual(format_rate(20480), "20 KB/s")
        self.assertEqual(format_rate(3.5 * 1024**2), "3.5 MB/s")
        self.assertEqual(format_uptime(3 * 86400 + 5 * 3600 + 120), "3d 5h")
        self.assertEqual(format_uptime(2 * 3600 + 15 * 60), "2h 15m")

    def test_parse_sysctl_bundle(self):
        raw = (
            "10\n"
            "17179869184\n"
            "{ 3.25 3.68 3.02 }\n"
            "total = 2048.00M  used = 925.25M  free = 1122.75M  (encrypted)\n"
            "{ sec = 1794456981, usec = 956817 } Wed Nov 11 20:16:21 2026\n"
        )
        info = parse_sysctl_bundle(raw)
        self.assertEqual(info["ncpu"], 10)
        self.assertEqual(info["memsize"], 17179869184)
        self.assertEqual(info["load"], (3.25, 3.68, 3.02))
        self.assertAlmostEqual(info["swap_used_mb"], 925.25)
        self.assertEqual(info["boot_sec"], 1794456981)

    def test_parse_vm_stat(self):
        raw = (
            "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
            "Pages active:                            300000.\n"
            "Pages speculative:                        10000.\n"
            "Pages wired down:                        100000.\n"
            "Pages purgeable:                          20000.\n"
            "Pages occupied by compressor:             50000.\n"
        )
        mem = parse_vm_stat(raw, 16 * 1024**3)
        expected_used = (300000 + 100000 + 50000 + 10000 - 20000) * 16384
        self.assertEqual(mem["used_bytes"], expected_used)
        self.assertAlmostEqual(mem["pct"], expected_used / (16 * 1024**3) * 100, places=2)

    def test_parse_processes(self):
        raw = (
            "  PID  %CPU    RSS COMM\n"
            "  101  40.0 524288 /Applications/Chrome.app/Contents/MacOS/Chrome\n"
            "  202  10.0 102400 /usr/bin/python3\n"
        )
        total_cpu, top_cpu, top_mem = parse_processes(raw, ncpu=10)
        self.assertAlmostEqual(total_cpu, 5.0)
        self.assertEqual(top_cpu[0]["name"], "Chrome")
        self.assertEqual(top_mem[0]["pid"], 101)

    def test_parse_battery(self):
        self.assertIsNone(parse_battery("Now drawing from 'AC Power'\n"))
        batt = parse_battery(
            "Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1) 82%; discharging; 4:15 remaining present: true\n",
            '"CycleCount" = 112\n"AppleRawMaxCapacity" = 4800\n"DesignCapacity" = 5000\n"Watts" = 67\n',
        )
        assert batt is not None
        self.assertEqual(batt["pct"], 82)
        self.assertEqual(batt["cycles"], 112)
        self.assertEqual(batt["health_pct"], 96)
        self.assertEqual(batt["watts"], 67)

    def test_parse_gpu(self):
        raw = (
            '"PerformanceStatistics" = {"Device Utilization %"=24,"In use system memory"=1073741824}\n'
            '"model" = "Apple M4"\n'
            '"gpu-core-count" = 10\n'
        )
        gpu = parse_gpu(raw)
        assert gpu is not None
        self.assertEqual(gpu["pct"], 24.0)
        self.assertEqual(gpu["model"], "Apple M4")
        self.assertEqual(gpu["cores"], 10)
        self.assertEqual(gpu["in_use_bytes"], 1073741824)
        self.assertIsNone(parse_gpu("no gpu stats here"))

    def test_build_output_quiet_vs_alert(self):
        base_kwargs = dict(
            ncpu=10,
            load=(1.5, 1.8, 1.4),
            gpu={"pct": 24.0, "model": "Apple M4", "cores": 10, "in_use_bytes": 1073741824},
            mem={"used_bytes": 8 * 1024**3, "total_bytes": 16 * 1024**3, "pct": 50.0},
            swap_used_mb=0.0,
            swap_total_mb=0.0,
            disk={"used_bytes": 200 * 1024**3, "free_bytes": 300 * 1024**3, "total_bytes": 500 * 1024**3, "pct": 40.0},
            uptime_sec=86400 * 5,
            battery=None,
            network={"iface": "en0", "ip": "192.168.1.10", "rx_rate": 102400, "tx_rate": 20480},
            top_cpu=[{"pid": 101, "cpu": 12.5, "rss_bytes": 500 * 1024**2, "name": "Chrome"}],
            top_mem=[{"pid": 101, "cpu": 12.5, "rss_bytes": 500 * 1024**2, "name": "Chrome"}],
        )
        quiet = build_output(cpu_pct=18.0, **base_kwargs)
        self.assertEqual(quiet["text"], "")
        self.assertEqual(quiet["imagesymbol"], "gauge.with.dots.needle.33percent")
        self.assertEqual(quiet["menus"][2]["text"], "GPU")
        self.assertEqual(quiet["menus"][2]["badge"], "24%")
        self.assertEqual(quiet["menus"][2]["subtext"], "Apple M4 · 10 cores · 1.0 GB in use")

        alert = build_output(cpu_pct=88.0, **base_kwargs)
        self.assertEqual(alert["text"], "CPU 88%")
        self.assertEqual(alert["imagesymbol"], "exclamationmark.triangle")


if __name__ == "__main__":
    unittest.main()
