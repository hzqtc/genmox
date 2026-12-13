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
from contacts import extract_contacts, normalize_email, normalize_phone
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
    clear_section,
    clipboard_hash,
    delete_item,
    empty_history,
    load_history,
    merge_classified,
    merge_image,
)
from images import format_image_size, save_image_to_desktop
from render import build_menu
from tracking import extract_tracking_numbers, match_standalone_tracking, tracking_url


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
            self.assertEqual(
                extract_paths(f"cd {tmpdir}/ && ls {tmpdir}."),
                [norm],
            )
            self.assertEqual(
                extract_paths(f"see https://example.com{tmpdir} and `{tmpdir}`"),
                [norm],
            )
            sample_file = os.path.join(tmpdir, "genmox.json")
            with open(sample_file, "w", encoding="utf-8") as f:
                f.write("{}")
            self.assertEqual(normalize_path(f"{sample_file}:47-53"), os.path.normpath(sample_file))
            self.assertEqual(
                extract_paths(f"open {sample_file}#L10-L20"),
                [os.path.normpath(sample_file)],
            )

    def test_datetime_extraction_and_formats(self):
        iso = extract_datetimes("2026-12-06T21:24:03-08:00")
        self.assertEqual(len(iso), 1)
        self.assertEqual(iso[0]["kind"], "datetime")
        _, choices = format_datetime_choices(iso[0])
        labels = [c[0] for c in choices]
        self.assertEqual(
            labels,
            ["Copy ISO 8601", "Copy UTC", "Copy Readable", "Copy Date", "Copy Unix"],
        )

        d = extract_datetimes("Dec 6, 2026")
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["kind"], "date")
        self.assertEqual(d[0]["value"], "2026-12-06")
        _, d_choices = format_datetime_choices(d[0])
        self.assertEqual(dict(d_choices)["Copy US"], "12/06/2026")

        t = extract_datetimes("9:24 PM")
        self.assertEqual(len(t), 1)
        self.assertEqual(t[0]["kind"], "time")
        self.assertEqual(t[0]["value"], "21:24")
        _, t_choices = format_datetime_choices(t[0])
        self.assertEqual(dict(t_choices)["Copy 24-hour"], "21:24")
        self.assertEqual(dict(t_choices)["Copy 12-hour"], "9:24 PM")

        u = extract_datetimes("1796621043")
        self.assertEqual(len(u), 1)
        self.assertEqual(u[0]["kind"], "datetime")
        self.assertEqual(extract_datetimes("25:99"), [])
        self.assertEqual(extract_datetimes("2026-02-31"), [])

    def test_contacts_extraction(self):
        self.assertEqual(normalize_email("Alice@Example.COM"), "Alice@example.com")
        self.assertIsNone(normalize_email("not-an-email"))

        us = normalize_phone("(415) 555-2671")
        self.assertIsNotNone(us)
        assert us is not None
        self.assertEqual(us["value"], "+14155552671")
        self.assertEqual(us["display"], "(415) 555-2671")
        self.assertEqual(us["digits"], "4155552671")

        intl = normalize_phone("+44 20 7946 0958")
        self.assertIsNotNone(intl)
        assert intl is not None
        self.assertEqual(intl["value"], "+442079460958")

        # Dates and bare integers should not match as phone numbers
        self.assertEqual(extract_contacts("2026-12-06 and 1796621043"), [])

        mixed = extract_contacts("Reach me at bob@example.com or 415-555-2671 / +1 415-555-2671.")
        self.assertEqual(len(mixed), 2)
        self.assertEqual(mixed[0]["kind"], "email")
        self.assertEqual(mixed[1]["value"], "+14155552671")

    def test_tracking_extraction_and_urls(self):
        ups = match_standalone_tracking("1Z 999 AA1 01 2345 6784")
        self.assertEqual(ups, {"number": "1Z999AA10123456784", "carrier": "UPS"})
        self.assertEqual(
            tracking_url("UPS", "1Z999AA10123456784"),
            "https://www.ups.com/track?tracknum=1Z999AA10123456784",
        )

        usps = extract_tracking_numbers("USPS label 9400111899223344556677")
        self.assertEqual(usps, [{"number": "9400111899223344556677", "carrier": "USPS"}])

        fedex_bare = match_standalone_tracking("784930284712")
        self.assertEqual(fedex_bare, {"number": "784930284712", "carrier": "FedEx"})

        # Without FedEx context, 12-digit number inside prose is not falsely extracted
        self.assertEqual(extract_tracking_numbers("Order 784930284712 confirmed"), [])
        self.assertEqual(
            extract_tracking_numbers("FedEx shipment 784930284712 on the way"),
            [{"number": "784930284712", "carrier": "FedEx"}],
        )

        ontrac = extract_tracking_numbers("Carrier code C11234567890123")
        self.assertEqual(ontrac, [{"number": "C11234567890123", "carrier": "OnTrac"}])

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

        c_email = classify_clipboard("alice@example.com")
        self.assertEqual(len(c_email["contacts"]), 1)
        self.assertIsNone(c_email["text"])

        c_phone = classify_clipboard("(415) 555-2671")
        self.assertEqual(len(c_phone["contacts"]), 1)
        self.assertIsNone(c_phone["text"])

        c_track = classify_clipboard("1Z999AA10123456784")
        self.assertEqual(len(c_track["tracking"]), 1)
        self.assertIsNone(c_track["text"])

        c_text = classify_clipboard("hello world this is a regular note")
        self.assertEqual(c_text["text"], "hello world this is a regular note")

    def test_history_caps_delete_clear_and_image_pruning(self):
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
            cache_dir = os.path.join(tmpdir, ".clipboard-images")
            os.makedirs(cache_dir)
            # Add MAX_PER_SECTION + 1 images and verify the oldest file is pruned
            for i in range(MAX_PER_SECTION + 1):
                img_id = f"img{i:02d}"
                img_path = os.path.join(cache_dir, f"{img_id}.png")
                with open(img_path, "wb") as f:
                    f.write(b"\x89PNG\r\n\x1a\n" + bytes([i]))
                entry = {
                    "id": img_id,
                    "path": img_path,
                    "width": 100,
                    "height": 50,
                    "size": 9,
                    "created": "2026-12-06T21:40:00",
                }
                hist, _ = merge_image(hist, entry, i + 1, cache_dir=cache_dir)

            self.assertEqual(len(hist["images"]), MAX_PER_SECTION)
            self.assertFalse(os.path.exists(os.path.join(cache_dir, "img00.png")))
            self.assertTrue(os.path.exists(os.path.join(cache_dir, f"img{MAX_PER_SECTION:02d}.png")))

            # Save image to custom desktop dir
            desktop_dir = os.path.join(tmpdir, "Desktop")
            saved = save_image_to_desktop(hist["images"][0]["path"], desktop_dir=desktop_dir)
            self.assertIsNotNone(saved)
            assert saved is not None
            self.assertTrue(os.path.exists(saved))
            self.assertEqual(format_image_size(512), "512 B")
            self.assertEqual(format_image_size(4096), "4 KB")
            self.assertEqual(format_image_size(2 * 1024 * 1024), "2.0 MB")

            # Delete image prunes its cached PNG
            newest_id = hist["images"][0]["id"]
            hist = delete_item(hist, "images", newest_id, cache_dir=cache_dir)
            self.assertFalse(os.path.exists(os.path.join(cache_dir, f"{newest_id}.png")))

            # Clear a single non-image section leaves other sections and markers intact
            hist["colors"] = {"#ff9e6d": "#ff9e6d"}
            hist["last_clipboard_hash"] = "keep-hash"
            hist = clear_section(hist, "colors", cache_dir=cache_dir)
            self.assertEqual(hist["colors"], {})
            self.assertGreater(len(hist["urls"]), 0)
            self.assertGreater(len(hist["images"]), 0)
            self.assertEqual(hist["last_clipboard_hash"], "keep-hash")

            # Clear images section empties images and prunes all cached PNGs, preserving other sections
            hist = clear_section(hist, "images", cache_dir=cache_dir)
            self.assertEqual(hist["images"], [])
            self.assertEqual(os.listdir(cache_dir), [])
            self.assertGreater(len(hist["urls"]), 0)
            self.assertEqual(hist["last_pasteboard_change_count"], MAX_PER_SECTION + 1)

            # Clear all prunes remaining cached PNGs and preserves clipboard markers
            hpath = os.path.join(tmpdir, "hist.json")
            clear_all_history("abc123", current_change_count=42, path=hpath, cache_dir=cache_dir)
            self.assertEqual(os.listdir(cache_dir), [])
            loaded = load_history(path=hpath)
            self.assertEqual(loaded["urls"], [])
            self.assertEqual(loaded["images"], [])
            self.assertEqual(loaded["last_clipboard_hash"], "abc123")
            self.assertEqual(loaded["last_pasteboard_change_count"], 42)

    def test_build_menu_sections_submenus_and_delete(self):
        long_text = "This is a very long copied text snippet that should be truncated in the menu item title."
        with tempfile.NamedTemporaryFile(suffix=".png") as tmpimg, tempfile.NamedTemporaryFile() as tmpfile:
            hist = {
                "images": [
                    {
                        "id": "deadbeef",
                        "path": tmpimg.name,
                        "width": 1280,
                        "height": 720,
                        "size": 45056,
                        "created": "2026-12-06T21:40:00",
                    }
                ],
                "colors": {"#ff9e6d": "#ff9e6d"},
                "datetimes": [{"raw": "2026-12-06", "kind": "date", "value": "2026-12-06"}],
                "contacts": [
                    {"kind": "email", "value": "alice@example.com", "display": "alice@example.com"},
                    {
                        "kind": "phone",
                        "value": "+14155552671",
                        "display": "(415) 555-2671",
                        "digits": "4155552671",
                    },
                ],
                "tracking": [{"number": "1Z999AA10123456784", "carrier": "UPS"}],
                "urls": ["https://example.com/docs"],
                "paths": [tmpfile.name],
                "texts": [long_text],
                "last_clipboard_hash": "h1",
                "last_pasteboard_change_count": 7,
            }
            out = json.loads(build_menu(hist, "/path/main.py"))
            self.assertEqual(out["imagesymbol"], "doc.on.clipboard")

            headers = [m["text"] for m in out["menus"] if m.get("sectionheader")]
            self.assertEqual(
                headers,
                ["Images", "Colors", "Date & Time", "Contacts", "Tracking", "URLs", "Paths", "Text"],
            )
            clear_items = [m for m in out["menus"] if m.get("text") == "Clear"]
            self.assertEqual(
                [m["click"][2:] for m in clear_items],
                [
                    ["--clear-section", "images"],
                    ["--clear-section", "colors"],
                    ["--clear-section", "datetimes"],
                    ["--clear-section", "contacts"],
                    ["--clear-section", "tracking"],
                    ["--clear-section", "urls"],
                    ["--clear-section", "paths"],
                    ["--clear-section", "texts"],
                ],
            )
            self.assertTrue(all(m.get("refresh") is True for m in clear_items))
            self.assertEqual(out["menus"][-1]["text"], "Clear all")

            data_items = [m for m in out["menus"] if "submenus" in m]
            self.assertEqual(len(data_items), 9)
            for item in data_items:
                self.assertEqual(item["submenus"][-1]["text"], "Delete")
                self.assertEqual(item["submenus"][-1]["click"][2], "--delete")

            # Image item has thumbnail path, submenu image preview, and Copy/Save actions
            img_item = data_items[0]
            self.assertEqual(img_item["image"], tmpimg.name)
            self.assertEqual(img_item["text"], "1280 × 720")
            self.assertEqual(img_item["submenus"][0]["imagepreview"], tmpimg.name)
            self.assertEqual(img_item["submenus"][2]["click"][2], "--copy-image")
            self.assertEqual(img_item["submenus"][5]["click"][2], "--save-image")

            # Contacts items
            email_item = data_items[3]
            self.assertEqual(email_item["submenus"][0]["click"], ["/usr/bin/open", "mailto:alice@example.com"])
            phone_item = data_items[4]
            self.assertEqual(phone_item["submenus"][0]["click"], ["/usr/bin/open", "tel:+14155552671"])
            self.assertEqual(phone_item["submenus"][1]["click"], ["/usr/bin/open", "facetime:+14155552671"])

            # Tracking item opens carrier URL
            track_item = data_items[5]
            self.assertEqual(track_item["subtext"], "UPS")
            self.assertEqual(
                track_item["submenus"][0]["click"],
                ["/usr/bin/open", "https://www.ups.com/track?tracknum=1Z999AA10123456784"],
            )

            # File path uses `open -R` to reveal and select in Finder
            path_item = data_items[7]
            self.assertEqual(path_item["submenus"][0]["text"], "Reveal in Finder")
            self.assertEqual(path_item["submenus"][0]["click"], ["/usr/bin/open", "-R", tmpfile.name])

            # Text item has truncated preview; full text tooltip lives on its Copy submenu item
            text_item = data_items[8]
            self.assertTrue(text_item["text"].endswith("…"))
            self.assertNotIn("tooltip", text_item)
            self.assertEqual(text_item["submenus"][0]["tooltip"], long_text)

        self.assertEqual(extract_colors("coral")["coral"].lower(), "#ff7f50")


if __name__ == "__main__":
    unittest.main()
