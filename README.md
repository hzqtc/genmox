# GenMoX

GenMoX is a general menu bar monitor for macOS. Instead of running separate menu bar apps for each widget, GenMoX runs configurable scripts on a schedule and renders their JSON output directly in the macOS menu bar.

## Build & Install

```bash
make -C src install
```

This builds `genmox` and installs it to `~/.local/bin/genmox`.

## Configuration

By default, GenMoX reads `~/.config/genmox.json`. You can also pass a custom path with `-f` / `--config-file`:

```bash
genmox -f /path/to/genmox.json
```

The configuration file is a JSON array of monitor definitions (see [sample-genmox.json](sample-genmox.json)):

```json
[
  {
    "name": "World clock",
    "command": "/path/to/monitors/world-clock/world-clock.sh",
    "args": ["Asia/Shanghai", "America/New_York", "Europe/Zurich"],
    "interval": 30,
    "pause_when_open": false
  }
]
```

To launch GenMoX on login, edit the binary path in [hzqtc.genmox.plist](hzqtc.genmox.plist) and copy it to `~/Library/LaunchAgents/`.

## Monitor Output Format

Each monitor script can be written in any language as long as it prints a JSON object to stdout:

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
    {
      "text": "Section",
      "sectionheader": true
    },
    {
      "text": "Status Item",
      "subtext": "Secondary line",
      "badge": "Online",
      "textcolor": "#FFFFFF",
      "imagecolor": "#66CC99",
      "checked": true
    },
    {
      "text": "-"
    },
    {
      "text": "Run Action",
      "click": "/bin/sleep 5",
      "keyboard": "s",
      "refresh": true
    },
    {
      "text": "Nested",
      "submenus": [
        {
          "text": "Submenu Action",
          "click": ["/usr/bin/open", "https://example.com"]
        }
      ]
    }
  ]
}
```

- `text`: Menu bar title (use `""` for icon-only monitors).
- `imagesymbol`: macOS SF Symbol name (rendered as a template image). Takes precedence over `image`.
- `click`, `menuopen`, `menuclose`: Command string (quote-aware) or array of `[executable, arg1, ...]`. Omitting `click` renders a disabled/informational item.
- `refresh`: When `true`, immediately re-runs the monitor after the `click` command finishes.
- `text: "-"`: Renders a menu separator. `sectionheader: true` renders a section header.

For working examples, see the `monitors/` directory.

## Shipping Monitor Setup

The shipping monitor ([monitors/shipping/shipping-status.sh](monitors/shipping/shipping-status.sh)) combines [Ship24](https://www.ship24.com/) (Per-Shipment Free Plan: UPS, USPS, FedEx, OnTrac, DHL) with a lightweight Cloudflare Worker ([backends/shipping-tracker](backends/shipping-tracker)) for automated Gmail ingestion and Amazon order milestone tracking:

1. **Deploy the Worker** — follow [backends/shipping-tracker/README.md](backends/shipping-tracker/README.md) to create the `AMAZON_ORDERS` KV namespace, set `SHIP24_API_KEY` and `API_TOKEN` secrets, and deploy with `wrangler`.
2. **Set up Gmail Apps Script** — paste [backends/shipping-tracker/scripts/gmail-bridge.gs](backends/shipping-tracker/scripts/gmail-bridge.gs) into [script.google.com](https://script.google.com), configure `WORKER_URL` and `API_TOKEN` in Script Properties, and add a 5-minute trigger with a Gmail filter applying the `Shipping Inbox` label.
3. **Configure the monitor** — create `monitors/shipping/.env` (gitignored):
   ```bash
   SHIP24_API_KEY="..."
   WORKER_URL="https://shipping-tracker.<your-subdomain>.workers.dev"
   API_TOKEN="..."
   ```
   Then add the `Shipping status` entry from [sample-genmox.json](sample-genmox.json) to `~/.config/genmox.json` and restart GenMoX (`launchctl kickstart -k gui/$(id -u)/hzqtc.genmox`).

## Bambu Lab Printer Monitor Setup

The Bambu Lab monitor ([monitors/bambu-printer/main.py](monitors/bambu-printer/main.py)) connects to your printer over local LAN MQTTS (port `8883`) to show live print progress, layer count, ETA, nozzle/bed/chamber temperatures, AMS filaments, and macOS finish/pause/failure notifications:

1. On your printer screen, go to **Settings → LAN Only Mode** (or **WLAN**) for the **Access Code**, and **Settings → Device** for the **Serial Number**.
2. Create `monitors/bambu-printer/.env` (gitignored) — the printer's LAN IP and name are auto-discovered via SSDP (UDP `2021`) and refreshed automatically if DHCP reassigns the IP:
   ```bash
   BAMBU_SERIAL="01P00A123456789"
   BAMBU_ACCESS_CODE="12345678"
   ```
3. Add the `Bambu printer` entry from [sample-genmox.json](sample-genmox.json) to `~/.config/genmox.json` (recommended `interval: 15`).

## Screenshots

### Now Playing Monitor

![](https://raw.github.com/hzqtc/genmox/master/screenshots/nowplaying-monitor.png)

### System Information Monitor

![](https://raw.github.com/hzqtc/genmox/master/screenshots/sysinfo-monitor.png)

### World Clock

![](https://raw.github.com/hzqtc/genmox/master/screenshots/world-clock.png)

## Contribute

Patches and monitor scripts are welcome.
