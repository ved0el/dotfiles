#!/bin/bash
# =============================================================================
# Claude Code 3-line statusline — vibe-coding edition
# =============================================================================
# Line 1  WHERE:    📁 cwd  🔀 branch[✱] [↑↓]  +adds −dels  🌳 worktree
# Line 2  ENGINE:   📧 account  🤖 model  🔥 effort  🎯 cache-hit%  🧠 used%
# Line 3  STATUS:   💰 cost  ⏳ duration  🔋 5h X% (14:50) / 7d Y% (Mon 09:05), each only if the plan has it  👤 agent
# =============================================================================

# No statusline in an agent-team teammate (one pane per teammate would repeat the lead's
# lines): Claude starts teammates with CLAUDE_CODE_SESSION_ATTENDED=0, the lead with 1.
[ "${CLAUDE_CODE_SESSION_ATTENDED:-}" = 0 ] && exit 0
IFS= read -r -d '' input
SETTINGS="$HOME/.claude/settings.json"

# Optional: capture last render for debugging (set DEBUG_STATUSLINE=1 in env)
if [ "${DEBUG_STATUSLINE:-0}" = "1" ]; then
	{
		echo "--- INPUT @ $(date '+%H:%M:%S') ---"
		printf '%s\n' "$input"
	} >/tmp/cc-statusline-debug.log
fi

