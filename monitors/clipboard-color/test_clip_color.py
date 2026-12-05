import json
import unittest

from clip_color import (
    HexColorExtractor,
    HslColorExtractor,
    RgbColorExtractor,
    extract_color,
    format_hsl,
    format_results,
    format_rgb,
)


class TestClipboardColor(unittest.TestCase):
    def test_hex_ignores_git_shas_uuids_and_words(self):
        ext = HexColorExtractor()
        self.assertEqual(ext.extractColor("commit 8b703e9 and decade facade 123456"), {})
        self.assertEqual(
            ext.extractColor("f889ad60-65a7-42d0-8991-8745e6e6851c"),
            {},
        )
        self.assertEqual(ext.extractColor("color: #f0a; bg: #FF9E6D80"), {
            "#f0a": "#ff00aa",
            "#FF9E6D80": "#ff9e6d80",
        })
        # Standalone bare 6-digit hex with a-f works, pure digits (OTP/zip) do not.
        self.assertEqual(ext.extractColor("FF9E6D"), {"FF9E6D": "#ff9e6d"})
        self.assertEqual(ext.extractColor("940861"), {})

    def test_rgb_validation_and_modern_syntax(self):
        ext = RgbColorExtractor()
        self.assertEqual(ext.extractColor("rgb(999, 0, 0)"), {})
        self.assertEqual(ext.extractColor("rgba(255, 0, 0, 1.5)"), {})
        self.assertEqual(
            ext.extractColor("rgb(255, 128, 0) and rgb(255 0 128 / 50%)"),
            {
                "rgb(255, 128, 0)": "#ff8000",
                "rgb(255 0 128 / 50%)": "#ff008080",
            },
        )

    def test_hsl_wraps_360_and_validates_bounds(self):
        ext = HslColorExtractor()
        self.assertEqual(ext.extractColor("hsl(360, 100%, 50%)"), {"hsl(360, 100%, 50%)": "#ff0000"})
        self.assertEqual(ext.extractColor("hsl(400, 100%, 50%)"), {})
        self.assertEqual(ext.extractColor("hsl(120 100% 50% / 50%)"), {"hsl(120 100% 50% / 50%)": "#00ff0080"})

    def test_format_rgb_and_hsl(self):
        self.assertEqual(format_rgb("#ff8000"), "rgb(255, 128, 0)")
        self.assertEqual(format_hsl("#ff0000"), "hsl(0, 100%, 50%)")

    def test_format_results_submenu_and_empty(self):
        empty = json.loads(format_results({}))
        self.assertEqual(empty["imagesymbol"], "paintpalette")
        self.assertEqual(empty["menus"][0]["text"], "No colors copied yet")

        populated = json.loads(format_results({"#ff9e6d": "#ff9e6d"}))
        item = populated["menus"][0]
        self.assertEqual(item["imagecolor"], "#ff9e6d")
        self.assertEqual(item["subtext"], "rgb(255, 158, 109)")
        self.assertEqual([s["text"] for s in item["submenus"][:3]], ["Copy HEX", "Copy RGB", "Copy HSL"])
        self.assertEqual(populated["menus"][-1]["text"], "Clear history")

    def test_extract_color_combined(self):
        res = extract_color("border: 1px solid coral; color: #0f0;")
        self.assertEqual(res["#0f0"], "#00ff00")
        self.assertEqual(res["coral"].lower(), "#ff7f50")


if __name__ == "__main__":
    unittest.main()
