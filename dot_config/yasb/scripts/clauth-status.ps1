# yasb custom widget `agents_usage` (config.yaml): the usage of the accounts clauth manages.
# Reads `clauth status --json` (clauth's cached usage: no fetch, no quota), keeps a copy for the
# popup (clauth-menu.ps1 opens on it at once) and prints one JSON object for the widget:
#   label     = the active Claude account's 5-hour use and reset, `46% (1h 7m)`; `∞` with no limit
#   label_alt = the same for the 7-day window
#   tooltip   = one line per account: `name - 5h: 46% (1h 7m) ・ 7d: 31% (Thu 7:00 PM)`
# Prints nothing when clauth is missing or fails: the widget's `hide_empty` then hides it.
#
# The widget's left click is `exec_custom`, which runs THIS script (yasb starts it with no console
# window, where an `exec` callback goes through cmd.exe and flashes one). A run that does not keep
# the timer's beat is that click, and opens the popup. The timer's beat: runs 60 s apart (the
# widget's run_interval); a gap of 57 s or more, or a yasb that started in the last 15 s, is a
# timer run (a click within 3 s before a timer run is lost: click again).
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
    if ($fresh -or ($start - $last) -ge 57000) {
        [IO.File]::WriteAllText($beat, "$start")
    } else {
        # A click toggles the popup: an open one is closed, else one is opened. A click on the bar
        # does not take the focus from it (the bar never activates), so it records its PID.
        $pidFile = Join-Path $dir 'menu-pid'
        $open = $null
        if (Test-Path -LiteralPath $pidFile) {
            $open = Get-Process -Id ([int](Get-Content -LiteralPath $pidFile -Raw)) -ErrorAction SilentlyContinue |
                Where-Object { $_.ProcessName -eq 'pwsh' }
        }
        # A click elsewhere closes it too (focus loss); that click must not reopen it at once.
        $closed = Join-Path $dir 'menu-closed'
        $justClosed = (Test-Path -LiteralPath $closed) -and ((Get-Date) - (Get-Item -LiteralPath $closed).LastWriteTime).TotalSeconds -lt 1
        if ($open) {
            $open | Stop-Process -Force
            Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
        } elseif (-not $justClosed) {
            # ShellExecute with a hidden window: no console shows, and the popup outlives this run.
            Start-Process -FilePath (Get-Process -Id $PID).Path -WindowStyle Hidden -ArgumentList @(
                '-NoLogo', '-NoProfile', '-NonInteractive', '-File', (Join-Path $PSScriptRoot 'clauth-menu.ps1'))
        }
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

    $dot = ' ' + [char]0x30FB + ' '   # ・
    $tip = foreach ($q in $profiles) {
        $line = $q.name + ' - 5h: ' + (Format-Window $q '5h') + $dot + '7d: ' + (Format-Window $q '7d')
        if ($q.active -and $q.harness -eq 'claude') { $line += '  (active)' }
        $line
    }
    $out = [ordered]@{
        label     = Format-Window $p '5h'
        label_alt = '7d ' + (Format-Window $p '7d')
        tooltip   = $tip -join "`n"
    }
    [Console]::Out.Write(($out | ConvertTo-Json -Compress))
} catch {
    exit 0
}
