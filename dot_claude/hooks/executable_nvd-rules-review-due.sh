#!/bin/sh
# SessionStart hook (curated in .chezmoitemplates/claude-settings.json, `startup` only): tell
# Claude when this machine's working-rules review is due: 30 days after the last one. Plain
# stdout of a SessionStart hook becomes context, so print nothing while it is not due. The nvd-rules-review skill writes the stamp. Keep in sync
# with nvd-rules-review-due.ps1.
[ "${CLAUDE_CODE_SESSION_ATTENDED:-}" = 0 ] && exit 0 # agent-team teammate: the lead gets it
stamp="$HOME/.local/state/nvd-rules-review/last-review"
last=never
if [ -f "$stamp" ]; then
  [ -z "$(find "$stamp" -mtime +29)" ] && exit 0
  last=$(date -r "$stamp" +%F 2>/dev/null || echo unknown)
fi
echo "The working-rules review is due on this machine (last review: $last). At the end of your first reply, offer it in one line; run the nvd-rules-review skill only if the user agrees. In a session with no user present (background, headless or scheduled), ignore this."
