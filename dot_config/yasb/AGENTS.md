# AGENTS.md — yasb bar ("Mocha Islands"): shape, icons, popups, sizing

Scoped to `dot_config/yasb/` (komorebi/whkd: `dot_config/komorebi/AGENTS.md`). `config.yaml.tmpl`
holds widgets and icon codepoints, `styles.css.tmpl` the look, `assets/` the taskbar mark PNGs.
yasb 2.0.8; `yasbc reload` after a structural change (CSS hot-reloads). The previous Nerd-Font
"glass" bar lives in git history before this rework — don't restore its rules from memory.

## Shape & colour
- `style: "adaptive"`: three islands (left / centre / right) hanging off a 3px rail. Shape is
  `-qproperty-*` on `.yasb-bar.adaptive` (leading dash; set a property back to its default
  instead of deleting it — Qt keeps a deleted qproperty until restart). No DWM blur: it would
  blur the transparent gaps too.
- `style_adaptive_exclude` splits an island only if the excluded widget is wider than
  2 x `grouppadding` — narrower gaps are merged back.
- Radii: island/edge 8 = the window corner (Windhawk "Custom Window Corner Radius" radius 8)
  = the inner edge of komorebi's Rounded border, which komorebi hardcodes as `8 + width/2`
  (`border.rs`). Small tier 4 = hover pills, popups `round_corners_type: "small"`, Windhawk
  `smallRadius`.
- Palette Catppuccin Mocha. Accent is FIXED `#89b4fa`, the same hex as komorebi's
  `border_colours.single` — change both together. (yasb `system_colors` reads AccentPalette,
  Windhawk's accent mod reads AccentColorMenu: they never match, so no live accent.)
- **Alpha as `rgba()`, NEVER 8-digit hex** — Qt reads `#RRGGBBAA` alpha-first (hook-enforced).
- Verify CSS with yasb's own `CSSProcessor(path).process()` (`library.zip` on `sys.path`, Python
  **3.14** — `mise.toml` in the themes dir pins it); an unresolved `var()` is dropped silently.
  Measure rendered pixels on a real screenshot.

## Fonts & icons
- Text: `Segoe UI Variable`, then `Noto Sans JP` (Japanese), then `Segoe UI`.
- Icons: **Segoe Fluent Icons** (native set). Nerd Font only where Segoe has no glyph: komorebi
  layouts, notification-menu buttons, whkd special keys, Claude's asterisk (`U+F06C4`) — via
  `--icons-font-fallback: "JetBrainsMono Nerd Font Mono"` (scoop `JetBrainsMono-NF-Mono`, the
  bootstrap's one font set, shared with the terminal). Mono = each glyph fits one cell, so nothing clips.
- Qt matches the FULL family name only: the short `JetBrainsMono NFM` / `NFP` / `NF` silently
  become Tahoma. The wiki CSS says `"JetBrainsMono NFP"` — always map it to the variable. Check
  with yasb's bundled PyQt6 (`QFontInfo(QFont(name)).family()`, from a Python of the same minor
  version); a new Qt process sees a font scoop just installed, a running yasb only after `yasbc reload`.
- Segoe has no weather set: open_meteo uses sun `E706` / moon `E708` / cloud `E753` / bolt `E945`.
  Its icon keys are `sunnyDay clearNight cloudyDay/Night rainyDay/Night drizzleDay/Night
  snowyDay/Night foggyDay/Night thunderstormDay/Night default` (extra keys fail validation).
- Layout icons: one solid Material set (`F056E F0576 F056A F0570 F0569 F056B F0575 F056C F0574`,
  tiling `F0640`, monocle/max `F0764`, float `F0136`, pause `F03E5`); the menu's icon column has a
  fixed width so labels align.
- One Mocha colour per widget icon; all labels share `--text`. Secondary readouts colour icon AND
  value (server green, cpu sapphire, ram maroon, disk peach); wifi/volume colour the icon only.
