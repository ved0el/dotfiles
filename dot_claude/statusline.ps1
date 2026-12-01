#Requires -Version 7.0
# =============================================================================
# Claude Code 3-line statusline — Windows-native port of statusline.sh.
# =============================================================================
# Pure PowerShell (no MSYS bash / jq / awk). Claude launches ONE native pwsh
# process per render, so no Git Bash console window flashes on Windows. The bash
# version (statusline.sh) stays the source of truth on macOS/Linux; keep the two
# in sync. See the "statusline flash" gotcha in dot_claude/AGENTS.md.
#
# Line 1  WHERE:    📁 cwd  🔀 branch[✱] [↑↓]  +adds −dels  🌳 worktree
# Line 2  ENGINE:   📧 account  🤖 model  🔥 effort  🎯 cache-hit%  🧠 used%
# Line 3  STATUS:   💰 cost  ⏳ duration  🔋 5h X% (14:50) / 7d Y% (Mon 09:05), each only if the plan has it  👤 agent
# =============================================================================

[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

# No statusline in an agent-team teammate (one pane per teammate would repeat the lead's
# lines): Claude starts teammates with CLAUDE_CODE_SESSION_ATTENDED=0, the lead with 1.
# (CLAUDE_CODE_CHILD_SESSION doesn't tell them apart: a resumed lead has it too.)
if ($env:CLAUDE_CODE_SESSION_ATTENDED -eq '0') { exit 0 }

# --- Read + parse the statusline JSON payload from stdin ----------------------
$raw = [Console]::In.ReadToEnd()
try { $J = $raw | ConvertFrom-Json } catch { exit 0 }

# --- Extract (official schema; missing props read back as $null) --------------
$MODEL    = $J.model.display_name
$DIR      = if ($J.workspace.current_dir) { $J.workspace.current_dir } else { $J.cwd }
$AGENT    = $J.agent.name
$WORKTREE = if ($J.worktree.name) { $J.worktree.name } else { $J.workspace.git_worktree }

# Logged-in Claude account — not in the statusline payload, so read it from the
# CLI config (~/.claude.json → oauthAccount.emailAddress). Select-String -List
# stops at the first (only) match so a large config file isn't fully parsed.
$ACCOUNT = $null
$claudeCfg = Join-Path $HOME '.claude.json'
if (Test-Path $claudeCfg) {
    $m = Select-String -Path $claudeCfg -Pattern '"emailAddress":\s*"([^"]+)"' -List
    if ($m) { $ACCOUNT = $m.Matches[0].Groups[1].Value }
}
# Mask for shoulder-surfing / screenshots: keep the first 3 chars, hide the rest.
if ($ACCOUNT) { $ACCOUNT = $ACCOUNT.Substring(0, [Math]::Min(3, $ACCOUNT.Length)) + '***' }

$EFFORT = $J.effort.level
if (-not $EFFORT) {
    $settings = Join-Path $HOME '.claude\settings.json'
    if (Test-Path $settings) {
        try { $EFFORT = (Get-Content $settings -Raw | ConvertFrom-Json).effortLevel } catch {}
    }
}

$COST     = [double]($J.cost.total_cost_usd ?? 0)
$DUR_MS   = [double]($J.cost.total_duration_ms ?? 0)
$PCT_USED = [int][math]::Floor([double]($J.context_window.used_percentage ?? 0))

# Cache hit rate — summed from the transcript JSONL (the payload exposes no
# per-token cache counters). hit% = cache_read / (cache_read + input + cache_create).
# Cap at the last 2000 lines and pre-filter to assistant-usage rows for speed.
$CACHE_HIT = $null
$TRANSCRIPT = $J.transcript_path
if ($TRANSCRIPT -and (Test-Path -LiteralPath $TRANSCRIPT)) {
    [long]$cr = 0; [long]$inp = 0; [long]$cc = 0
    Get-Content -LiteralPath $TRANSCRIPT -Tail 2000 -ErrorAction SilentlyContinue | ForEach-Object {
        if ($_ -like '*"usage"*' -and $_ -like '*assistant*') {
            try {
                $o = $_ | ConvertFrom-Json
                if ($o.type -eq 'assistant' -and $o.message.usage) {
                    $u = $o.message.usage
                    $cr  += [long]($u.cache_read_input_tokens     ?? 0)
                    $inp += [long]($u.input_tokens                ?? 0)
                    $cc  += [long]($u.cache_creation_input_tokens ?? 0)
                }
            } catch {}
        }
    }
    $denom = $cr + $inp + $cc
    if ($cr -gt 0 -and $denom -gt 0) { $CACHE_HIT = [int]($cr * 100 / $denom) }
}

# Leave this session's rate_limits for the usage guard hook (dot_claude/hooks/usage-guard.*), which
# the payload never reaches: ~/.local/state/claude-usage/snapshot-<sid>.json, one file per session
# (a session only knows the figures of its own last response). Copied as it came: a JsonNode keeps
# numbers and ISO times untouched, where ConvertFrom-Json would turn a time into a date. Written
# beside it and renamed over it, so the guard never reads half a file. No usable session_id, no
# write. At a session's first write the feature's own files older than 8 days (top level of that
# folder, names starting with snapshot or stopped-) are removed. Never fails the render.
if ($J.rate_limits) {
    try {
        # Names of their own: PowerShell ignores case, so $dir would overwrite $DIR (the workspace).
        $ugSid = "$($J.session_id)" -creplace '[^A-Za-z0-9_-]', ''
        if ($ugSid -and $HOME) {
            $ugDir = Join-Path $HOME '.local/state/claude-usage'
            $ugFile = Join-Path $ugDir "snapshot-$ugSid.json"
            [void][IO.Directory]::CreateDirectory($ugDir)
            # No deletion when the folder is a link (junction, symlink): it would reach its target.
            if (-not (Test-Path -LiteralPath $ugFile) -and
                -not ((Get-Item -LiteralPath $ugDir -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                Get-ChildItem -LiteralPath $ugDir -File -ErrorAction SilentlyContinue |
                    Where-Object { ($_.Name -clike 'snapshot*' -or $_.Name -clike 'stopped-*') -and $_.LastWriteTime -lt (Get-Date).AddDays(-8) } |
                    Remove-Item -Force -ErrorAction SilentlyContinue
            }
            [IO.File]::WriteAllText("$ugFile.tmp", [Text.Json.Nodes.JsonNode]::Parse($raw)['rate_limits'].ToJsonString())
            [IO.File]::Move("$ugFile.tmp", $ugFile, $true)
        }
    } catch {}
}

$RL5_PCT = $J.rate_limits.five_hour.used_percentage
$RL5_RST = $J.rate_limits.five_hour.resets_at
$RL7_PCT = $J.rate_limits.seven_day.used_percentage
$RL7_RST = $J.rate_limits.seven_day.resets_at

# --- Colors ------------------------------------------------------------------
$e = [char]27
$C = "$e[36m"; $M = "$e[35m"; $G = "$e[32m"; $Y = "$e[33m"; $R = "$e[31m"
$K = "$e[90m"; $W = "$e[1m"; $D = "$e[2m"; $X = "$e[0m"
$BR = "$e[1;31m"; $BY = "$e[1;33m"; $BM = "$e[1;35m"; $BC = "$e[1;36m"

# --- Icons: ONE style = colour emoji, all wide (2 cells). Never pick one the Nerd Font also has
# (e.g. HIGH VOLTAGE U+26A1): the terminal then draws the font's monochrome glyph. Never a narrow,
# text-default symbol + VS16 (e.g. STOPWATCH U+23F1): squeezed into 1 cell, it renders small.
# Ordered as displayed; keep in sync with statusline.sh.
# Line 1 WHERE
$ICON_DIR = "📁";     $ICON_GIT = "🔀";   $ICON_TREE = "🌳"
# Line 2 ENGINE
$ICON_ACCOUNT = "📧"; $ICON_MODEL = "🤖"; $ICON_EFFORT = "🔥"; $ICON_CACHE = "🎯"; $ICON_CTX = "🧠"
# Line 3 STATUS
$ICON_COST = "💰";    $ICON_TIME = "⏳";  $ICON_LIMIT = "🔋"; $ICON_AGENT = "👤"

# --- Helpers -----------------------------------------------------------------
function Pct-Color([int]$v, [int]$hi, [int]$mid) {
    if ($v -ge $hi) { $R } elseif ($v -ge $mid) { $Y } else { $G }
}

function Short-Path([string]$p) {
    if (-not $p) { return '' }
    if ($p.ToLower().StartsWith($HOME.ToLower())) { $p = '~' + $p.Substring($HOME.Length) }
    $p = $p -replace '\\', '/'
    if (([regex]::Matches($p, '/')).Count -gt 3) {
        $parts = $p.Split('/'); $n = $parts.Count
        $p = '…/' + $parts[$n - 3] + '/' + $parts[$n - 2] + '/' + $parts[$n - 1]
    }
    return $p
}

# Epoch (s/ms) or ISO-8601 -> "14:50" if today, else "Mon 09:05".
function Fmt-Reset($ts) {
    if (-not $ts) { return '' }
    $s = "$ts"; $dt = $null
    if ($s -match '^\d{10}$') { $dt = [DateTimeOffset]::FromUnixTimeSeconds([long]$s).LocalDateTime }
    elseif ($s -match '^\d{13}$') { $dt = [DateTimeOffset]::FromUnixTimeMilliseconds([long]$s).LocalDateTime }
    else {
        try {
            $dt = [datetimeoffset]::Parse($s, [Globalization.CultureInfo]::InvariantCulture,
                [Globalization.DateTimeStyles]::AssumeUniversal).LocalDateTime
        } catch { return '' }
    }
    if (-not $dt) { return '' }
    $inv = [Globalization.CultureInfo]::InvariantCulture
    if ($dt.Date -eq (Get-Date).Date) {
        return $dt.ToString('HH:mm', $inv)
    }
    return $dt.ToString('ddd HH:mm', $inv)
}

function Fmt-Rl([string]$label, $pct, $reset) {
    # A limit the plan doesn't have (e.g. no 5h window) comes without a reset time: hide it.
    if ($null -eq $pct -or "$pct" -eq '' -or $null -eq $reset -or "$reset" -eq '') { return '' }
    $p = [int][math]::Round([double]$pct)
    $out = "$ICON_LIMIT $(Pct-Color $p 80 50)$label $p%$X"
    $rs = Fmt-Reset $reset
    if ($rs) { $out += " $K($rs)$X" }
    return $out
}

# --- Effort color ------------------------------------------------------------
$EFFORT_C = switch ($EFFORT) {
    'high'   { $R } 'medium' { $Y } 'low' { $G } default { $D }
}

# --- Git ---------------------------------------------------------------------
$GIT_PART = ''; $EDITS = ''
if ($DIR -and (Get-Command git -ErrorAction SilentlyContinue)) {
    git -C $DIR rev-parse --git-dir 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $branch = git -C $DIR branch --show-current 2>$null
        if (-not $branch) { $branch = git -C $DIR rev-parse --short HEAD 2>$null }
        $dirty = ''
        if (git -C $DIR status --porcelain 2>$null) { $dirty = "$R✱$X" }
        $ab = ''
        $abRaw = git -C $DIR rev-list --left-right --count '@{u}...HEAD' 2>$null
        if ($abRaw) {
            $f = $abRaw -split '\s+'
            if ($f[1] -and $f[1] -ne '0') { $ab += " $Y↑$($f[1])$X" }
            if ($f[0] -and $f[0] -ne '0') { $ab += " $Y↓$($f[0])$X" }
        }
        $GIT_PART = " $M$ICON_GIT $branch$X$dirty$ab"

        $stat = git -C $DIR diff HEAD --shortstat 2>$null
        if ($stat) {
            $fc = if ($stat -match '(\d+) files? changed') { [int]$Matches[1] } else { 0 }
            $ad = if ($stat -match '(\d+) insertions?\(\+\)') { [int]$Matches[1] } else { 0 }
            $de = if ($stat -match '(\d+) deletions?\(-\)') { [int]$Matches[1] } else { 0 }
            if ($fc -gt 0) {
                $EDITS = "$K${fc}f$X"
                if ($ad -gt 0) { $EDITS += " $G+$ad$X" }
                if ($de -gt 0) { $EDITS += " $R−$de$X" }
            }
        }
    }
}

# --- Duration ----------------------------------------------------------------
$DUR = ''
if ($DUR_MS -gt 0) {
    $mins = [int][math]::Floor($DUR_MS / 60000)
    $secs = [int][math]::Floor(($DUR_MS % 60000) / 1000)
    if ($mins -ge 60) { $DUR = "$([int][math]::Floor($mins / 60))h$($mins % 60)m" }
    elseif ($mins -gt 0) { $DUR = "${mins}m" }
    else { $DUR = "${secs}s" }
}

# --- Cost --------------------------------------------------------------------
$COST_FMT = '{0:F2}' -f $COST
$COST_C = if ([math]::Round($COST) -ge 5) { $BR } else { $BY }

# --- LINE 1: WHERE -----------------------------------------------------------
$LINE1 = "$C$ICON_DIR $(Short-Path $DIR)$X$GIT_PART"
if ($EDITS)    { $LINE1 += " $EDITS" }
if ($WORKTREE) { $LINE1 += " $BM$ICON_TREE $WORKTREE$X" }

# --- LINE 2: ENGINE (account · model · effort · cache · ctx) ------------------
$LINE2 = "$BC$ICON_MODEL $MODEL$X"
if ($ACCOUNT) { $LINE2 = "$M$ICON_ACCOUNT $ACCOUNT$X " + $LINE2 }
if ($EFFORT) { $LINE2 += " $ICON_EFFORT $EFFORT_C$EFFORT$X" }
if ($null -ne $CACHE_HIT) {
    # High hit rate is good — invert thresholds so green = ≥80%.
    $cacheC = if ($CACHE_HIT -ge 80) { $G } elseif ($CACHE_HIT -ge 50) { $Y } else { $R }
    $LINE2 += " $ICON_CACHE $cacheC$CACHE_HIT%$X"
}
$LINE2 += " $ICON_CTX $(Pct-Color $PCT_USED 70 40)$W$PCT_USED%$X"

# --- LINE 3: STATUS (cost · duration · rate limits · agent) ------------------
$LINE3 = ''
if ($COST_FMT -ne '0.00') { $LINE3 += "$COST_C$ICON_COST `$$COST_FMT$X" }
if ($DUR) { if ($LINE3) { $LINE3 += ' ' }; $LINE3 += "$K$ICON_TIME $DUR$X" }
$RL5 = Fmt-Rl '5h' $RL5_PCT $RL5_RST
$RL7 = Fmt-Rl '7d' $RL7_PCT $RL7_RST
if ($RL5)   { if ($LINE3) { $LINE3 += ' ' }; $LINE3 += $RL5 }
if ($RL7)   { if ($LINE3) { $LINE3 += ' ' }; $LINE3 += $RL7 }
if ($AGENT) { if ($LINE3) { $LINE3 += ' ' }; $LINE3 += "$BY$ICON_AGENT $AGENT$X" }

# --- Emit (LF line endings, UTF-8) -------------------------------------------
[Console]::Out.Write($LINE1 + "`n")
[Console]::Out.Write($LINE2 + "`n")
if ($LINE3) { [Console]::Out.Write($LINE3 + "`n") }
exit 0
