# yasb custom widget `clauth` (config.yaml): the Claude usage of the account clauth has active.
# Reads `clauth status --json` (clauth's cached usage: no fetch, no quota), keeps a copy for the
# popup (clauth-menu.ps1 opens on it at once) and prints one JSON object for the widget:
#   label     = the active account's 5-hour use and its reset: `42% (4h 14m)`; `∞` with no limit
#   label_alt = the same for the 7-day window
#   tooltip   = the active account's name and plan
# Prints nothing when clauth is missing or fails: the widget's `hide_empty` then hides it.
$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    $raw = (& clauth status --json 2>$null) -join "`n"
    if ($LASTEXITCODE -ne 0 -or -not $raw) { exit 0 }
    $st = $raw | ConvertFrom-Json -DateKind String

    # Cache for the popup, replaced in one step so it never reads half a file.
    $dir = Join-Path $HOME '.local/state/clauth-widget'
    [void][IO.Directory]::CreateDirectory($dir)
    [IO.File]::WriteAllText("$dir/status.json.tmp", $raw)
    [IO.File]::Move("$dir/status.json.tmp", "$dir/status.json", $true)

    $claude = @($st.profiles | Where-Object { $_.harness -eq 'claude' })
    $p = @($claude | Where-Object { $_.active })[0]
    if (-not $p) { $p = $claude[0] }
    if (-not $p) { exit 0 }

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
    function Format-Window($label, $prefix) {
        $w = @($p.windows | Where-Object { $_.label -eq $label })[0]
        if ($null -eq $w -or $null -eq $w.utilization_pct) { return $prefix + [char]0x221E }   # ∞
        $r = Format-Reset $w.resets_at
        $prefix + ('{0:0}%' -f [double]$w.utilization_pct) + $(if ($r) { " ($r)" })
    }

    $out = [ordered]@{
        label     = Format-Window '5h' ''
        label_alt = Format-Window '7d' '7d '
        tooltip   = "$($p.name) - $($p.tier)"
    }
    [Console]::Out.Write(($out | ConvertTo-Json -Compress))
} catch {
    exit 0
}
