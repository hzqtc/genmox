import json
import os
import tempfile
import unittest

from colors import (
    extract_colors,
    extract_hex_colors,
    extract_hsl_colors,
    extract_rgb_colors,
    format_hsl,
    format_rgb,
)
from dates import extract_datetimes, format_datetime_choices
from extractors import (
    classify_clipboard,
    extract_paths,
    extract_urls,
    normalize_path,
    normalize_url,
)
from history import (
    MAX_PER_SECTION,
    clear_all_history,
    clipboard_hash,
    delete_item,
    empty_history,
    load_history,
    merge_classified,
)
from render import build_menu


class TestClipboardMonitor(unittest.TestCase):
    def test_hex_ignores_git_shas_uuids_and_words(self):
        self.assertEqual(extract_hex_colors("commit 8b703e9 and decade facade 123456"), {})
        self.assertEqual(
            extract_hex_colors("f889ad60-65a7-42d0-8991-8745e6e6851c"),
            {},
        )
        self.assertEqual(
            extract_hex_colors("color: #f0a; bg: #FF9E6D80"),
            {"#f0a": "#ff00aa", "#FF9E6D80": "#ff9e6d80"},
        )
        self.assertEqual(extract_hex_colors("FF9E6D"), {"FF9E6D": "#ff9e6d"})
        self.assertEqual(extract_hex_colors("940861"), {})

    def test_rgb_and_hsl_validation(self):
        self.assertEqual(extract_rgb_colors("rgb(999, 0, 0)"), {})
        self.assertEqual(
            extract_rgb_colors("rgb(255 0 128 / 50%)"),
            {"rgb(255 0 128 / 50%)": "#ff008080"},
        )
        self.assertEqual(
            extract_hsl_colors("hsl(360, 100%, 50%)"),
            {"hsl(360, 100%, 50%)": "#ff0000"},
        )
        self.assertEqual(format_rgb("#ff8000"), "rgb(255, 128, 0)")
        self.assertEqual(format_hsl("#ff0000"), "hsl(0, 100%, 50%)")

    def test_url_normalization_and_extraction(self):
        self.assertEqual(
            normalize_url("HTTPS://Example.COM:443/path/?utm_source=x&id=42&fbclid=abc)."),
            "https://example.com/path/?id=42",
        )
        self.assertEqual(
            normalize_url("https://en.wikipedia.org/wiki/Foo_(bar)."),
            "https://en.wikipedia.org/wiki/Foo_(bar)",
        )
        urls = extract_urls("check https://example.com/a and https://example.com/a.")
        self.assertEqual(urls, ["https://example.com/a"])

    def test_path_normalization(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            norm = os.path.normpath(tmpdir)
            self.assertEqual(normalize_path(f'"{tmpdir}/"'), norm)
            self.assertEqual(normalize_path(f"file://{tmpdir}"), norm)
            self.assertIsNone(normalize_path("/definitely/does/not/exist/12345"))
            self.assertIsNone(normalize_path("plain text"))
            # Embedded directories inside larger text / shell commands
            self.assertEqual(
                extract_paths(f"cd {tmpdir}/ && ls {tmpdir}."),
                [norm],
            )
            self.assertEqual(
                extract_paths(f"see https://example.com{tmpdir} and `{tmpdir}`"),
                [norm],
            )
            # Existing file path with :line-range preserves the file path itself
            sample_file = os.path.join(tmpdir, "genmox.json")
            with open(sample_file, "w", encoding="utf-8") as f:
                f.write("{}")
            self.assertEqual(normalize_path(f"{sample_file}:47-53"), os.path.normpath(sample_file))
            self.assertEqual(extract_paths(f"open {sample_file}#L10-L20"), [os.path.normpath(sample_file)])

    def test_datetime_extraction_and_formats(self):
        # ISO datetime does not also emit standalone date or time
        iso = extract_datetimes("2026-12-06T21:24:03-08:00")
        self.assertEqual(len(iso), 1)
        self.assertEqual(iso[0]["kind"], "datetime")
        _, choices = format_datetime_choices(iso[0])
        labels = [c[0] for c in choices]
        self.assertEqual(labels, ["Copy ISO 8601", "Copy UTC", "Copy Readable", "Copy Date", "Copy Unix"])

        # Date only
        d = extract_datetimes("Dec 6, 2026")
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["kind"], "date")
        self.assertEqual(d[0]["value"], "2026-12-06")
        _, d_choices = format_datetime_choices(d[0])
        self.assertEqual(dict(d_choices)["Copy US"], "12/06/2026")

        # Time only
        t = extract_datetimes("9:24 PM")
        self.assertEqual(len(t), 1)
        self.assertEqual(t[0]["kind"], "time")
        self.assertEqual(t[0]["value"], "21:24")
        _, t_choices = format_datetime_choices(t[0])
        self.assertEqual(dict(t_choices)["Copy 24-hour"], "21:24")
        self.assertEqual(dict(t_choices)["Copy 12-hour"], "9:24 PM")

        # Standalone Unix timestamp works; invalid times/dates rejected
        u = extract_datetimes("1796621043")
        self.assertEqual(len(u), 1)
        self.assertEqual(u[0]["kind"], "datetime")
        self.assertEqual(extract_datetimes("25:99"), [])
        self.assertEqual(extract_datetimes("2026-02-31"), [])

    def test_classify_clipboard(self):
        c_url = classify_clipboard("https://example.com/2026-12-06/page?utm_medium=social")
        self.assertEqual(c_url["urls"], ["https://example.com/2026-12-06/page"])
        self.assertEqual(c_url["datetimes"], [])
        self.assertIsNone(c_url["text"])

        c_color = classify_clipboard("#ff9e6d")
        self.assertEqual(c_color["colors"], {"#ff9e6d": "#ff9e6d"})
        self.assertIsNone(c_color["text"])

        c_dt = classify_clipboard("2026-12-06")
        self.assertEqual(len(c_dt["datetimes"]), 1)
        self.assertIsNone(c_dt["text"])

        c_text = classify_clipboard("hello world this is a regular note")
        self.assertEqual(c_text["text"], "hello world this is a regular note")

    def test_history_caps_delete_and_clear(self):
        hist = empty_history()
        for i in range(10):
            url = f"https://example.com/{i}"
            classified = classify_clipboard(url)
            hist, _ = merge_classified(hist, classified, clipboard_hash(url))
        self.assertEqual(len(hist["urls"]), MAX_PER_SECTION)
        self.assertEqual(hist["urls"][0], "https://example.com/9")

        hist = delete_item(hist, "urls", "https://example.com/9")
        self.assertNotIn("https://example.com/9", hist["urls"])

        with tempfile.TemporaryDirectory() as tmpdir:
            hpath = os.path.join(tmpdir, "hist.json")
            clear_all_history("abc123", path=hpath)
            loaded = load_history(path=hpath)
            self.assertEqual(loaded["urls"], [])
            self.assertEqual(loaded["last_clipboard_hash"], "abc123")

    def test_build_menu_sections_submenus_and_delete(self):
        long_text = "This is a very long copied text snippet that should be truncated in the menu item title."
        with tempfile.NamedTemporaryFile() as tmpfile:
            hist = {
                "colors": {"#ff9e6d": "#ff9e6d"},
                "datetimes": [{"raw": "2026-12-06", "kind": "date", "value": "2026-12-06"}],
                "urls": ["https://example.com/docs"],
                "paths": [tmpfile.name],
                "texts": [long_text],
                "last_clipboard_hash": "h1",
            }
            out = json.loads(build_menu(hist, "/path/main.py"))
            self.assertEqual(out["imagesymbol"], "doc.on.clipboard")

            headers = [m["text"] for m in out["menus"] if m.get("sectionheader")]
            self.assertEqual(headers, ["Colors", "Date & Time", "URLs", "Paths", "Text"])
            self.assertEqual(out["menus"][-1]["text"], "Clear all")

            # Every data item has a Delete submenu entry
            data_items = [m for m in out["menus"] if "submenus" in m]
            self.assertEqual(len(data_items), 5)
            for item in data_items:
                self.assertEqual(item["submenus"][-1]["text"], "Delete")
                self.assertEqual(item["submenus"][-1]["click"][2], "--delete")

            # File path uses `open -R` to reveal and select in Finder
            path_item = data_items[3]
            self.assertEqual(path_item["submenus"][0]["text"], "Reveal in Finder")
            self.assertEqual(path_item["submenus"][0]["click"], ["/usr/bin/open", "-R", tmpfile.name])

            # Text item has truncated preview; full text tooltip lives on its Copy submenu item
            text_item = data_items[4]
            self.assertTrue(text_item["text"].endswith("…"))
            self.assertNotIn("tooltip", text_item)
            self.assertEqual(text_item["submenus"][0]["tooltip"], long_text)

        # Verify extract_colors still works
        self.assertEqual(extract_colors("coral")["coral"].lower(), "#ff7f50")


if __name__ == "__main__":
    unittest.main()
