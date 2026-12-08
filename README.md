# GenMoX

GenMoX is a lightweight, scriptable menu bar monitor for macOS. Instead of running a separate menu bar app for every widget, GenMoX runs configurable scripts on a schedule and renders their JSON output natively in the macOS menu bar with SF Symbols, subtitles, badges, color swatches, thumbnails, inline image previews, and submenus.

## Built-in Monitors

<table>
  <tr>
    <td width="50%" valign="top">
      <strong><a href="monitors/clipboard/main.py">Clipboard</a></strong><br/>
      Multi-section clipboard history (images with inline preview, colors, dates &amp; times, contacts, package tracking, URLs, paths, text).<br/><br/>
      <img src="screenshots/clipboard.png" alt="Clipboard monitor"/>
    </td>
    <td width="50%" valign="top">
      <strong><a href="monitors/bambu-printer/main.py">Bambu Lab Printer</a></strong><br/>
      Live LAN MQTTS print progress, layers, ETA, temperatures, AMS filaments, LAN auto-discovery, and status notifications.<br/><br/>
      <img src="screenshots/bambu-printer.png" alt="Bambu Lab printer monitor"/>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong><a href="monitors/shipping/shipping-status.sh">Shipping Status</a></strong><br/>
      Unified UPS, FedEx, USPS, OnTrac, DHL, and Amazon package tracking with Ship24 + Cloudflare Worker dashboard &amp; alerts.<br/><br/>
      <img src="screenshots/shipping.png" alt="Shipping status monitor"/>
    </td>
    <td width="50%" valign="top">
      <strong><a href="monitors/git-repo/repo-status.sh">Git Repos</a></strong><br/>
      Parallel uncommitted diff stats, ahead/behind counts, language badges, and cached GitHub submenus (CI status, latest release, stars/forks, open PRs &amp; issues).<br/><br/>
      <img src="screenshots/git-repo.png" alt="Git repos monitor"/>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong><a href="monitors/stock-price/main.py">Stock Prices</a></strong><br/>
      Finnhub quotes with company logos, exchange badges, intraday O/H/L stats, and color-coded daily gain/loss.<br/><br/>
      <img src="screenshots/stock-price.png" alt="Stock prices monitor"/>
    </td>
    <td width="50%" valign="top">
      <strong><a href="monitors/brew-status/brew-status.sh">Homebrew Status</a></strong><br/>
      Outdated Homebrew formulae &amp; casks with version diffs, one-click upgrade/cleanup, and update notifications.<br/><br/>
      <img src="screenshots/brew-status.png" alt="Homebrew status monitor"/>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong><a href="monitors/tailscale/tailscale-status.sh">Tailscale</a></strong><br/>
      Tailnet connection status, exit node indicator, online/offline peer list, and one-click IP/hostname copy.<br/><br/>
      <img src="screenshots/tailscale.png" alt="Tailscale monitor"/>
    </td>
    <td width="50%" valign="top">
      <strong><a href="monitors/chinese-calendar/main.py">Chinese Calendar</a></strong><br/>
      Lunar date, heavenly stems &amp; earthly branches, dynamic SF Symbol moon phase, traditional shichen, solar terms, and festivals.<br/><br/>
      <img src="screenshots/chinese-calendar.png" alt="Chinese calendar monitor"/>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong><a href="monitors/now-playing/mpd-monitor.sh">Now Playing (MPD)</a></strong><br/>
      Current track &amp; progress, playlist switcher, transport shortcuts, seek, repeat/single toggles, and library browser.<br/><br/>
      <img src="screenshots/now-playing.png" alt="Now playing monitor"/>
    </td>
    <td width="50%" valign="top">
      <strong><a href="monitors/world-clock/main.py">World Clock</a></strong><br/>
      Compact menu bar clock with morning/day/evening/night SF Symbol icons, local-relative offsets, live Open-Meteo weather, AQI &amp; sunrise/sunset, DST alerts, and copy/overlap submenus.<br/><br/>
      <img src="screenshots/world-clock.png" alt="World clock monitor"/>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong><a href="monitors/sysinfo/main.py">System Vitals</a></strong><br/>
      Quiet icon-only monitor (alerts when CPU/RAM/disk spikes) with load, memory/swap, disk, battery, network throughput, and top CPU/memory processes.<br/><br/>
      <img src="screenshots/sysinfo.png" alt="System vitals monitor"/>
    </td>
    <td width="50%" valign="top"></td>
  </tr>
</table>

## Build & Install

```bash
make -C src install
```

This compiles `genmox` (Objective-C / Cocoa, zero external dependencies) and installs it to `~/.local/bin/genmox`.

To start GenMoX automatically at login, update the binary path in [hzqtc.genmox.plist](hzqtc.genmox.plist), copy it to `~/Library/LaunchAgents/`, and load it:

```bash
cp hzqtc.genmox.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/hzqtc.genmox.plist
```

## Configuration

By default, GenMoX reads `~/.config/genmox.json`. Pass `-f` / `--config-file` to use another path:

```bash
genmox -f /path/to/genmox.json
```

The config file is a JSON array of monitor definitions (see [sample-genmox.json](sample-genmox.json)):

```json
[
  {
    "name": "World clock",
    "command": "/opt/homebrew/bin/python3",
    "args": ["/path/to/monitors/world-clock/main.py", "Asia/Shanghai", "America/New_York", "Europe/Zurich"],
    "interval": 30,
    "pause_when_open": false
  }
]
```

- `interval`: Polling interval in seconds.
- `pause_when_open`: When `true`, skips scheduled refreshes while the dropdown menu is open (recommended for fast-polling monitors like `clipboard` and `now-playing`).

