# SessionStart hook (curated in .chezmoitemplates/claude-settings.json, `startup` only): tell
# Claude when this machine's working-rules review is due: 30 days after the last one, or sooner
# once ECC has learned 5 new instincts. Plain stdout of a SessionStart hook becomes context, so
# print nothing while it is not due. The nvd-rules-review skill writes the stamp. Keep in sync
# with nvd-rules-review-due.sh.
if ($env:CLAUDE_CODE_SESSION_ATTENDED -eq '0') { exit 0 }  # agent-team teammate: the lead gets it
$stamp = Get-Item -LiteralPath (Join-Path $HOME '.local/state/nvd-rules-review/last-review') -ErrorAction SilentlyContinue
$h = Join-Path $HOME '.local/share/ecc-homunculus'
$new = 0
if ($stamp) {
  $new = @(Get-ChildItem (Join-Path $h 'projects/*/instincts/personal'), (Join-Path $h 'instincts/personal') -File -ErrorAction SilentlyContinue |
    Where-Object LastWriteTime -gt $stamp.LastWriteTime).Count
  if ($stamp.LastWriteTime -gt (Get-Date).AddDays(-30) -and $new -lt 5) { exit 0 }
}
$last = if ($stamp) { $stamp.LastWriteTime.ToString('yyyy-MM-dd') } else { 'never' }
"The working-rules review is due on this machine (last review: $last; new ECC instincts since then: $new). At the end of your first reply, offer it in one line; run the nvd-rules-review skill only if the user agrees. In a session with no user present (background, headless or scheduled), ignore this."
exit 0
