# PreToolUse hook (curated in .chezmoitemplates/claude-settings.json) for Agent|Task|Workflow:
# hold back NEW delegated work once the plan's 5-hour or weekly limit is at $Level% or more.
# The statusline leaves the plan's rate_limits in ~/.local/state/claude-usage/snapshot.json
# (hooks never get them). A denial tells the model to ask the user; once per window and session,
# plus every call within $Hold seconds of the session's last denial (calls sent together).
# Every failure of its own is silent: exit 0, never 2. Keep in sync with usage-guard.sh
# (same logic, same text).
# shortcut: a marker per stopped session is never removed (one small file each), prune old ones
# if the state folder ever grows noticeable.
# shortcut: the snapshot is one file per OS user: sessions signed in to different accounts overwrite each
# other's figures; key the snapshot by session id (both inputs carry it) if that happens in practice.
$Level = 90
$Hold = 5

function ConvertTo-Epoch([string]$s) {  # epoch s / ms / ISO 8601 -> epoch seconds
    if ($s -match '^\d+(\.\d+)?$') {
        $n = [double]::Parse($s, [Globalization.CultureInfo]::InvariantCulture)
        if ($n -ge 1e11) { $n /= 1000 }
        return [long][math]::Floor($n)
    }
    [DateTimeOffset]::Parse($s, [Globalization.CultureInfo]::InvariantCulture,
        [Globalization.DateTimeStyles]::AssumeUniversal).ToUnixTimeSeconds()
}

try {
    $in = [Console]::In.ReadToEnd() | ConvertFrom-Json
    if ("$($in.agent_id)") { exit 0 }  # a subagent's own call (a null or empty agent_id is the main session)
    $sid = "$($in.session_id)" -replace '[^A-Za-z0-9_-]', ''
    if (-not $sid) { exit 0 }

    $dir = Join-Path $HOME '.local/state/claude-usage'
    $snap = Join-Path $dir 'snapshot.json'
    $f = Get-Item -LiteralPath $snap -ErrorAction SilentlyContinue
    if (-not $f -or $f.LastWriteTimeUtc -lt [datetime]::UtcNow.AddMinutes(-30)) { exit 0 }
    $rl = [Text.Json.Nodes.JsonNode]::Parse([IO.File]::ReadAllText($snap))

    $mark = Join-Path $dir "stopped-$sid.txt"
    $tokens = @()
    if (Test-Path -LiteralPath $mark) { $tokens = @([IO.File]::ReadAllText($mark) -split '\s+' | Where-Object { $_ }) }
    $last = 0
    foreach ($t in $tokens) { if ($t -match '^t=(\d+)$') { $last = [math]::Max($last, [long]$Matches[1]) } }
    $seen = @($tokens | Where-Object { $_ -notlike 't=*' })

    $now = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    $hot = @()
    foreach ($k in 'five_hour', 'seven_day') {
        try {
            $w = $rl[$k]
            $p = $w['used_percentage'].GetValue[double]()
            $r = ConvertTo-Epoch ($w['resets_at'].ToString())
            if ($p -ge $Level -and $r * 1000 -gt $now) {
                $hot += [pscustomobject]@{ K = $k; P = [math]::Floor($p); R = $r; Id = "${k}:$r" }
            }
        } catch {}
    }
    if (-not $hot) { exit 0 }
    $fresh = @($hot | Where-Object { $seen -notcontains $_.Id })
    if (-not $fresh -and ($now - $last) -ge $Hold * 1000) { exit 0 }

    $parts = foreach ($h in $hot) {
        $name = if ($h.K -eq 'five_hour') { '5-hour' } else { 'weekly' }
        $at = [DateTimeOffset]::FromUnixTimeSeconds($h.R).ToLocalTime().ToString('ddd HH:mm', [Globalization.CultureInfo]::InvariantCulture)
        "the $name limit is at $($h.P)% (resets $at)"
    }
    $reason = 'Usage guard: ' + ($parts -join ' and ') + ". Do not start new delegated work (subagents, workflows) yet. Ask the user now whether to continue; with no user to ask (a headless run), take the answer as no. If yes, repeat this call: it will go through, unless it comes within 5 seconds of this denial. If no: start nothing new, finish the step in hand, save a resume note in the project's memory (what was asked; what is done and how it was checked; what is in flight; the work not started, including this call; the next steps in order), tell the user where the note is, and stop."
    $ids = @($seen + $hot.Id | Sort-Object -Unique)
    # No marker, no denial: a stop that cannot be remembered would stop the session for good.
    [void][IO.Directory]::CreateDirectory($dir)
    [IO.File]::WriteAllText($mark, "t=$now $($ids -join ' ')`n")
    $out = @{ hookSpecificOutput = @{ hookEventName = 'PreToolUse'; permissionDecision = 'deny'; permissionDecisionReason = $reason } }
    [Console]::Out.Write(($out | ConvertTo-Json -Compress -Depth 4) + "`n")
} catch {}
exit 0