## Monitor Output Format

Any executable script (Bash, Python, Go, etc.) can be a GenMoX monitor as long as it prints a JSON object to stdout:

```json
{
  "text": "Status Text",
  "textcolor": "#66CC99",
  "imagesymbol": "network",
  "image": "/path/to/icon.png",
  "tooltip": "Hover tooltip",
  "menuopen": "/path/to/on-open.sh",
  "menuclose": "/path/to/on-close.sh",
  "menus": [
    { "text": "Section", "sectionheader": true },
    {
      "text": [
        { "text": "AAPL  $242.85  " },
        { "text": "▲ +1.42%", "color": "#66CC99" }
      ],
      "subtext": "Secondary line",
      "badge": "NASDAQ",
      "image": "/path/to/logo.png",
      "checked": true
    },
    { "text": "-" },
    {
      "text": "Copy Value",
      "imagecolor": "#FF9E6D",
      "copy": "#FF9E6D",
      "tooltip": "Full text on hover"
    },
    {
      "text": "Run Action",
      "click": ["/bin/sleep", "1"],
      "keyboard": "a",
      "refresh": true
    },
    {
      "text": "Nested",
      "submenus": [
        { "imagepreview": "/path/to/preview.png" },
        { "text": "-" },
        { "text": "Open", "click": ["/usr/bin/open", "https://example.com"] }
      ]
    }
  ]
}
```

### Top-level fields
- `text` / `textcolor`: Menu bar title (use `""` for icon-only monitors) and optional hex color.
- `imagesymbol` / `image`: macOS SF Symbol name (template image, takes precedence) or local image path.
- `tooltip`: Menu bar button hover tooltip.
- `menuopen` / `menuclose`: Command string or `[executable, arg1, ...]` run when the menu opens or closes.
- `menus`: Array of menu items. GenMoX automatically appends `Refresh ⌘R` and `Quit ⌘Q`.

### Menu item fields
- `text`: Plain string, `"-"` for a separator, or an array of `{ "text": "...", "color": "#RRGGBB" }` spans.
- `textcolor`, `subtext`, `badge`, `tooltip`, `checked`, `sectionheader`: Native macOS `NSMenuItem` styling.
- `imagesymbol`: macOS SF Symbol name rendered on the menu item (optionally tinted when paired with `imagecolor`).
- `image`: Path to a local image rendered as a 16×16 rounded thumbnail.
- `imagecolor`: Hex color (`#RRGGBB` / `#RRGGBBAA`) rendered as a 16×16 rounded swatch with an adaptive border.
- `imagepreview`: Path to a local image rendered as a large (up to 240×160 pt) rounded preview view inside a submenu.
- `copy`: Copies the string directly to the macOS pasteboard on click.
- `click`: Command string (quote-aware) or `[executable, arg1, ...]` run asynchronously on click. Items without `click`, `copy`, or `submenus` render as non-interactive informational rows.
- `keyboard`: Single-character `⌘` shortcut.
- `refresh`: When `true`, immediately re-runs the monitor after the action completes.
- `submenus`: Nested array of menu items.

## Monitor Setup Notes

Most monitors work out of the box once added to `~/.config/genmox.json`. Monitors requiring credentials or extra setup:

### Shipping Status ([monitors/shipping](monitors/shipping))
Combines [Ship24](https://www.ship24.com/) (UPS, USPS, FedEx, OnTrac, DHL) with a Cloudflare Worker ([backends/shipping-tracker](backends/shipping-tracker)) for automated Gmail ingestion, Amazon order tracking, and a web dashboard:

1. **Deploy the Worker** — follow [backends/shipping-tracker/README.md](backends/shipping-tracker/README.md) to create the `AMAZON_ORDERS` KV namespace, set `SHIP24_API_KEY` and `API_TOKEN` secrets, and deploy with `wrangler`.
2. **Set up Gmail Apps Script** — paste [backends/shipping-tracker/scripts/gmail-bridge.gs](backends/shipping-tracker/scripts/gmail-bridge.gs) into [script.google.com](https://script.google.com), set `WORKER_URL` and `API_TOKEN` in Script Properties, and add a 5-minute trigger with a Gmail filter applying the `Shipping Inbox` label.
3. **Configure the monitor** — create `monitors/shipping/.env` (gitignored):
   ```bash
   WORKER_URL="https://shipping-tracker.<your-subdomain>.workers.dev"
   API_TOKEN="..."
   ```

### Bambu Lab Printer ([monitors/bambu-printer](monitors/bambu-printer))
Connects over local LAN MQTTS (port `8883`) and auto-discovers the printer's LAN IP via TCP `8883` + TLS certificate serial matching:

1. On your printer screen, note the **Access Code** (**Settings → LAN Only Mode** / **WLAN**) and **Serial Number** (**Settings → Device**).
2. Create `monitors/bambu-printer/.env` (gitignored):
   ```bash
   BAMBU_SERIAL="01P00A123456789"
   BAMBU_ACCESS_CODE="12345678"
   ```
   Optionally set `BAMBU_IP` and `BAMBU_NAME` to pin the IP or display name.

### Stock Prices ([monitors/stock-price](monitors/stock-price))
Save a free [Finnhub](https://finnhub.io/) API key to `monitors/stock-price/.finnhub-key` (gitignored) and pass ticker symbols as `args` in `~/.config/genmox.json`.

### Regenerating Screenshots
Mock dark-mode 2× Retina screenshots in [screenshots/](screenshots/) are generated from mock monitor payloads using real macOS SF Symbols and headless Chrome:

```bash
python3 scripts/render-screenshots.py
```

## Contribute

Patches and monitor scripts are welcome.
