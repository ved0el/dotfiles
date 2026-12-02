# yasb custom widget `agents_usage` (config.yaml): the usage of the accounts clauth manages.
# Reads `clauth status --json` (clauth's cached usage: no fetch, no quota), keeps a copy for the
# popup (clauth-menu.ps1 opens on it at once) and prints one JSON object for the widget:
#   label     = the active Claude account's 5-hour use and reset, `46% (1h 7m)`; `∞` with no limit
#   label_alt = the same for the 7-day window
#   tooltip   = a table, one row per account: a green dot for the active one, then name,
#               5h use and reset, 7d use and reset (Qt draws a tooltip that starts with a tag as HTML)
# Prints nothing when clauth is missing or fails: the widget's `hide_empty` then hides it.
#
# The widget's left click is `exec_custom`, which runs THIS script (yasb starts it with no console
# window, where an `exec` callback goes through cmd.exe and flashes one). A run that does not keep
# the timer's beat is that click, and opens the popup. The timer's beat: runs 60 s apart (the
# widget's run_interval); a gap of 57 s or more, or a yasb that started in the last 15 s, is a
# timer run (a click within 3 s before a timer run is lost: click again). The popup itself stays
# resident (clauth-menu.ps1): a timer run starts it hidden when it is not running, and a click only
# sets its named event, so it shows at once.
$start = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
$ErrorActionPreference = 'Stop'
try {
    $dir = Join-Path $HOME '.local/state/clauth-widget'
    [void][IO.Directory]::CreateDirectory($dir)

    $beat = Join-Path $dir 'last-timer-run'
    $last = 0L
    if (Test-Path -LiteralPath $beat) { [void][long]::TryParse((Get-Content -LiteralPath $beat -Raw), [ref]$last) }
    $parent = (Get-Process -Id $PID).Parent
    $fresh = $parent -and ((Get-Date) - $parent.StartTime).TotalSeconds -lt 15
    $menu = Join-Path $PSScriptRoot 'clauth-menu.ps1'
    $resident = $null
    $running = [Threading.Mutex]::TryOpenExisting('Local\AgentsUsageMenu', [ref]$resident)
    if ($resident) { $resident.Dispose() }
    function Start-Menu([switch]$ShowNow) {
        # ShellExecute with a hidden window: no console shows, and the popup outlives this run.
        Start-Process -FilePath (Get-Process -Id $PID).Path -WindowStyle Hidden -ArgumentList (@(
                '-NoLogo', '-NoProfile', '-NonInteractive', '-File', $menu) + $(if ($ShowNow) { '-ShowNow' }))
    }
    if ($fresh -or ($start - $last) -ge 57000) {
        [IO.File]::WriteAllText($beat, "$start")
        if (-not $running) { Start-Menu }
    } elseif ($running) {
        # A click: the resident popup shows or hides itself.
        $ev = $null
        if ([Threading.EventWaitHandle]::TryOpenExisting('Local\AgentsUsageToggle', [ref]$ev)) { [void]$ev.Set(); $ev.Dispose() }
    } else {
        Start-Menu -ShowNow
    }

    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    $raw = (& clauth status --json 2>$null) -join "`n"
    if ($LASTEXITCODE -ne 0 -or -not $raw) { exit 0 }
    $st = $raw | ConvertFrom-Json -DateKind String

    # Cache for the popup, replaced in one step so it never reads half a file.
    [IO.File]::WriteAllText("$dir/status.json.tmp", $raw)
    [IO.File]::Move("$dir/status.json.tmp", "$dir/status.json", $true)

    function Format-Reset([string]$iso) {
        if (-not $iso) { return '' }
        $t = [DateTimeOffset]::Parse($iso, [Globalization.CultureInfo]::InvariantCulture).LocalDateTime
        $left = $t - (Get-Date)
        if ($left.TotalMinutes -lt 1) { return 'now' }
        if ($left.TotalDays -lt 1) {
            if ($left.Hours -gt 0) { return '{0}h {1}m' -f $left.Hours, $left.Minutes }
            return '{0}m' -f $left.Minutes
        }
        $t.ToString('ddd h:mm tt', [Globalization.CultureInfo]::InvariantCulture)
    }
    function Format-Window($p, $label) {
        $w = @($p.windows | Where-Object { $_.label -eq $label })[0]
        if ($null -eq $w -or $null -eq $w.utilization_pct) { return [string][char]0x221E }   # ∞
        $r = Format-Reset $w.resets_at
        ('{0:0}%' -f [double]$w.utilization_pct) + $(if ($r) { " ($r)" })
    }

    $profiles = @($st.profiles)
    $claude = @($profiles | Where-Object { $_.harness -eq 'claude' })
    $p = @($claude | Where-Object { $_.active })[0]
    if (-not $p) { $p = $claude[0] }
    if (-not $p) { exit 0 }

    # The tooltip as an HTML table so the columns line up; the active account gets a green dot.
    function Get-Cell($q, $label) {
        $w = @($q.windows | Where-Object { $_.label -eq $label })[0]
        if ($null -eq $w -or $null -eq $w.utilization_pct) { return @([string][char]0x221E, '') }
        @(('{0:0}%' -f [double]$w.utilization_pct), (Format-Reset $w.resets_at))
    }
    $enc = { param($s) [Net.WebUtility]::HtmlEncode([string]$s) }
    $rows = foreach ($q in $profiles) {
        $isActive = $q.active -and $q.harness -eq 'claude'
        $check = if ($isActive) { "<span style='color:#a6e3a1'>&#x25CF;</span>" } else { '' }
        $h5 = Get-Cell $q '5h'; $h7 = Get-Cell $q '7d'
        # One cell per item, so each column lines up: window label, use (right-aligned), reset.
        $dim = " style='color:#a6adc8'"
        '<tr><td>' + $check + '</td><td><b>' + (& $enc $q.name) + '</b></td>' +
        "<td$dim>5h</td><td align='right'>" + (& $enc $h5[0]) + "</td><td$dim>" + (& $enc $h5[1]) + '</td>' +
        "<td$dim>&nbsp;7d</td><td align='right'>" + (& $enc $h7[0]) + "</td><td$dim>" + (& $enc $h7[1]) + '</td></tr>'
    }
    $tip = "<table cellspacing='0' cellpadding='3'>" + ($rows -join '') + '</table>'
    $out = [ordered]@{
        label     = Format-Window $p '5h'
        label_alt = '7d ' + (Format-Window $p '7d')
        tooltip   = $tip
    }
    [Console]::Out.Write(($out | ConvertTo-Json -Compress))
} catch {
    exit 0
}
