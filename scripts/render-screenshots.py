#!/usr/bin/env python3
"""Generate 2x Retina macOS dark-mode menu bar screenshots for all GenMoX monitors using mock data."""

from __future__ import annotations

import base64
import html
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCREENSHOTS_DIR = REPO_ROOT / "screenshots"
CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

_SF_SYMBOL_JXA = r"""
ObjC.import("AppKit");
function run(argv) {
  var out = {};
  for (var i = 0; i < argv.length; i++) {
    var name = argv[i];
    var cfg = $.NSImageSymbolConfiguration.configurationWithPointSizeWeight(14, $.NSFontWeightMedium);
    var img = $.NSImage.imageWithSystemSymbolNameAccessibilityDescription(name, "");
    if (!img || img.isNil()) continue;
    img = img.imageWithSymbolConfiguration(cfg);
    var sz = img.size;
    var scale = 2.0;
    var pw = Math.max(1, Math.round(sz.width * scale));
    var ph = Math.max(1, Math.round(sz.height * scale));
    var rep = $.NSBitmapImageRep.alloc.initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(
      null, pw, ph, 8, 4, true, false, $.NSDeviceRGBColorSpace, 0, 0
    );
    rep.size = sz;
    $.NSGraphicsContext.saveGraphicsState;
    var ctx = $.NSGraphicsContext.graphicsContextWithBitmapImageRep(rep);
    $.NSGraphicsContext.setCurrentContext(ctx);
    var rect = $.NSMakeRect(0, 0, sz.width, sz.height);
    img.drawInRectFromRectOperationFraction(rect, $.NSZeroRect, $.NSCompositingOperationSourceOver, 1.0);
    $.NSColor.whiteColor.setFill;
    $.NSRectFillUsingOperation(rect, $.NSCompositingOperationSourceAtop);
    $.NSGraphicsContext.restoreGraphicsState;
    var png = rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $({}));
    out[name] = {
      w: Math.round(sz.width),
      h: Math.round(sz.height),
      b64: ObjC.unwrap(png.base64EncodedStringWithOptions(0))
    };
  }
  return JSON.stringify(out);
}
"""


def export_sf_symbols(symbol_names: list[str]) -> dict[str, dict[str, Any]]:
    unique = sorted({s for s in symbol_names if s})
    if not unique:
        return {}
    out = subprocess.check_output(
        ["/usr/bin/osascript", "-l", "JavaScript", "-e", _SF_SYMBOL_JXA, *unique],
        text=True,
    )
    return json.loads(out)


