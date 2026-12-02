# yasb custom widget `clauth` (config.yaml): one line per Claude account that clauth manages.
# Reads `clauth status --json`, which serves clauth's cached usage (no fetch, no quota), and prints
# one JSON object for the widget: `label` / `label_alt` = each Claude profile's 5-hour / 7-day use
# (the active one marked), `tooltip` = every profile with each window's use and local reset time.
# Prints nothing when clauth is missing or fails: the widget's `hide_empty` then hides it.
$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    $raw = & clauth status --json 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $raw) { exit 0 }
    $st = ($raw -join "`n") | ConvertFrom-Json

    function Get-Pct($p, $label) {
        $w = @($p.windows | Where-Object { $_.label -eq $label })[0]
        if ($null -eq $w -or $null -eq $w.utilization_pct) { return '-' }
        '{0:0}%' -f [double]$w.utilization_pct
    }
    function Get-Reset($w) {
        if (-not $w.resets_at) { return '' }
        # pwsh 7 turns an ISO string into a DateTime already; a string is parsed here.
        $t = if ($w.resets_at -is [datetime]) { $w.resets_at.ToLocalTime() } else { [DateTimeOffset]::Parse("$($w.resets_at)").LocalDateTime }
        $fmt = if ($t.Date -eq (Get-Date).Date) { 'HH:mm' } else { 'ddd HH:mm' }
        ' (resets ' + $t.ToString($fmt, [Globalization.CultureInfo]::InvariantCulture) + ')'
    }

    $profiles = @($st.profiles)
    $claude = @($profiles | Where-Object { $_.harness -eq 'claude' })
    if (-not $claude) { exit 0 }
    $mark = { param($p) if ($p.active) { [char]0x25CF + ' ' } else { '' } }   # ● = the global active account
    $label = ($claude | ForEach-Object { (& $mark $_) + $_.name + ' ' + (Get-Pct $_ '5h') }) -join '  '
    $alt = ($claude | ForEach-Object { (& $mark $_) + $_.name + ' 7d ' + (Get-Pct $_ '7d') }) -join '  '

    $tip = foreach ($p in $profiles) {
        $head = $p.name + ' [' + $p.harness + ', ' + $p.tier + ']'
        if ($p.active) { $head += ' - active' }
        if ($p.auth_status -and $p.auth_status -ne 'ok') { $head += ' - auth: ' + $p.auth_status }
        if ($p.stale) { $head += ' - stale' }
        $lines = foreach ($w in @($p.windows)) {
            '  ' + $w.label + ': ' + ('{0:0}%' -f [double]$w.utilization_pct) + (Get-Reset $w)
        }
        (@($head) + @($lines)) -join "`n"
    }
    $out = [ordered]@{ label = $label; label_alt = $alt; tooltip = ($tip -join "`n") }
    [Console]::Out.Write(($out | ConvertTo-Json -Compress))
} catch {
    exit 0
}
