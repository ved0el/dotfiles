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

# No statusline in an agent-team teammate (one pane per teammate would repeat the lead's
# lines): Claude starts teammates with CLAUDE_CODE_SESSION_ATTENDED=0, the lead with 1.
# (CLAUDE_CODE_CHILD_SESSION doesn't tell them apart: a resumed lead has it too.)
if ($env:CLAUDE_CODE_SESSION_ATTENDED -eq '0') { exit 0 }

[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

# --- Read + parse the statusline JSON payload from stdin ----------------------
$raw = [Console]::In.ReadToEnd()
# Use pwsh's JSON reader directly. Loading the cmdlets costs more than the parse.
try { $J = [Newtonsoft.Json.Linq.JObject]::Parse($raw) } catch { exit 0 }

$MODEL    = $J.model.display_name.Value
$DIR      = $J.workspace.current_dir.Value
if (-not $DIR) { $DIR = $J.cwd.Value }
$AGENT    = $J.agent.name.Value
$WORKTREE = $J.worktree.name.Value
if (-not $WORKTREE) { $WORKTREE = $J.workspace.git_worktree.Value }
$TRANSCRIPT = $J.transcript_path.Value
$EFFORT = $J.effort.level.Value

# Bind the checksum to the inputs without saving paths. A partial or foreign record is a miss.
$sid = $J.session_id.Value
$cacheDir = "$HOME/.cache/claude-statusline"
$sep = [char]31
$key = "1$sep$sid$sep$DIR$sep$TRANSCRIPT$sep"
function Cache-Sum($record) {
    [Convert]::ToBase64String([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($key + $record)))
}
$now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
if ($HOME -and $sid -cmatch '\A[A-Za-z0-9_-]{1,128}\z') {
    $cache = "$cacheDir/ps-$sid"
    try {
        $sum, $record = [IO.File]::ReadAllText($cache) -split "`n", 2
        if ($sum -ceq (Cache-Sum $record) -and $record.Split($sep).Length -eq 12) {
            $oldCfg, $ACCOUNT, $oldSettings, $fallback, $oldLog, $CACHE_HIT,
                $gitAt, $GIT_PART, $EDITS, $oldReset, $time5, $time7 = $record.Split($sep)
        } else { $record = $null }
    } catch { $record = $null }
}

function File-Stamp($path) {
    if ($path) {
        $f = [IO.FileInfo]::new($path)
        if ($f.Exists) { return "$($f.LastWriteTimeUtc.Ticks):$($f.Length)" }
    }
    return ''
}

$claudeCfg = "$HOME/.claude.json"
$cfgStamp = File-Stamp $claudeCfg
if ($cfgStamp -ne $oldCfg) {
    $ACCOUNT = ''
    if ($cfgStamp) {
        try {
            foreach ($line in [IO.File]::ReadLines($claudeCfg)) {
                if ($line -match '"emailAddress":\s*"([^"]+)"') {
                    $ACCOUNT = $Matches[1].Substring(0, [Math]::Min(3, $Matches[1].Length)) + '***'
                    break
                }
            }
        } catch { $cfgStamp = '' }
    }
}

$settingsStamp = $oldSettings
if (-not $EFFORT) {
    $settings = "$HOME/.claude/settings.json"
    $settingsStamp = File-Stamp $settings
    if ($settingsStamp -ne $oldSettings) {
        $fallback = ''
        if ($settingsStamp) {
            try { $fallback = [Newtonsoft.Json.Linq.JObject]::Parse([IO.File]::ReadAllText($settings)).effortLevel.Value }
            catch { $settingsStamp = '' }
        }
    }
    $EFFORT = $fallback
}

$COST     = [double]($J.cost.total_cost_usd.Value ?? 0)
$DUR_MS   = [double]($J.cost.total_duration_ms.Value ?? 0)
$PCT_USED = [int][math]::Floor([double]($J.context_window.used_percentage.Value ?? 0))

# Cache hit rate over the last 2000 lines. Find the start in bytes so we
# don't split UTF-8 characters or read the entire session after an append.
$logStamp = File-Stamp $TRANSCRIPT
if ($logStamp -ne $oldLog) {
    $CACHE_HIT = ''
    if ($logStamp) {
        try {
            $file = [IO.File]::Open($TRANSCRIPT, 'Open', 'Read', 'ReadWrite, Delete')
            try {
                $pos = $file.Length
                $buf = [byte[]]::new(65536)
                $remaining = 2000
                while ($pos -gt 0 -and $remaining -gt 0) {
                    $size = [int][math]::Min([long]$buf.Length, $pos)
                    $pos -= $size
                    $file.Position = $pos
                    if ($file.Read($buf, 0, $size) -ne $size) { throw 'short read' }
                    $i = $size
                    if ($pos + $size -eq $file.Length -and $buf[$i-1] -eq 10) { $i-- }
                    while ($i -gt 0 -and $remaining -gt 0) {
                        $i = [Array]::LastIndexOf($buf, [byte]10, $i - 1)
                        if ($i -ge 0) { $remaining-- }
                    }
                }
                if (!$remaining) { $pos += $i + 1 }
                $file.Position = $pos
                $reader = [IO.StreamReader]::new($file)
                [long]$cr = 0; [long]$inp = 0; [long]$cc = 0
                while ($null -ne ($line = $reader.ReadLine())) {
                    if (!$line.Contains('"usage"') -or !$line.Contains('assistant')) { continue }
                    try {
                        $o = [Newtonsoft.Json.Linq.JObject]::Parse($line)
                        $u = $o.message.usage
                        if ($o.type.Value -eq 'assistant' -and $u) {
                            $cr  += [long]$u.cache_read_input_tokens.Value
                            $inp += [long]$u.input_tokens.Value
                            $cc  += [long]$u.cache_creation_input_tokens.Value
                        }
                    } catch {}
                }
            } finally { $file.Dispose() }
            $denom = $cr + $inp + $cc
            if ($cr -gt 0 -and $denom -gt 0) { $CACHE_HIT = [int]($cr * 100 / $denom) }
        } catch { $logStamp = '' }
    }
}

# Leave this session's rate_limits for the usage guard hook (dot_claude/hooks/usage-guard.*), which
# the payload never reaches: ~/.local/state/claude-usage/snapshot-<sid>.json, one file per session
# (a session only knows the figures of its own last response). Copied as it came: a JsonNode keeps
# numbers and ISO times untouched, where ConvertFrom-Json would turn a time into a date. Written
# beside it and renamed over it, so the guard never reads half a file. No usable session_id, no
# write. At a session's first write the feature's own files older than 8 days (top level of that
# folder, names starting with snapshot or stopped-) are removed. Never fails the render.
# The guard reads the file's age as the figures' age, so the file is renewed only when the
# transcript changed or the figures did: a timed render (statusLine.refreshInterval) brings neither.
if ($J.rate_limits -is [Newtonsoft.Json.Linq.JObject]) {
    try {
        # Names of their own: PowerShell ignores case, so $dir would overwrite $DIR (the workspace).
        $ugSid = "$sid" -creplace '[^A-Za-z0-9_-]', ''
        if ($ugSid -and $HOME) {
            $ugDir = "$HOME/.local/state/claude-usage"
            $ugFile = "$ugDir/snapshot-$ugSid.json"
            $ugFolder = [IO.Directory]::CreateDirectory($ugDir)
            $ugJson = [Text.Json.Nodes.JsonNode]::Parse($raw)['rate_limits'].ToJsonString()
            $ugFirst = -not [IO.File]::Exists($ugFile)
            # No deletion when the folder is a link (junction, symlink): it would reach its target.
            if ($ugFirst -and -not ($ugFolder.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                foreach ($f in $ugFolder.EnumerateFiles()) {
                    if (($f.Name -clike 'snapshot*' -or $f.Name -clike 'stopped-*') -and $f.LastWriteTime -lt [datetime]::Now.AddDays(-8)) {
                        try { $f.Delete() } catch {}
                    }
                }
            }
            if ($ugFirst -or $logStamp -ne $oldLog -or [IO.File]::ReadAllText($ugFile) -cne $ugJson) {
                [IO.File]::WriteAllText("$ugFile.$PID.tmp", $ugJson)
                [IO.File]::Move("$ugFile.$PID.tmp", $ugFile, $true)
            }
        }
    } catch {}
}

$RL5_PCT = $J.rate_limits.five_hour.used_percentage.Value
$RL5_RST = $J.rate_limits.five_hour.resets_at.Value
$RL7_PCT = $J.rate_limits.seven_day.used_percentage.Value
$RL7_RST = $J.rate_limits.seven_day.resets_at.Value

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
    if ($dt.Date -eq [datetime]::Today) {
        return $dt.ToString('HH:mm', $inv)
    }
    return $dt.ToString('ddd HH:mm', $inv)
}

function Fmt-Rl([string]$label, $pct, $reset, $rs) {
    # A limit the plan doesn't have (e.g. no 5h window) comes without a reset time: hide it.
    if ($null -eq $pct -or "$pct" -eq '' -or $null -eq $reset -or "$reset" -eq '') { return '' }
    $p = [int][math]::Round([double]$pct)
    $out = "$ICON_LIMIT $(Pct-Color $p 80 50)$label $p%$X"
    if ($rs) { $out += " $K($rs)$X" }
    return $out
}

# --- Effort color ------------------------------------------------------------
$EFFORT_C = switch ($EFFORT) {
    'high'   { $R } 'medium' { $Y } 'low' { $G } default { $D }
}

# --- Git ---------------------------------------------------------------------
# The index alone can't tell us about unstaged edits or new files, so git is read on a period.
# A changed transcript means the turn went on (its edits): read at once, or the turn's last
# render keeps the old state until the next message.
if ($logStamp -ne $oldLog -or !$gitAt -or $now -lt [long]$gitAt -or $now - [long]$gitAt -ge 5) {
    $gitAt = $now
    $GIT_PART = ''; $EDITS = ''
    $env:GIT_OPTIONAL_LOCKS = '0'
    if ($DIR) {
        try {
            $status = @(git -C $DIR status --porcelain=v2 --branch --ahead-behind 2>$null)
            $branch = ''; $dirty = ''; $ab = ''; $ahead = 0; $behind = 0
            if ($LASTEXITCODE -eq 0) {
                foreach ($entry in $status) {
                    if ($entry -cmatch '^# branch\.head (.+)$') { $branch = $Matches[1] }
                    elseif ($entry -cmatch '^# branch\.ab \+(\d+) -(\d+)$') {
                        $ahead = $Matches[1]; $behind = $Matches[2]
                    } elseif (!$entry.StartsWith('#')) { $dirty = "$R✱$X"; break }
                }
            } else {
                # Bare repositories have a branch but no worktree for status.
                $branch = git -C $DIR branch --show-current 2>$null
                if ($LASTEXITCODE -eq 0) {
                    if (!$branch) { $branch = '(detached)' }
                    $counts = git -C $DIR rev-list --left-right --count '@{u}...HEAD' 2>$null
                    if ($counts) { $behind, $ahead = $counts -split '\s+' }
                }
            }
            if ($branch) {
                if ($ahead -ne '0') { $ab += " $Y↑$ahead$X" }
                if ($behind -ne '0') { $ab += " $Y↓$behind$X" }
                if ($branch -ceq '(detached)') { $branch = git -C $DIR rev-parse --short HEAD 2>$null }
                $GIT_PART = " $M$ICON_GIT $branch$X$dirty$ab"

                if ($dirty) {
                    $stat = git -C $DIR -c diff.autoRefreshIndex=false diff HEAD --shortstat 2>$null
                    if ($stat -match '(\d+) files? changed') {
                        $EDITS = "$K$($Matches[1])f$X"
                        if ($stat -match '([1-9]\d*) insertions?\(\+\)') { $EDITS += " $G+$($Matches[1])$X" }
                        if ($stat -match '([1-9]\d*) deletions?\(-\)') { $EDITS += " $R−$($Matches[1])$X" }
                    }
                }
            }
        } catch {}
    }
}

# Only the reset labels depend on today's date. Percentages always come from stdin.
$resetKey = "$([datetime]::Today.Ticks):$([TimeZoneInfo]::Local.Id):$RL5_RST/$RL7_RST"
if ($resetKey -cne $oldReset) {
    $time5 = Fmt-Reset $RL5_RST
    $time7 = Fmt-Reset $RL7_RST
}

if ($cache) {
    try {
        $next = $cfgStamp, $ACCOUNT, $settingsStamp, $fallback, $logStamp, $CACHE_HIT,
            $gitAt, $GIT_PART, $EDITS, $resetKey, $time5, $time7 -join $sep
        if ($next -cne $record) {
            $folder = [IO.Directory]::CreateDirectory($cacheDir)
            if (![IO.File]::Exists($cache) -and !($folder.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                foreach ($f in $folder.EnumerateFiles('ps-*')) {
                    # One file that can't be deleted must not keep every new session without a record.
                    if ($f.LastWriteTimeUtc -lt [datetime]::UtcNow.AddDays(-8)) { try { $f.Delete() } catch {} }
                }
            }
            [IO.File]::WriteAllText("$cache.$PID.tmp", "$(Cache-Sum $next)`n$next")
            [IO.File]::Move("$cache.$PID.tmp", $cache, $true)
        }
    } catch {}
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
if ("$CACHE_HIT" -ne '') {
    # High hit rate is good — invert thresholds so green = ≥80%.
    $cacheC = if ([int]$CACHE_HIT -ge 80) { $G } elseif ([int]$CACHE_HIT -ge 50) { $Y } else { $R }
    $LINE2 += " $ICON_CACHE $cacheC$CACHE_HIT%$X"
}
$LINE2 += " $ICON_CTX $(Pct-Color $PCT_USED 70 40)$W$PCT_USED%$X"

# --- LINE 3: STATUS (cost · duration · rate limits · agent) ------------------
$LINE3 = ''
if ($COST_FMT -ne '0.00') { $LINE3 += "$COST_C$ICON_COST `$$COST_FMT$X" }
if ($DUR) { if ($LINE3) { $LINE3 += ' ' }; $LINE3 += "$K$ICON_TIME $DUR$X" }
$RL5 = Fmt-Rl '5h' $RL5_PCT $RL5_RST $time5
$RL7 = Fmt-Rl '7d' $RL7_PCT $RL7_RST $time7
if ($RL5)   { if ($LINE3) { $LINE3 += ' ' }; $LINE3 += $RL5 }
if ($RL7)   { if ($LINE3) { $LINE3 += ' ' }; $LINE3 += $RL7 }
if ($AGENT) { if ($LINE3) { $LINE3 += ' ' }; $LINE3 += "$BY$ICON_AGENT $AGENT$X" }

# --- Emit (LF line endings, UTF-8) -------------------------------------------
[Console]::Out.Write($LINE1 + "`n")
[Console]::Out.Write($LINE2 + "`n")
if ($LINE3) { [Console]::Out.Write($LINE3 + "`n") }
exit 0