def _img_data_uri(path: str) -> str:
    if not path or not os.path.isfile(path):
        return ""
    ext = Path(path).suffix.lower().lstrip(".")
    mime = "image/svg+xml" if ext == "svg" else f"image/{'jpeg' if ext == 'jpg' else ext or 'png'}"
    b64 = base64.b64encode(Path(path).read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _make_sample_preview_svg() -> str:
    """Crisp mock screenshot thumbnail/preview (a miniature code/terminal card) as a data URI."""
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="480" height="300" viewBox="0 0 480 300">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#1e293b"/>
      <stop offset="100%" stop-color="#0f172a"/>
    </linearGradient>
  </defs>
  <rect width="480" height="300" fill="url(#bg)"/>
  <rect x="24" y="22" width="432" height="256" rx="12" fill="#111827" stroke="#334155" stroke-width="2"/>
  <circle cx="48" cy="44" r="6" fill="#ef4444"/>
  <circle cx="68" cy="44" r="6" fill="#f59e0b"/>
  <circle cx="88" cy="44" r="6" fill="#22c55e"/>
  <rect x="44" y="72" width="160" height="12" rx="4" fill="#38bdf8" opacity="0.85"/>
  <rect x="44" y="98" width="280" height="10" rx="4" fill="#94a3b8" opacity="0.7"/>
  <rect x="44" y="118" width="220" height="10" rx="4" fill="#a78bfa" opacity="0.8"/>
  <rect x="44" y="138" width="320" height="10" rx="4" fill="#34d399" opacity="0.75"/>
  <rect x="44" y="168" width="190" height="10" rx="4" fill="#fbbf24" opacity="0.8"/>
  <rect x="44" y="188" width="260" height="10" rx="4" fill="#94a3b8" opacity="0.6"/>
  <rect x="44" y="218" width="130" height="30" rx="8" fill="#2563eb"/>
  <rect x="190" y="218" width="100" height="30" rx="8" fill="#1e293b" stroke="#475569"/>
</svg>"""
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def _monogram_logo(letter: str, bg: str) -> str:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
        f'<rect width="64" height="64" rx="14" fill="{bg}"/>'
        f'<text x="32" y="43" text-anchor="middle" font-family="-apple-system,sans-serif" '
        f'font-size="32" font-weight="700" fill="#ffffff">{html.escape(letter)}</text></svg>'
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def build_mock_monitors() -> dict[str, dict[str, Any]]:
    """Return mock GenMoX JSON payloads (plus optional open submenu index) for all 10 monitors."""
    # Reuse real bambu-printer renderer with mock telemetry
    sys.path.insert(0, str(REPO_ROOT / "monitors" / "bambu-printer"))
    from render import build_output as build_bambu_output  # type: ignore

    bambu_payload = build_bambu_output(
        "Bambu A1",
        {
            "gcode_state": "RUNNING",
            "mc_percent": 68,
            "mc_remaining_time": 47,
            "layer_num": 136,
            "total_layer_num": 200,
            "subtask_name": "Gridfinity_Desk_Organizer.gcode.3mf",
            "nozzle_temper": 220.2,
            "nozzle_target_temper": 220,
            "bed_temper": 65.0,
            "bed_target_temper": 65,
            "spd_lvl": 2,
            "wifi_signal": "-48dBm",
            "ams": {
                "tray_now": "0",
                "ams": [
                    {
                        "id": "0",
                        "tray": [
                            {
                                "id": "0",
                                "tray_type": "PLA",
                                "tray_sub_brands": "PLA Matte",
                                "tray_color": "3B82F6FF",
                                "remain": 75,
                            },
                            {
                                "id": "1",
                                "tray_type": "PLA",
                                "tray_sub_brands": "PLA Basic",
                                "tray_color": "F59E0BFF",
                                "remain": 60,
                            },
                            {
                                "id": "2",
                                "tray_type": "PETG",
                                "tray_sub_brands": "PETG HF",
                                "tray_color": "E5E7EBFF",
                                "remain": 90,
                            },
                        ],
                    }
                ],
            },
        },
        online=True,
    )

    sample_preview = _make_sample_preview_svg()

    # Reuse cached stock logos if available, else clean monogram SVGs
    def stock_logo(sym: str, fallback_letter: str, bg: str) -> str:
        cached = Path(f"/tmp/genmox-stock-logos/{sym}.png")
        if cached.is_file() and cached.stat().st_size > 0:
            return _img_data_uri(str(cached))
        return _monogram_logo(fallback_letter, bg)

    return {
        "bambu-printer": {
            "payload": bambu_payload,
            "width": 320,
        },
        "brew-status": {
            "payload": {
                "imagesymbol": "mug.fill",
                "text": "4",
                "menus": [
                    {"text": "Upgrade all", "click": "upgrade"},
                    {"text": "-"},
                    {"text": "Formulae", "sectionheader": True},
                    {
                        "text": "git (2.48.1 → 2.49.0)",
                        "subtext": "Distributed revision control system",
                        "click": "open",
                    },
                    {
                        "text": "ripgrep (14.1.0 → 14.1.1)",
                        "subtext": "Search tool like grep and The Silver Searcher",
                        "click": "open",
                    },
                    {"text": "-"},
                    {"text": "Dependencies", "sectionheader": True},
                    {
                        "text": "openssl@3 (3.4.0 → 3.4.1)",
                        "subtext": "Cryptography and SSL/TLS Toolkit",
                        "click": "open",
                    },
                    {"text": "-"},
                    {"text": "Casks", "sectionheader": True},
                    {
                        "text": "ghostty (1.1.2 → 1.1.3)",
                        "subtext": "Terminal emulator using platform-native UI",
                        "click": "open",
                    },
                    {"text": "-"},
                    {"text": "Services (1/2)", "sectionheader": True},
                    {
                        "text": "mpd (running)",
                        "imagesymbol": "circle.fill",
                        "imagecolor": "#22C55E",
                        "submenus": [
                            {"text": "Restart", "click": "restart"},
                            {"text": "Stop", "click": "stop"},
                        ],
                    },
                    {
                        "text": "postgresql@17 (stopped)",
                        "imagesymbol": "circle",
                        "imagecolor": "#9CA3AF",
                        "submenus": [
                            {"text": "Start", "click": "start"},
                            {"text": "Restart", "click": "restart"},
                        ],
                    },
                    {"text": "-"},
                    {"text": "Clean up (184M)", "click": "cleanup"},
                ],
            },
            "width": 360,
        },
        "chinese-calendar": {
            "payload": {
                "imagesymbol": "moonphase.waning.crescent",
                "text": "十月廿七",
                "menus": [
                    {
                        "text": "今天是：丙午年 十月廿七",
                        "subtext": "马年 · 己亥月 · 甲寅日",
                    },
                    {
                        "text": "当前时辰：亥时 (21:00–23:00)",
                        "subtext": "人定 · 亥时二刻",
                    },
                    {
                        "text": "月相：残月 (14%)",
                        "badge": "第27/30天",
                        "subtext": "下次新月 12月9日 · 满月 12月24日",
                        "click": "open",
                    },
                    {"text": "-"},
                    {
                        "text": "下一个节日是：腊八节",
                        "subtext": "1月15日 · 40天后",
                        "badge": "腊月初八",
                        "submenus": [{"text": "腊八节"}],
                    },
                    {
                        "text": "下一个节气是：大雪",
                        "subtext": "12月7日 · 1天后",
                        "badge": "十月廿八",
                        "submenus": [{"text": "大雪"}],
                    },
                ],
            },
            "width": 340,
        },
        "clipboard": {
            "payload": {
                "imagesymbol": "doc.on.clipboard",
                "text": "",
                "menus": [
                    {"text": "Images", "sectionheader": True},
                    {
                        "text": "1280 × 720",
                        "subtext": "44 KB · 9:40 PM",
                        "image_uri": sample_preview,
                        "submenus": [
                            {"imagepreview_uri": sample_preview},
                            {"text": "-"},
                            {"text": "Copy image", "click": "copy"},
                            {"text": "Open in Preview", "click": "open"},
                            {"text": "Reveal in Finder", "click": "open"},
                            {"text": "Save to Desktop", "click": "save"},
                            {"text": "-"},
                            {"text": "Delete", "click": "del"},
                        ],
                    },
                    {"text": "-"},
                    {"text": "Colors", "sectionheader": True},
                    {
                        "text": "#FF9E6D",
                        "imagecolor": "#FF9E6D",
                        "subtext": "rgb(255, 158, 109)",
                        "submenus": [{"text": "Copy HEX"}],
                    },
                    {"text": "-"},
                    {"text": "Date & Time", "sectionheader": True},
                    {
                        "text": "2026-12-06T21:24:03-08:00",
                        "subtext": "Dec 6, 2026 9:24 PM",
                        "submenus": [{"text": "Copy ISO 8601"}],
                    },
                    {"text": "-"},
                    {"text": "Contacts", "sectionheader": True},
                    {
                        "text": "alex@example.com",
                        "subtext": "Email",
                        "submenus": [{"text": "Compose in Mail"}],
                    },
                    {"text": "-"},
                    {"text": "Tracking", "sectionheader": True},
                    {
                        "text": "1Z999AA10123456784",
                        "subtext": "UPS",
                        "submenus": [{"text": "Open UPS tracking"}],
                    },
                    {"text": "-"},
                    {"text": "URLs", "sectionheader": True},
                    {
                        "text": "github.com/hzqtc/genmox",
                        "subtext": "https://github.com/hzqtc/genmox",
                        "submenus": [{"text": "Open"}],
                    },
                    {"text": "-"},
                    {"text": "Clear all", "click": "clear"},
                ],
            },
            "width": 290,
            "open_submenu_index": 1,
        },
        "git-repo": {
            "payload": {
                "imagesymbol": "arrow.triangle.pull",
                "text": "",
                "menus": [
                    {
                        "text": "genmox: Uncommitted (+42 / -11) · 2 ahead / 0 behind",
                        "subtext": "254 commits; last commit just now",
                        "badge": "Objective-C",
                        "imagecolor": "#FF9E6D",
                        "submenus": [
                            {"text": "Open on GitHub", "click": "open"},
                            {"text": "Open in Finder", "click": "open"},
                            {"text": "-"},
                            {
                                "text": "CI: Passing",
                                "subtext": "build-and-test",
                                "imagesymbol": "checkmark.circle.fill",
                                "imagecolor": "#66CC99",
                                "click": "open",
                            },
                            {
                                "text": "Release: v1.4.0",
                                "subtext": "2026-11-20",
                                "click": "open",
                            },
                            {"text": "★ 42  ·  ⑂ 5"},
                            {"text": "-"},
                            {"text": "Pull Requests", "badge": "1", "click": "open"},
                            {"text": "#15 Add sysinfo monitor", "click": "open"},
                            {"text": "Issues", "badge": "2", "click": "open"},
                            {"text": "#12 Support light mode icons", "click": "open"},
                        ],
                    },
                    {
                        "text": "dotfiles: Out of sync (1 ahead / 0 behind)",
                        "subtext": "182 commits; last commit 3 hours ago",
                        "badge": "Shell",
                        "imagecolor": "#E9C7FF",
                        "submenus": [{"text": "Open on GitHub"}],
                    },
                    {
                        "text": "taproom: Up to date",
                        "subtext": "251 commits; last commit 1 day ago",
                        "badge": "Go",
                        "imagecolor": "#66CC99",
                        "submenus": [{"text": "Open on GitHub"}],
                    },
                    {
                        "text": "glance-ios: Up to date",
                        "subtext": "149 commits; last commit 4 days ago",
                        "badge": "Swift",
                        "imagecolor": "#66CC99",
                        "submenus": [{"text": "Open on GitHub"}],
                    },
                    {
                        "text": "blog: Up to date",
                        "subtext": "101 commits; last commit 1 week ago",
                        "badge": "HTML",
                        "imagecolor": "#66CC99",
                        "submenus": [{"text": "Open on GitHub"}],
                    },
                ],
            },
            "width": 470,
            "open_submenu_index": 0,
        },
        "now-playing": {
            "payload": {
                "imagesymbol": "play.circle.fill",
                "text": "2:14/5:57",
                "menus": [
                    {
                        "text": "Nuvole Bianche",
                        "subtext": "Track 4/18",
                        "submenus": [{"text": "Track"}],
                    },
                    {"text": "-"},
                    {"text": "Pause", "keyboard": "t", "click": "toggle"},
                    {"text": "Stop", "keyboard": "s", "click": "stop"},
                    {"text": "Next Track", "keyboard": "n", "click": "next"},
                    {"text": "Previous Track", "keyboard": "p", "click": "prev"},
                    {"text": "Seek", "submenus": [{"text": "Forward 5s"}]},
                    {"text": "-"},
                    {"text": "Update Database", "click": "update"},
                    {"text": "Add Tracks", "submenus": [{"text": "Add /"}]},
                    {"text": "Clear Playlist", "click": "clear"},
                    {"text": "-"},
                    {"text": "Shuffle Playlist", "click": "shuffle"},
                    {"text": "Repeat Mode", "checked": True, "click": "repeat"},
                    {"text": "Random Mode", "checked": False, "click": "random"},
                    {"text": "Single Mode", "checked": False, "click": "single"},
                    {"text": "Volume", "badge": "75%", "submenus": [{"text": "75%"}]},
                ],
            },
            "width": 270,
        },
        "shipping": {
            "payload": {
                "imagesymbol": "shippingbox.fill",
                "text": "",
                "menus": [
                    {"text": "Out for Delivery", "sectionheader": True},
                    {
                        "text": "Mechanical Keyboard (Keychron)",
                        "subtext": "Out for Delivery · San Jose, CA · ETA 2026-12-06 (today) · Last updated: 18m ago",
                        "badge": "UPS",
                        "imagecolor": "#60A5FA",
                        "submenus": [{"text": "Open tracking"}],
                    },
                    {"text": "-"},
                    {"text": "In Transit", "sectionheader": True},
                    {
                        "text": "PLA Matte Filament 4-Pack (Bambu Lab)",
                        "subtext": "In Transit · Oakland, CA · ETA 2026-12-08 (in 2 days) · Last updated: 3h ago",
                        "badge": "FedEx",
                        "imagecolor": "#FF9E6D",
                        "submenus": [{"text": "Open tracking"}],
                    },
                    {
                        "text": "USB-C GaN Charger 100W (Amazon)",
                        "subtext": "Shipped · ETA 2026-12-07 (tomorrow) · Last updated: 5h ago",
                        "badge": "Amazon",
                        "imagecolor": "#FF9E6D",
                        "submenus": [{"text": "Open order"}],
                    },
                    {"text": "-"},
                    {"text": "Delivered", "sectionheader": True},
                    {
                        "text": "Merino Wool Socks (REI)",
                        "subtext": "Delivered · Front Porch",
                        "badge": "USPS",
                        "imagecolor": "#66CC99",
                        "submenus": [{"text": "Open tracking"}],
                    },
                    {"text": "-"},
                    {"text": "Open Dashboard", "click": "open"},
                ],
            },
            "width": 520,
        },
        "stock-price": {
            "payload": {
                "imagesymbol": "chart.line.uptrend.xyaxis",
                "text": "",
                "menus": [
                    {
                        "text": [
                            {"text": "AAPL  $242.85  "},
                            {"text": "▲ +1.42% (+3.40)", "color": "#66CC99"},
                        ],
                        "subtext": "Open $239.80 · High $243.50 · Low $239.10",
                        "badge": "NASDAQ",
                        "image_uri": stock_logo("AAPL", "A", "#374151"),
                        "click": "open",
                    },
                    {
                        "text": [
                            {"text": "GOOG  $186.40  "},
                            {"text": "▲ +0.88% (+1.63)", "color": "#66CC99"},
                        ],
                        "subtext": "Open $185.10 · High $187.20 · Low $184.60",
                        "badge": "NASDAQ",
                        "image_uri": stock_logo("GOOG", "G", "#2563EB"),
                        "click": "open",
                    },
                    {
                        "text": [
                            {"text": "NVDA  $141.90  "},
                            {"text": "▲ +2.65% (+3.66)", "color": "#66CC99"},
                        ],
                        "subtext": "Open $139.00 · High $142.80 · Low $138.45",
                        "badge": "NASDAQ",
                        "image_uri": stock_logo("NVDA", "N", "#16A34A"),
                        "click": "open",
                    },
                    {
                        "text": [
                            {"text": "MSFT  $446.15  "},
                            {"text": "▼ -0.34% (-1.52)", "color": "#FF6B6B"},
                        ],
                        "subtext": "Open $447.90 · High $448.40 · Low $445.10",
                        "badge": "NASDAQ",
                        "image_uri": stock_logo("MSFT", "M", "#0284C7"),
                        "click": "open",
                    },
                    {
                        "text": [
                            {"text": "TSLA  $352.20  "},
                            {"text": "▼ -1.18% (-4.20)", "color": "#FF6B6B"},
                        ],
                        "subtext": "Open $356.00 · High $358.10 · Low $350.40",
                        "badge": "NASDAQ",
                        "image_uri": stock_logo("TSLA", "T", "#DC2626"),
                        "click": "open",
                    },
                ],
            },
            "width": 390,
        },
        "sysinfo": {
            "payload": {
                "imagesymbol": "gauge.with.dots.needle.33percent",
                "text": "",
                "menus": [
                    {"text": "System", "sectionheader": True},
                    {
                        "text": "CPU",
                        "subtext": "Load 2.14 / 2.40 / 2.08 · 10 cores",
                        "badge": "18%",
                        "imagecolor": "#66CC99",
                    },
                    {
                        "text": "GPU",
                        "subtext": "Apple M4 · 10 cores · 1.1 GB in use",
                        "badge": "14%",
                        "imagecolor": "#66CC99",
                    },
                    {
                        "text": "Memory",
                        "subtext": "11.2 GB / 16.0 GB · Swap 256 MB",
                        "badge": "70%",
                        "imagecolor": "#F59E0B",
                    },
                    {
                        "text": "Disk (/)",
                        "subtext": "142.8 GB free of 500.0 GB",
                        "badge": "71%",
                        "imagecolor": "#66CC99",
                    },
                    {"text": "Uptime", "badge": "14d 6h"},
                    {"text": "-"},
                    {"text": "Network", "sectionheader": True},
                    {
                        "text": "en0 · 192.168.1.42",
                        "subtext": "↓ 1.4 MB/s  ↑ 182 KB/s",
                        "submenus": [{"text": "Copy local IP"}],
                    },
                    {"text": "-"},
                    {"text": "Top CPU", "sectionheader": True},
                    {
                        "text": "WindowServer",
                        "subtext": "PID 384 · 412.0 MB",
                        "badge": "14.2%",
                        "submenus": [{"text": "Copy PID"}],
                    },
                    {
                        "text": "Google Chrome",
                        "subtext": "PID 1842 · 1.8 GB",
                        "badge": "9.6%",
                        "submenus": [{"text": "Copy PID"}],
                    },
                    {"text": "-"},
                    {"text": "Top Memory", "sectionheader": True},
                    {
                        "text": "Google Chrome",
                        "subtext": "PID 1842 · 9.6% CPU",
                        "badge": "1.8 GB",
                        "submenus": [{"text": "Copy PID"}],
                    },
                    {
                        "text": "Xcode",
                        "subtext": "PID 4120 · 2.1% CPU",
                        "badge": "1.2 GB",
                        "submenus": [{"text": "Copy PID"}],
                    },
                    {"text": "-"},
                    {"text": "Open Activity Monitor", "click": "open"},
                ],
            },
            "width": 340,
        },
        "tailscale": {
            "payload": {
                "imagesymbol": "network",
                "text": "",
                "menus": [
                    {
                        "text": "macbook-pro",
                        "subtext": "100.64.12.8",
                        "badge": "Connected",
                        "imagecolor": "#66CC99",
                        "submenus": [{"text": "Copy IP"}],
                    },
                    {"text": "Disconnect", "click": "down"},
                    {"text": "-"},
                    {"text": "Peers", "sectionheader": True},
                    {
                        "text": "home-nas",
                        "subtext": "100.64.12.14",
                        "badge": "Exit Node",
                        "imagecolor": "#66CC99",
                        "submenus": [{"text": "Copy IP"}],
                    },
                    {
                        "text": "homelab-ubuntu",
                        "subtext": "100.64.12.21",
                        "badge": "Online",
                        "imagecolor": "#66CC99",
                        "submenus": [{"text": "Copy IP"}],
                    },
                    {
                        "text": "iphone-16-pro",
                        "subtext": "100.64.12.35",
                        "badge": "Online",
                        "imagecolor": "#66CC99",
                        "submenus": [{"text": "Copy IP"}],
                    },
                    {
                        "text": "ipad-mini",
                        "subtext": "100.64.12.42",
                        "badge": "Offline",
                        "imagecolor": "#636366",
                        "submenus": [{"text": "Copy IP"}],
                    },
                ],
            },
            "width": 310,
        },
        "world-clock": {
            "payload": {
                "text": "PVG 14:30",
                "menus": [
                    {
                        "text": "14:30  Shanghai (PVG)",
                        "subtext": "\u2601\uFE0E 18°C · AQI 42 · ↑6:41AM ↓4:52PM (10h11m)",
                        "badge": "+16h · Tomorrow",
                        "imagesymbol": "sun.max.fill",
                        "imagecolor": "#FACC15",
                        "submenus": [{"text": "Copy time"}],
                    },
                    {
                        "text": "01:30  New York (NYC)",
                        "subtext": "\u263E 8°C · AQI 24 · ↑7:07AM ↓4:28PM (9h21m)",
                        "badge": "+3h · Tomorrow",
                        "imagesymbol": "moon.stars.fill",
                        "imagecolor": "#4F46E5",
                        "submenus": [{"text": "Copy time"}],
                    },
                    {
                        "text": "07:30  Zurich (ZRH)",
                        "subtext": "\u2602\uFE0E 2°C · AQI 18 · ↑8:02AM ↓4:36PM (8h34m)",
                        "badge": "+9h · Tomorrow",
                        "imagesymbol": "sunrise.fill",
                        "imagecolor": "#FBBF24",
                        "submenus": [{"text": "Copy time"}],
                    },
                    {
                        "text": "16:30  Tokyo (TYO)",
                        "subtext": "\u2600\uFE0E 15°C · AQI 31 · ↑6:37AM ↓4:28PM (9h51m)",
                        "badge": "+17h · Tomorrow",
                        "imagesymbol": "sunset.fill",
                        "imagecolor": "#FB923C",
                        "submenus": [{"text": "Copy time"}],
                    },
                ],
            },
            "width": 470,
        },
    }


def _render_title_html(text_field: Any, textcolor: str | None = None) -> str:
    if isinstance(text_field, list):
        parts = []
        for span in text_field:
            t = html.escape(str(span.get("text", "")))
            c = span.get("color")
            if c:
                parts.append(f'<span style="color:{html.escape(str(c))}">{t}</span>')
            else:
                parts.append(t)
        return "".join(parts)
    escaped = html.escape(str(text_field or ""))
    if textcolor:
        return f'<span style="color:{html.escape(textcolor)}">{escaped}</span>'
    return escaped


def _render_menu_items(
    items: list[dict[str, Any]],
    symbols: dict[str, dict[str, Any]],
    active_index: int | None = None,
    include_footer: bool = True,
) -> str:
    all_items = list(items)
    if include_footer:
        if all_items:
            all_items.append({"text": "-"})
        all_items.append({"text": "Refresh", "keyboard": "r", "click": "refresh"})
        all_items.append({"text": "Quit", "keyboard": "q", "click": "quit"})

    has_any_check = any(bool(it.get("checked")) for it in all_items)
    rows: list[str] = []

    for idx, it in enumerate(all_items):
        if it.get("imagepreview_uri"):
            uri = it["imagepreview_uri"]
            rows.append(
                f'<div class="preview-wrap"><img class="preview-img" src="{uri}"/></div>'
            )
            continue

        text_val = it.get("text")
        if text_val == "-":
            rows.append('<div class="sep"></div>')
            continue

        if it.get("sectionheader"):
            rows.append(f'<div class="sec-hdr">{html.escape(str(text_val))}</div>')
            continue

        is_interactive = bool(it.get("click") or it.get("copy") or it.get("submenus"))
        is_active = active_index is not None and idx == active_index
        cls = "item"
        if is_active:
            cls += " active"
        elif not is_interactive:
            cls += " disabled"

        left_html = ""
        if has_any_check:
            mark = "✓" if it.get("checked") else ""
            left_html += f'<span class="check">{mark}</span>'

        if it.get("imagesymbol") and it["imagesymbol"] in symbols:
            sym_info = symbols[it["imagesymbol"]]
            tint = html.escape(str(it.get("imagecolor") or "#ffffff"))
            left_html += (
                f'<span class="menu-sym" style="width:16px;height:16px;background:{tint};'
                f'-webkit-mask:url(data:image/png;base64,{sym_info["b64"]}) center/contain no-repeat;'
                f'mask:url(data:image/png;base64,{sym_info["b64"]}) center/contain no-repeat;"></span>'
            )
        elif it.get("image_uri"):
            left_html += f'<img class="icon-img" src="{it["image_uri"]}"/>'
        elif it.get("image"):
            uri = _img_data_uri(str(it["image"]))
            if uri:
                left_html += f'<img class="icon-img" src="{uri}"/>'
        elif it.get("imagecolor"):
            c = html.escape(str(it["imagecolor"]))
            left_html += f'<span class="swatch" style="background:{c}"></span>'

        title_html = _render_title_html(text_val, it.get("textcolor"))
        subtext = it.get("subtext")
        body_html = f'<div class="title">{title_html}</div>'
        if subtext:
            body_html += f'<div class="subtext">{html.escape(str(subtext))}</div>'

        right_parts: list[str] = []
        if it.get("badge"):
            right_parts.append(f'<span class="badge">{html.escape(str(it["badge"]))}</span>')
        if it.get("keyboard"):
            kb = html.escape(str(it["keyboard"]).upper())
            right_parts.append(f'<span class="kbd">⌘{kb}</span>')
        if it.get("submenus"):
            right_parts.append('<span class="chev">›</span>')

        right_html = f'<div class="right">{"".join(right_parts)}</div>' if right_parts else ""
        rows.append(
            f'<div class="{cls}">{left_html}<div class="body">{body_html}</div>{right_html}</div>'
        )

    return "\n".join(rows)


def build_html(
    spec: dict[str, Any],
    symbols: dict[str, dict[str, Any]],
) -> str:
    payload = spec["payload"]
    width = int(spec.get("width", 320))
    open_sub_idx = spec.get("open_submenu_index")

    sym_name = payload.get("imagesymbol", "")
    sym_info = symbols.get(sym_name)
    sym_html = ""
    if sym_info:
        sym_html = (
            f'<img class="bar-sym" width="{sym_info["w"]}" height="{sym_info["h"]}" '
            f'src="data:image/png;base64,{sym_info["b64"]}"/>'
        )
    bar_text = html.escape(str(payload.get("text") or ""))
    bar_text_html = f'<span class="bar-text">{bar_text}</span>' if bar_text else ""

    main_menu_html = _render_menu_items(
        payload.get("menus") or [],
        symbols,
        active_index=open_sub_idx,
        include_footer=True,
    )

    submenu_html = ""
    if open_sub_idx is not None:
        sub_items = (payload.get("menus") or [])[open_sub_idx].get("submenus") or []
        if sub_items:
            submenu_inner = _render_menu_items(sub_items, symbols, include_footer=False)
            submenu_html = f'<div class="menu submenu">{submenu_inner}</div>'

    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8"/>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    background: transparent;
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", sans-serif;
    -webkit-font-smoothing: antialiased;
    color: rgba(255,255,255,0.92);
  }}
  .stage {{
    display: inline-block;
    padding: 0 22px 24px 22px;
    background: radial-gradient(circle at 20% 0%, #27374d 0%, #162231 55%, #0e1621 100%);
    border-radius: 12px;
    overflow: hidden;
  }}
  .menubar {{
    margin: 0 -22px 6px -22px;
    height: 28px;
    padding: 0 22px;
    background: rgba(20, 26, 36, 0.78);
    border-bottom: 1px solid rgba(255,255,255,0.08);
    display: flex;
    align-items: center;
  }}
  .bar-pill {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 22px;
    padding: 0 9px;
    border-radius: 5px;
    background: rgba(255,255,255,0.18);
  }}
  .bar-sym {{
    display: block;
    flex-shrink: 0;
  }}
  .bar-text {{
    font-size: 13px;
    font-weight: 500;
    letter-spacing: -0.01em;
    color: #fff;
    white-space: nowrap;
  }}
  .menus-row {{
    display: flex;
    align-items: flex-start;
    gap: 4px;
  }}
  .menu {{
    width: {width}px;
    padding: 5px;
    border-radius: 10px;
    background: rgba(34, 38, 46, 0.94);
    border: 1px solid rgba(255,255,255,0.16);
    box-shadow: 0 14px 36px rgba(0,0,0,0.52), 0 1px 3px rgba(0,0,0,0.35);
  }}
  .submenu {{
    width: 228px;
    margin-top: 22px;
  }}
  .sec-hdr {{
    padding: 4px 9px 2px 9px;
    font-size: 11px;
    font-weight: 600;
    color: rgba(255,255,255,0.48);
    letter-spacing: 0.01em;
  }}
  .sep {{
    height: 1px;
    margin: 5px 9px;
    background: rgba(255,255,255,0.12);
  }}
  .item {{
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 4px 9px;
    border-radius: 5px;
    min-height: 24px;
  }}
  .item.active {{
    background: #0a84ff;
  }}
  .item.active .subtext {{
    color: rgba(255,255,255,0.82);
  }}
  .item.disabled .title {{
    color: rgba(255,255,255,0.52);
  }}
  .item.disabled .subtext {{
    color: rgba(255,255,255,0.38);
  }}
  .check {{
    width: 12px;
    font-size: 12px;
    font-weight: 600;
    color: rgba(255,255,255,0.92);
    flex-shrink: 0;
  }}
  .menu-sym {{
    display: inline-block;
    flex-shrink: 0;
  }}
  .swatch {{
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid rgba(255,255,255,0.22);
    flex-shrink: 0;
  }}
  .icon-img {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    object-fit: cover;
    flex-shrink: 0;
  }}
  .body {{
    flex: 1;
    min-width: 0;
  }}
  .title {{
    font-size: 13px;
    line-height: 1.28;
    font-weight: 400;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .subtext {{
    font-size: 11px;
    line-height: 1.25;
    color: rgba(255,255,255,0.55);
    margin-top: 1px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .right {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
    margin-left: 6px;
  }}
  .badge {{
    font-size: 11px;
    font-weight: 500;
    line-height: 1;
    padding: 3px 7px;
    border-radius: 999px;
    background: rgba(255,255,255,0.12);
    color: rgba(255,255,255,0.82);
    white-space: nowrap;
  }}
  .kbd {{
    font-size: 12px;
    color: rgba(255,255,255,0.48);
    letter-spacing: 0.04em;
  }}
  .chev {{
    font-size: 15px;
    line-height: 1;
    color: rgba(255,255,255,0.55);
  }}
  .preview-wrap {{
    padding: 5px 7px;
    display: flex;
    justify-content: center;
  }}
  .preview-img {{
    width: 200px;
    height: auto;
    border-radius: 6px;
    border: 1px solid rgba(255,255,255,0.18);
    display: block;
  }}
</style>
</head>
<body>
  <div id="stage" class="stage">
    <div class="menubar">
      <div class="bar-pill">{sym_html}{bar_text_html}</div>
    </div>
    <div class="menus-row">
      <div class="menu">{main_menu_html}</div>
      {submenu_html}
    </div>
  </div>
</body>
</html>
"""


def measure_stage_size(html_path: Path) -> tuple[int, int]:
    """Use headless Chrome --dump-dom or a fixed generous viewport + trim via AppKit."""
    return 900, 900


def crop_png_to_stage(png_path: Path) -> None:
    """Trim uniform transparent border around the rendered stage using AppKit/CoreGraphics via JXA."""
    # Even simpler: we crop by measuring the exact bounding box of `#stage` in JS?
    # Better: use CoreGraphics via a 10-line JXA script to trim pure-white/transparent edges!
    pass


_TRIM_JXA = r"""
ObjC.import("AppKit");
function run(argv) {
  var path = argv[0];
  var img = $.NSImage.alloc.initWithContentsOfFile(path);
  var rep = $.NSBitmapImageRep.imageRepWithData(img.TIFFRepresentation);
  var w = rep.pixelsWide;
  var h = rep.pixelsHigh;
  // Chrome renders transparent body over white when --default-background-color=00000000 is set -> alpha=0!
  var maxX = 0, maxY = 0;
  for (var y = 0; y < h; y++) {
    for (var x = w - 1; x >= maxX; x--) {
      var c = rep.colorAtXY(x, y);
      if (c.alphaComponent > 0.01) {
        if (x > maxX) maxX = x;
        if (y > maxY) maxY = y;
        break;
      }
    }
  }
  var cw = Math.min(w, maxX + 1);
  var ch = Math.min(h, maxY + 1);
  if (cw <= 0 || ch <= 0) return "SKIP";
  var outRep = $.NSBitmapImageRep.alloc.initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(
    null, cw, ch, 8, 4, true, false, $.NSDeviceRGBColorSpace, 0, 0
  );
  $.NSGraphicsContext.saveGraphicsState;
  var ctx = $.NSGraphicsContext.graphicsContextWithBitmapImageRep(outRep);
  $.NSGraphicsContext.setCurrentContext(ctx);
  // Flip Y because NSBitmapImageRep pixel (0,0) is top-left while drawing rect is bottom-left
  rep.drawInRectFromRectOperationFractionRespectFlippedHints(
    $.NSMakeRect(0, 0, cw, ch),
    $.NSMakeRect(0, h - ch, cw, ch),
    $.NSCompositingOperationCopy, 1.0, false, $({})
  );
  $.NSGraphicsContext.restoreGraphicsState;
  var png = outRep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $({}));
  png.writeToFileAtomically(path, true);
  return cw + "x" + ch;
}
"""


def render_all(only: list[str] | None = None) -> None:
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    mocks = build_mock_monitors()
    if only:
        mocks = {k: v for k, v in mocks.items() if k in only}
    all_syms: list[str] = []
    for spec in mocks.values():
        p = spec["payload"]
        if p.get("imagesymbol"):
            all_syms.append(p["imagesymbol"])
        for m in p.get("menus") or []:
            if m.get("imagesymbol"):
                all_syms.append(m["imagesymbol"])
            for s in m.get("submenus") or []:
                if s.get("imagesymbol"):
                    all_syms.append(s["imagesymbol"])
    symbols = export_sf_symbols(all_syms)

    with tempfile.TemporaryDirectory(prefix="genmox-shots-") as tmpdir:
        tmp = Path(tmpdir)
        for name, spec in mocks.items():
            html_file = tmp / f"{name}.html"
            out_png = SCREENSHOTS_DIR / f"{name}.png"
            html_file.write_text(build_html(spec, symbols), encoding="utf-8")

            # Generous viewport height; we trim transparent margin right after.
            win_w = int(spec.get("width", 320)) + (240 if spec.get("open_submenu_index") is not None else 0) + 60
            win_h = 720
            subprocess.run(
                [
                    CHROME_BIN,
                    "--headless=new",
                    "--disable-gpu",
                    "--hide-scrollbars",
                    "--force-device-scale-factor=2",
                    "--default-background-color=00000000",
                    f"--window-size={win_w},{win_h}",
                    f"--screenshot={out_png}",
                    html_file.as_uri(),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            dims = subprocess.check_output(
                ["/usr/bin/osascript", "-l", "JavaScript", "-e", _TRIM_JXA, str(out_png)],
                text=True,
            ).strip()
            print(f"Rendered {out_png.name:24s} ({dims})")


if __name__ == "__main__":
    render_all(sys.argv[1:] or None)
