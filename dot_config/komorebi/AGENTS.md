# AGENTS.md — Windows tiling WM (komorebi + whkd)

Scoped to `dot_config/{komorebi,whkd}` (`tiling` profile). yasb: `dot_config/yasb/AGENTS.md`; the
whkd↔skhd keymap pairing rule is in the root `AGENTS.md`. The "why" behind each rule is in its
commit (`git log -S`).

## Install & autostart
- scoop (extras bucket) installs `komorebi whkd yasb`; configs apply only on Windows + `tiling`.
- `KOMOREBI_CONFIG_HOME` / `WHKD_CONFIG_HOME` / `YASB_CONFIG_HOME` → `~/.config/<tool>`, persisted
  at User scope (the apps start outside any shell profile).
- **komorebi autostart = `komorebic enable-autostart --whkd -c <komorebi.json>`** — a shell:startup
  `komorebi.lnk` running `komorebic-no-console.exe start` (no console → no flash at login; verified
  after a reboot, 2026-10-05). It works because scoop's shims are on the User PATH (`komorebic start`
  does `Start-Process komorebi.exe`); the July 2026 logon task + `autostart.ps1` launcher (both removed) predate
  that. The bootstrap unregisters the old `komorebi` task so the two can't race.
  - **Logon entries point at scoop's shims**, never `apps\<app>\<version>`: `enable-autostart` of both
    komorebic and yasbc writes the versioned exe, which keeps starting after an update. The bootstrap
    retargets `komorebi.lnk` and writes yasb's `YASB` Run value itself.
  - **NEVER wrap a logon launcher in `conhost.exe --headless`** — it fails at LOGON with
    `0x80070003` while working on demand. Applies to EVERY logon task (agentmemory, clauth-daemon, git-orphans,
    the ssh_server profile's hc-server / autologon-lock): they run PowerShell `-WindowStyle Hidden` (a brief
    console flash at logon): pwsh, but WinPS 5.1 by its System32 path for clauth-daemon and git-orphans
    (root `AGENTS.md`).
    agentmemory goes one step further: `pythonw` spawns its pwsh with
    `CREATE_NO_WINDOW`, so no flash at all. No VBScript/mshta launcher.
- **Restart = `komorebic stop --whkd; Wait-Process …; komorebic-no-console start --whkd` in its OWN
  `powershell.exe` process** (whkd `alt+ctrl+o`, yasb `reload_command`) (whkd `alt+ctrl+o`, yasb
  `reload_command`). Never chain `komorebic stop --whkd; komorebic start` inside whkd: `stop --whkd`
  kills whkd and its shell, so `start` never runs.
- `display_index_preferences` keys monitors by **`serial_number_id`** (`komorebic
  monitor-information`), not `device_id`: the device_id changes whenever Windows re-enumerates the
  monitor (e.g. after it is removed in Device Manager), silently dropping the workspace config.
- Removed/absent monitor devnodes (`Get-PnpDevice -Class Monitor` all `Present=False`) → komorebi
  sees one `DISPLAY1`/`UNKNOWN` monitor and yasb (bound to screen names) shows no bar. Fix:
  elevated `pnputil /scan-devices`, then restart komorebi + `yasbc stop`/`start`.
- yasb autostarts via its own installer; `config.yaml.tmpl` builds user paths from
  `{{ .chezmoi.homeDir | replace "/" "\\" }}` — never hardcode the username.

## Rules (`komorebi.json`)
- **Chromium extension popups are titled `_crx_<id>`**, owned by the browser exe. One rule —
  `floating_applications` / `Title` / `StartsWith` / `_crx_` — covers every extension; a rule on
  the extension's name never matches.
- **AutoCAD and Revit float whole, main window included** (`floating_applications` by `Exe`:
  `acad.exe`, `Revit.exe`): their tests size the main window, and a tile overrides that size. No
  `float_rule_placement` is set, so komorebi leaves a floated window's size alone. Revit's main window
  is shown before it gets its title, so `Revit.exe` stays in `object_name_change_applications`.
- **Gopeed's main window floats, its popups are ignored** (`ignore_rules`: `gopeed.exe` AND class
  `FLUTTER_MULTI_WINDOW_WIN32_WINDOW`, which any Flutter multi-window app has). A popup makes itself
  topmost for a moment as it opens; floated, it got a komorebi border that stayed topmost above it and
  took every click until the focus changed. An ignored window gets no border.
- **`manage_rules` force-tile what komorebi skips**: Zalo, and aeri (`aeri.exe`, class
  `Window Class`), whose main window was never managed.
- Get real identifiers from `%TEMP%\komorebi_plaintext.log*` (`hwnd`, `title`, `exe`, `class`).
  FLOATED windows are logged, IGNORED ones are not — never delete an `ignore_rules` entry on log
  silence.
- **No "skip fullscreen" switch exists** — games go in `ignore_rules` by `Exe`. UE games: add both
  `<Name>-Win64-Shipping.exe` and the launcher exe (separate windows).
- `alt + ctrl + g` (`komorebic toggle-pause`) covers any game with no config edit.
- **Empty gap after a minimize / close-to-tray = a ghost tile**: komorebi missed the event and
  keeps the window. `retile` and a restart don't drop it (a restart re-adopts minimized windows);
  whkd `alt + ctrl + r` runs `fix-gaps.ps1`, which re-shows + re-minimizes each minimized/hidden
  tile on the focused workspaces so komorebi sees a real event, then retiles. An app that closes
  to the tray and isn't in `applications.json` as `tray_and_multi_window` goes in
  `tray_and_multi_window_applications` (Zalo) — otherwise its Hide event never drops the tile.
- **Monitor binds go through `monitor.ps1 left|right [-Move]`** (picks the neighbour by screen
  position), never `cycle-monitor` / `cycle-move-to-monitor`: those follow monitor INDEX order
  (Windows' enumeration, not left-to-right) and wrap, so with 3+ screens "previous" isn't "left".
  Don't pin the order with `display_index_preferences` (machine-specific serials, dropped).
  Not alt+\` for a WM bind: the Japanese IME takes it before whkd. `monitor.ps1 test` = self-check.
- **`applications.json` is NOT tracked**: bootstrap part 1 runs `komorebic
  fetch-app-specific-configuration` (`fetch-asc` by hand to refresh). Own rules go in
  `komorebi.json` — the next fetch overwrites `applications.json`. Grep it before adding a rule.
