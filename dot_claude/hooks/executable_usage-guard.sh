#!/bin/sh
# PreToolUse hook (curated in .chezmoitemplates/claude-settings.json) for Agent|Task|Workflow:
# hold back NEW delegated work once the plan's 5-hour or weekly limit is at LEVEL% or more.
# The statusline leaves the plan's rate_limits in ~/.local/state/claude-usage/snapshot.json
# (hooks never get them). A denial tells the model to ask the user; once per window and session,
# plus every call within HOLD seconds of the session's last denial (calls sent together).
# Every failure of its own is silent: exit 0, never 2. POSIX sh (dash runs it too); jq does the
# JSON and the time arithmetic (GNU and BSD differ on stat/date). Keep in sync with
# usage-guard.ps1 (same logic, same text).
# shortcut: a marker per stopped session is never removed (one small file each), prune old ones
# if the state folder ever grows noticeable.
# shortcut: the snapshot is one file per OS user: sessions signed in to different accounts overwrite each
# other's figures; key the snapshot by session id (both inputs carry it) if that happens in practice.
LEVEL=90
HOLD=5
command -v jq >/dev/null 2>&1 || exit 0
dir="${HOME:-}/.local/state/claude-usage"
snap="$dir/snapshot.json"
[ -n "$(find "$snap" -mmin -30 2>/dev/null)" ] || exit 0 # missing or older than 30 minutes
# The main session only (a subagent's own call has agent_id); the id is sanitized for a file name.
sid=$(jq -r 'if (.agent_id | . != null and . != "") then "" else (.session_id // "" | tostring | gsub("[^A-Za-z0-9_-]"; "")) end' 2>/dev/null)
cr=$(printf '\r')
sid=${sid%"$cr"} # a jq built for Windows ends its lines in CRLF
[ -n "$sid" ] || exit 0
mark="$dir/stopped-$sid.txt"
m="$mark"
[ -f "$m" ] || m=/dev/null
# Line 1: the new marker ("t=<ms of this denial> <window:reset> ..."); line 2: the deny JSON.
res=$(jq -n -r --argjson level "$LEVEL" --argjson hold "$HOLD" --slurpfile snap "$snap" --rawfile mark "$m" '
  def ep: if type == "number" then . elif type == "string" then (tonumber? // (sub("\\.[0-9]+"; "") | sub("[+-]00:?00$"; "Z") | fromdateiso8601)) else null end
    | if . == null then null elif . >= 1e11 then ./1000 | floor else floor end;
  def name: if . == "five_hour" then "5-hour" else "weekly" end;
  (now * 1000 | floor) as $now
  | ($mark | [scan("\\S+")]) as $m
  | ($m | map(select(startswith("t=")) | .[2:] | tonumber? // 0) | max // 0) as $last
  | [ ("five_hour", "seven_day") as $k
      | try ($snap[0][$k] as $w
             | ($w.resets_at | ep) as $r
             | select(($w.used_percentage | type) == "number" and $w.used_percentage >= $level and $r != null and $r * 1000 > $now)
             | {k: $k, p: ($w.used_percentage | floor), r: $r, id: "\($k):\($r)"}) catch empty ] as $hot
  | select(($hot | length) > 0)
  | select(any($hot[]; . as $h | all($m[]; . != $h.id)) or ($now - $last < $hold * 1000))
  | ("t=\($now) " + (([$m[] | select(startswith("t=") | not)] + [$hot[].id]) | unique | join(" "))),
    ({hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason:
      ("Usage guard: " + ([$hot[] | "the \(.k | name) limit is at \(.p)% (resets \(.r | strflocaltime("%a %H:%M")))"] | join(" and "))
       + ". Do not start new delegated work (subagents, workflows) yet. Ask the user now whether to continue; with no user to ask (a headless run), take the answer as no. If yes, repeat this call: it will go through, unless it comes within 5 seconds of this denial. If no: start nothing new, finish the step in hand, save a resume note in the project'"'"'s memory (what was asked; what is done and how it was checked; what is in flight; the work not started, including this call; the next steps in order), tell the user where the note is, and stop.")}} | tojson)
' 2>/dev/null)
res=${res%"$cr"}
[ -n "$res" ] || exit 0
nl='
'
mkdir -p "$dir" 2>/dev/null
# No marker, no denial: a stop that cannot be remembered would stop the session for good.
{ printf '%s\n' "${res%%"$nl"*}" >"$mark"; } 2>/dev/null || exit 0
printf '%s\n' "${res#*"$nl"}"
exit 0