- Before picking a codepoint, render candidates (Qt for Nerd glyphs; GDI+ can't draw them).

## Popups
- Popup CSS = the yasb wiki "Example Style" blocks VERBATIM (popup selectors only), appended after
  the bar rules, then a short "Customisations" block for what the wiki gets wrong here (font
  names, Segoe glyphs drawn with a Nerd font, ClearType fringes on dark-on-white buttons).
- Exceptions rewritten in the control-center language (`rgba(32,32,32,.6)`, 16px gutters,
  hairline dividers, `#47AFF5` active): `.media-menu`, and the clauth popup (a WPF window,
  `scripts/clauth-menu.ps1`, drawn in the same language: acrylic, Segoe UI, segmented tabs).
- Wiki source: `git clone https://github.com/amnweb/yasb.wiki.git`, `widgets/(Widget)-*.md`.

## Taskbar
- Status mark per app = bottom-centred `background-image` PNG (`assets/taskbar-*.png`: 6x3 dot
  running, 12x3 accent pill focused/hovered, 12x3 red flashing); a border always spans the whole
  button. Pinned-not-running = no mark. Redraw the PNGs if the accent changes.
- Size the button for EVERY state (`.app-container`, `.running`, `.grouped`, `.foreground`) — the
  base `.foreground { padding: 0 16px }` otherwise widens it — and reset `background-color` on
  `:hover`. `.taskbar-widget` drops the generic `.widget` margin, or 20px icons lose their bottom.

## Size & alignment (measure ink, never trust `font-size`)
- Bar 42px, rail 3 → island rows 0..41, centre 20.5. Measured: home 20, layout 20.5, ws dots 20.5,
  app icon 20, title text 20.5. Odd ink can only reach x.0 — 0.5px is the floor.
- Vertical padding moves ink by HALF the value (active-window icon: `padding-top: 2px` = +1px).
- A glyph in `<span class='icon'>` takes `.icon`'s size/colour, not `.label`'s. Some widgets
  (cpu/memory/wifi) strip the space after a span — put gaps in CSS padding, not in the label.
- A clock label takes ONE strftime placeholder; a second `{...}` renders literally.

## Widget gotchas
- Notifications: left = yasb menu (DND toggle + clear-all live in its header; no DND callback
  exists), right = Windows Notification Center. Its `default` icon (`EA8F`) is reused in the empty
  menu, which the wiki CSS draws with a Nerd font — overridden to Segoe.
- Taskbar `monitor_exclusive: true`: each bar lists only the windows on its own monitor.
- `agents_usage` ("Agents Usage", custom widget, primary bar) replaces yasb's `claude_usage`, which
  sees only the signed-in account and polls a rate-limited endpoint. `scripts/clauth-status.ps1`
  reads `clauth status --json` (clauth's cached usage: no fetch, no quota), keeps a copy in
  `~/.local/state/clauth-widget/` and prints `label` (the active Claude account's 5h use + reset;
  `∞` with no limit), `label_alt` (7d) and `tooltip` (an HTML table, one row per account, a green
  dot for the active one: Qt draws a tooltip that starts with a tag as rich text). No clauth or an
  error = no output, and `hide_empty` hides the widget. Right = 5h/7d, middle = nothing, left = the
  popup `scripts/clauth-menu.ps1` (a WPF window: one tab per account, Catppuccin Mocha). clauth has
  no token totals by day or week, so the popup shows none.
- An `exec` callback runs through cmd.exe and flashes a console, so the left click is `exec_custom`:
  it reruns the status script with no window, and the script tells a click from the 60 s timer by
  the beat (runs 57 s apart or a yasb under 15 s old = timer; keep the interval in step).
- The popup stays resident and hidden (one per session, mutex `Local\AgentsUsageMenu`), so a click
  shows it at once: a timer run starts it (`Start-Process -WindowStyle Hidden`) when it is not
  running, a click sets the event `Local\AgentsUsageToggle`, which shows or hides it (the bar never
  takes the focus, so the popup does not see that click). It opens on the status script's copy and
  redraws from a background `clauth status --json`. A newer script on disk takes over at the next
  click; the first show of a fresh process takes about a second.
- A custom widget's `run_cmd` is split on spaces and each piece passed as it is (quotes stay in the
  argument), so it holds no quoted path: `pwsh ... -Command & $HOME/...` lets pwsh expand the home.
- `server_monitor` hosts = the box's prompted string `server_monitor_sites` (`Name=host, ...`), which
  REPLACES `.chezmoidata.yaml` `serverMonitor` (name -> host); empty = those defaults.
- Grouper starts collapsed; `exclude_widgets: []` hides every child until the chevron is clicked.

## Restart traps
- Changing a label's STRUCTURE (adding/removing a span) needs a reload.
- Frozen volume readout = yasb COM-callback bug, not config: `yasbc stop` + `start` (`yasbr` in
  `profile.ps1`); `yasbc reload` does not fix it.
- Clicking a popup right after a reload often does nothing — the bar is still being rebuilt.