# --- Extract (official schema) -----------------------------------------------
# One jq for every field (it runs on each refresh; a jq per field cost ~10ms each).
# \x1f (unit separator) never occurs in these values and, unlike a tab, keeps empty fields.
sep=$'\x1f'
IFS=$sep read -r MODEL DIR AGENT WORKTREE EFFORT COST DUR_MS PCT_USED TRANSCRIPT \
	RL5_PCT RL5_RESET RL7_PCT RL7_RESET NOW TODAY CACHE_ID SESSION_ID RL_JSON < <(jq -r '
	now as $now | [
	.model.display_name, (.workspace.current_dir // .cwd), .agent.name,
	(.worktree.name // .workspace.git_worktree), .effort.level,
	(.cost.total_cost_usd // 0), (.cost.total_duration_ms // 0),
	(.context_window.used_percentage // 0), .transcript_path,
	.rate_limits.five_hour.used_percentage, .rate_limits.five_hour.resets_at,
	.rate_limits.seven_day.used_percentage, .rate_limits.seven_day.resets_at,
	($now | floor), ($now | strflocaltime("%Y%m%d")),
	(.session_id // "" | tostring | if test("^[A-Za-z0-9_-]{1,128}\\z") then . else "" end),
	(.session_id // "" | tostring | gsub("[^A-Za-z0-9_-]"; "")), .rate_limits
] | map(if . == null then "" else tostring | gsub("[\u001f\r\n]"; "") end) | join("\u001f")' 2>/dev/null <<<"$input")
# The gsub above: a folder or agent name holding the separator would shift every later field,
# and its text would land in the ones used as numbers and file names.
[[ $NOW =~ ^[1-9][0-9]{0,11}$ ]] || NOW=0 # it reaches $(( )), which evaluates what it is given
PCT_USED=${PCT_USED%%.*}
RL_JSON=${RL_JSON%$'\r'} # a jq built for Windows ends its lines in CRLF

# Bind the checksum to the inputs without saving paths. Never source a cache file.
cache_dir="$HOME/.cache/claude-statusline"
cache="" record="" old_cfg="" old_settings="" old_log="" git_at="" old_reset=""
ACCOUNT="" fallback="" CACHE_HIT="" GIT_PART="" EDITS=""
key="1$sep$CACHE_ID$sep$DIR$sep$TRANSCRIPT$sep"
if [ -n "$HOME" ] && [ -n "$CACHE_ID" ]; then
	cache="$cache_dir/sh-$CACHE_ID"
	if [ -f "$cache" ] && { IFS= read -r sum && IFS= read -r record; } 2>/dev/null <"$cache" &&
		[ -n "$sum" ] && [ "$sum" = "$(cksum <<<"$key$record" 2>/dev/null)" ]; then
		IFS=$sep read -r old_cfg ACCOUNT old_settings fallback old_log CACHE_HIT \
			git_at GIT_PART EDITS old_reset time5 time7 <<<"$record"
	else
		record=""
	fi
fi

# One stat for all three sources. Use a placeholder to keep missing files in order.
cfg="$HOME/.claude.json"
[ -f "$cfg" ] || cfg=/dev/null
[ -z "$EFFORT" ] && [ -f "$SETTINGS" ] || SETTINGS=/dev/null
[ -f "$TRANSCRIPT" ] || TRANSCRIPT=/dev/null
case "$OSTYPE" in
darwin*) stat_args=(-L -f '%i:%z:%Fm') ;;
*) stat_args=(-L -c '%i:%s:%y') ;;
esac
if ! { IFS= read -r cfg_stamp && IFS= read -r settings_stamp && IFS= read -r log_stamp; } < <(
	stat "${stat_args[@]}" "$cfg" "$SETTINGS" "$TRANSCRIPT" 2>/dev/null
); then
	cache="" old_cfg="" old_settings="" old_log=""
	cfg_stamp=- settings_stamp=- log_stamp=-
fi

# Leave this session's rate_limits for the usage guard hook (dot_claude/hooks/*usage-guard*), which
# the payload never reaches: ~/.local/state/claude-usage/snapshot-<sid>.json, one file per session
# (a session only knows the figures of its own last response); <sid> = session_id with every
# character outside [A-Za-z0-9_-] removed (done in the jq call above), none left = no write.
# Written beside it and renamed over it, so the guard never reads half a file; prints nothing.
# At a session's first write the feature's own files older than 8 days (top level of that folder
# only, names starting with snapshot or stopped-) are removed; no home folder = no deletion.
# The guard reads the file's age as the figures' age, so the file is renewed only when the
# transcript changed or the figures did: a timed render (statusLine.refreshInterval) brings neither.
if [ -n "$RL_JSON" ] && [ -n "$SESSION_ID" ] && [ -n "${HOME:-}" ]; then
	_ud="$HOME/.local/state/claude-usage"
	_sf="$_ud/snapshot-$SESSION_ID.json"
	_was=""
	[ -d "$_ud" ] || mkdir -p "$_ud" 2>/dev/null
	if [ -e "$_sf" ]; then
		IFS= read -r _was 2>/dev/null <"$_sf"
	else
		find "$_ud" -maxdepth 1 -type f \( -name 'snapshot*' -o -name 'stopped-*' \) -mmin +11520 -delete 2>/dev/null
	fi
	if [ "$log_stamp" != "$old_log" ] || [ "$_was" != "$RL_JSON" ]; then
		{ printf '%s\n' "$RL_JSON" >"$_sf.$$.tmp"; } 2>/dev/null &&
			mv -f "$_sf.$$.tmp" "$_sf" 2>/dev/null
	fi
fi

if [ "$cfg_stamp" != "$old_cfg" ]; then
	ACCOUNT=""
	if [ "$cfg" != /dev/null ]; then
		ACCOUNT=$(jq -r '.oauthAccount.emailAddress // empty' "$cfg" 2>/dev/null) || cfg_stamp=""
		[ -n "$ACCOUNT" ] && ACCOUNT="${ACCOUNT:0:3}***"
	fi
fi
if [ -n "$EFFORT" ]; then
	settings_stamp=$old_settings
else
	if [ "$settings_stamp" != "$old_settings" ]; then
		fallback=""
		if [ "$SETTINGS" != /dev/null ]; then
			fallback=$(jq -r '.effortLevel // empty' "$SETTINGS" 2>/dev/null) || settings_stamp=""
		fi
	fi
	EFFORT=$fallback
fi

# Cache hit rate — read token usage from the transcript JSONL, since the
# statusline JSON payload does not expose per-token cache counters.
# We sum cache_read_input_tokens, input_tokens, and cache_creation_input_tokens
# across all assistant turns that have a .message.usage block, then compute:
#   hit% = cache_read * 100 / (cache_read + input_tokens + cache_creation)
# (cache_creation is uncached input, so it belongs in the denominator.)
# Performance: cap at the last 2000 lines so large transcripts stay fast.
if [ "$log_stamp" != "$old_log" ]; then
	CACHE_HIT=""
	if [ "$TRANSCRIPT" != /dev/null ]; then
		if read -r _cr _denom < <(
			tail -n 2000 "$TRANSCRIPT" 2>/dev/null | jq -nr '
				reduce (inputs | select(.type == "assistant") | .message.usage // empty) as $u
					([0,0]; .[0] += ($u.cache_read_input_tokens // 0)
					      | .[1] += (($u.input_tokens // 0) + ($u.cache_creation_input_tokens // 0)))
				| [.[0], add] | @tsv' 2>/dev/null
		); then
			_denom=${_denom%$'\r'}
			if [ "$_cr" -gt 0 ] && [ "$_denom" -gt 0 ]; then
				CACHE_HIT=$(( _cr * 100 / _denom ))
			fi
		else
			log_stamp=""
		fi
	fi
fi


# --- Colors ------------------------------------------------------------------
C='\033[36m' M='\033[35m' G='\033[32m' Y='\033[33m' R='\033[31m'
K='\033[90m' W='\033[1m' D='\033[2m' X='\033[0m'
BR='\033[1;31m' BY='\033[1;33m' BM='\033[1;35m' BC='\033[1;36m'

# --- Icons: ONE style = colour emoji, all wide (2 cells). Never pick one the Nerd Font also has
# (e.g. HIGH VOLTAGE U+26A1): the terminal then draws the font's monochrome glyph. Never a narrow,
# text-default symbol + VS16 (e.g. STOPWATCH U+23F1): squeezed into 1 cell, it renders small.
# Ordered as displayed; keep in sync with statusline.ps1.
# Line 1 WHERE
ICON_DIR="📁"     ICON_GIT="🔀"    ICON_TREE="🌳"
# Line 2 ENGINE
ICON_ACCOUNT="📧" ICON_MODEL="🤖"  ICON_EFFORT="🔥"  ICON_CACHE="🎯"  ICON_CTX="🧠"
# Line 3 STATUS
ICON_COST="💰"    ICON_TIME="⏳"   ICON_LIMIT="🔋"   ICON_AGENT="👤"

# --- Helpers -----------------------------------------------------------------
short_path() {
	local p="${1/#$HOME/~}"
	local s="${p//[^\/]/}"
	if [ "${#s}" -gt 3 ]; then
		local prefix=${p%/*/*/*}
		p="…/${p#"$prefix"/}"
	fi
	DIR_SHORT=$p
}

# 3-tier threshold color: returns RED if val>=hi, YELLOW if >=mid, else GREEN
pct_color() {
	if [ "$1" -ge "$2" ]; then
		color=$R
	elif [ "$1" -ge "$3" ]; then
		color=$Y
	else color=$G; fi
}

fmt_reset() {
	local ts="$1"
	[ -z "$ts" ] && return
	local epoch=""
	if [[ "$ts" =~ ^[0-9]{10}$ ]]; then
		epoch="$ts"
	elif [[ "$ts" =~ ^[0-9]{13}$ ]]; then
		epoch=$((ts / 1000))
	else
		epoch=$(date -j -f "%Y-%m-%dT%H:%M:%SZ" "$ts" +%s 2>/dev/null)
		[ -z "$epoch" ] && epoch=$(date -j -f "%Y-%m-%dT%H:%M:%S" "${ts%Z}" +%s 2>/dev/null)
		[ -z "$epoch" ] && epoch=$(date -d "$ts" +%s 2>/dev/null)
	fi
	[ -z "$epoch" ] && return

	local label
	case "$OSTYPE" in
	darwin*) label=$(date -r "$epoch" "+%Y%m%d %a %H:%M" 2>/dev/null) ;;
	*) label=$(date -d "@$epoch" "+%Y%m%d %a %H:%M" 2>/dev/null) ;;
	esac
	[ -n "$label" ] || return
	if [ "$TODAY" = "${label%% *}" ]; then
		printf '%s' "${label##* }"
	else
		printf '%s' "${label#* }"
	fi
}

# --- Context color (used %) -------------------------------------------------
pct_color "$PCT_USED" 70 40
CTX_C=$color

# --- Effort color ------------------------------------------------------------
case "$EFFORT" in
high) EFFORT_C="$R" ;;
medium) EFFORT_C="$Y" ;;
low) EFFORT_C="$G" ;;
*) EFFORT_C="$D" ;;
esac

# --- Git ---------------------------------------------------------------------
# The index alone can't tell us about unstaged edits or new files, so git is read on a period.
# A changed transcript means the turn went on (its edits): read at once, or the turn's last
# render keeps the old state until the next message.
if [ "$log_stamp" != "$old_log" ] || ! [[ $git_at =~ ^[1-9][0-9]{0,11}$ ]] ||
	[ "$NOW" -lt "$git_at" ] || [ "$((NOW - git_at))" -ge 5 ]; then
	git_at=$NOW
	GIT_PART="" EDITS="" BRANCH="" DIRTY="" AB="" AHEAD=0 BEHIND=0
	DIR_REAL="${DIR/#\~/$HOME}"
	export GIT_OPTIONAL_LOCKS=0
	while IFS= read -r entry; do
		case "$entry" in
		'# branch.head '*) BRANCH=${entry#\# branch.head } ;;
		'# branch.ab '*)
			AHEAD=${entry#*+}
			AHEAD=${AHEAD%% *}
			BEHIND=${entry##*-} ;;
		'#'*) ;;
		*) DIRTY="${R}✱${X}"; break ;;
		esac
	done < <(git -C "$DIR_REAL" status --porcelain=v2 --branch --ahead-behind 2>/dev/null)
	# Bare repositories have a branch but no worktree for status.
	if [ -z "$BRANCH" ] && BRANCH=$(git -C "$DIR_REAL" branch --show-current 2>/dev/null); then
		[ -n "$BRANCH" ] || BRANCH='(detached)'
		read -r BEHIND AHEAD < <(git -C "$DIR_REAL" rev-list --left-right --count '@{u}...HEAD' 2>/dev/null)
	fi
	if [ -n "$BRANCH" ]; then
		[ "${AHEAD:-0}" != 0 ] && AB+=" ${Y}↑${AHEAD}${X}"
		[ "${BEHIND:-0}" != 0 ] && AB+=" ${Y}↓${BEHIND}${X}"
		[ "$BRANCH" = '(detached)' ] && BRANCH=$(git -C "$DIR_REAL" rev-parse --short HEAD 2>/dev/null)
		GIT_PART=" ${M}${ICON_GIT} ${BRANCH}${X}${DIRTY}${AB}"
		if [ -n "$DIRTY" ]; then
			SHORTSTAT=$(git -C "$DIR_REAL" -c diff.autoRefreshIndex=false diff HEAD --shortstat 2>/dev/null)
			if [[ $SHORTSTAT =~ ([0-9]+)\ files?\ changed ]]; then
				EDITS="${K}${BASH_REMATCH[1]}f${X}"
				[[ $SHORTSTAT =~ ([1-9][0-9]*)\ insertions?\(\+\) ]] && EDITS+=" ${G}+${BASH_REMATCH[1]}${X}"
				[[ $SHORTSTAT =~ ([1-9][0-9]*)\ deletions?\(-\) ]] && EDITS+=" ${R}−${BASH_REMATCH[1]}${X}"
			fi
		fi
	fi
fi

# Only the reset labels depend on today's date. Percentages always come from stdin.
reset_key="$TODAY:$TZ:${LC_ALL:-${LC_TIME:-$LANG}}:$RL5_RESET/$RL7_RESET"
if [ "$reset_key" != "$old_reset" ]; then
	time5="" time7=""
	[ -n "$RL5_RESET" ] && time5=$(fmt_reset "$RL5_RESET")
	[ -n "$RL7_RESET" ] && time7=$(fmt_reset "$RL7_RESET")
fi

if [ -n "$cache" ]; then
	next="$cfg_stamp$sep$ACCOUNT$sep$settings_stamp$sep$fallback$sep$log_stamp$sep$CACHE_HIT$sep"
	next+="$git_at$sep$GIT_PART$sep$EDITS$sep$reset_key$sep$time5$sep$time7"
	if [ "$next" != "$record" ]; then
		umask 077
		[ -d "$cache_dir" ] || mkdir -p "$cache_dir" 2>/dev/null
		[ -e "$cache" ] || find "$cache_dir" -maxdepth 1 -type f -name 'sh-*' -mmin +11520 -delete 2>/dev/null
		sum=$(cksum <<<"$key$next" 2>/dev/null) &&
			{ printf '%s\n' "$sum" "$next" >"$cache.$$.tmp"; } 2>/dev/null &&
			mv -f "$cache.$$.tmp" "$cache" 2>/dev/null
	fi
fi

# --- Duration ----------------------------------------------------------------
DUR=""
if [ "$DUR_MS" -gt 0 ]; then
	MINS=$((DUR_MS / 60000))
	SECS=$(((DUR_MS % 60000) / 1000))
	if [ "$MINS" -ge 60 ]; then
		DUR="$((MINS / 60))h$((MINS % 60))m"
	elif [ "$MINS" -gt 0 ]; then
		DUR="${MINS}m"
	else
		DUR="${SECS}s"
	fi
fi

# --- Cost --------------------------------------------------------------------
printf -v COST_FMT '%.2f' "$COST"
printf -v COST_INT '%.0f' "$COST"
if [ "$COST_INT" -ge 5 ]; then COST_C="$BR"; else COST_C="$BY"; fi

# --- Rate-limit segment ------------------------------------------------------
fmt_rl() {
	local label="$1" pct="$2" reset_ts="$3" reset_str="$4"
	[ -z "$pct" ] || [ -z "$reset_ts" ] && return
	printf -v pct '%.0f' "$pct"
	pct_color "$pct" 80 50
	LINE3+="${LINE3:+ }${ICON_LIMIT} ${color}${label} ${pct}%${X}"
	[ -n "$reset_str" ] && LINE3+=" ${K}(${reset_str})${X}"
}

# --- LINE 1: WHERE -----------------------------------------------------------
short_path "$DIR"
LINE1="${C}${ICON_DIR} ${DIR_SHORT}${X}${GIT_PART}"
[ -n "$EDITS" ] && LINE1+=" ${EDITS}"
[ -n "$WORKTREE" ] && LINE1+=" ${BM}${ICON_TREE} ${WORKTREE}${X}"

# --- LINE 2: ENGINE (account · model · effort · cache · ctx) ------------------
LINE2="${BC}${ICON_MODEL} ${MODEL}${X}"
[ -n "$ACCOUNT" ] && LINE2="${M}${ICON_ACCOUNT} ${ACCOUNT}${X} ${LINE2}"
[ -n "$EFFORT" ] && LINE2+=" ${ICON_EFFORT} ${EFFORT_C}${EFFORT}${X}"
if [ -n "$CACHE_HIT" ]; then
	# High hit rate is good — invert the usual thresholds so green = ≥80%.
	if [ "$CACHE_HIT" -ge 80 ]; then
		CACHE_C="$G"
	elif [ "$CACHE_HIT" -ge 50 ]; then
		CACHE_C="$Y"
	else
		CACHE_C="$R"
	fi
	LINE2+=" ${ICON_CACHE} ${CACHE_C}${CACHE_HIT}%${X}"
fi
LINE2+=" ${ICON_CTX} ${CTX_C}${W}${PCT_USED}%${X}"

# --- LINE 3: STATUS (cost · duration · rate limits · agent) ------------------
LINE3=""
[ "$COST_FMT" != "0.00" ] && LINE3+="${COST_C}${ICON_COST} \$${COST_FMT}${X}"
[ -n "$DUR" ] && LINE3+="${LINE3:+ }${K}${ICON_TIME} ${DUR}${X}"
fmt_rl "5h" "$RL5_PCT" "$RL5_RESET" "$time5"
fmt_rl "7d" "$RL7_PCT" "$RL7_RESET" "$time7"
[ -n "$AGENT" ] && LINE3+="${LINE3:+ }${BY}${ICON_AGENT} ${AGENT}${X}"

# --- Emit --------------------------------------------------------------------
echo -e "$LINE1"
echo -e "$LINE2"
[ -n "$LINE3" ] && echo -e "$LINE3"
exit 0
