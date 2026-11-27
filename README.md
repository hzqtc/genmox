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

## Screenshots

### Now Playing Monitor

![](https://raw.github.com/hzqtc/genmox/master/screenshots/nowplaying-monitor.png)

### System Information Monitor

![](https://raw.github.com/hzqtc/genmox/master/screenshots/sysinfo-monitor.png)

### World Clock

![](https://raw.github.com/hzqtc/genmox/master/screenshots/world-clock.png)

## Contribute

Patches and monitor scripts are welcome.
