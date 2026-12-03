# PreToolUse hook (curated in .chezmoitemplates/claude-settings.json, Windows only; its `if` runs it only
# for a command that starts with wsl, so not for a full path to wsl.exe): deny a wsl call that hands a
# `$` to the distro's default shell.
# Without -e/--exec, wsl.exe gives its command line to that shell, and the quotes typed in Bash or
# PowerShell do not survive the Windows command line, so the default shell expands every `$` before an
# inner `sh -c` sees it. Silent otherwise; any failure of its own = exit 0.
$reason = "wsl without -e/--exec hands its command line to the distro's default shell, and the quotes " +
    "typed here do not survive the Windows command line: that shell expands every `$ first, so an inner " +
    "sh -c '... `$f ...' sees it empty. Use --exec: wsl.exe -d <distro> --exec sh -c '<script>', or write " +
    "the script to a file and run wsl.exe -d <distro> --exec sh <file>."
$withValue = '-d', '--distribution', '-u', '--user', '--cd', '--shell-type', '--distribution-id'
$sep = '^[;&|(){}\r\n]$'

try {
    $cmd = "$(([Console]::In.ReadToEnd() | ConvertFrom-Json).tool_input.command)"
    # Words are runs of quoted parts and plain characters; a separator ends a command.
    $words = @([regex]::Matches($cmd, '(?:''[^'']*''|"(?:\\.|`.|[^"\\`])*"|[^\s;&|(){}''"])+|[;&|(){}\r\n]') |
        ForEach-Object { $_.Value })
    for ($i = 0; $i -lt $words.Count; $i++) {
        $k = $i - 1  # NAME=value words before a command (MSYS_NO_PATHCONV=1 wsl ...) keep it at the start
        while ($k -ge 0 -and $words[$k] -match '^[A-Za-z_]\w*=') { $k-- }
        $atStart = $k -lt 0 -or $words[$k] -match $sep
        if (-not $atStart -or $words[$i].Trim('"', "'") -notmatch '^(?:.*[\\/])?wsl(?:\.exe)?$') { continue }
        $rest = $null; $exec = $false
        for ($j = $i + 1; $j -lt $words.Count -and $words[$j] -notmatch $sep; $j++) {
            $t = $words[$j]
            if ($null -ne $rest) { $rest += " $t" }
            elseif ($t -ceq '-e' -or $t -eq '--exec') { $exec = $true; break }
            elseif ($t -eq '--') { $rest = '' }
            elseif ($withValue -contains $t) { $j++ }
            elseif ($t -eq '--system') { }
            elseif ($t.StartsWith('-')) { break }  # a management call (--list, --terminate, ...) runs no shell
            else { $rest = $t }
        }
        if (-not $exec -and $rest -and $rest.Contains('$')) {
            $out = @{ hookSpecificOutput = @{ hookEventName = 'PreToolUse'; permissionDecision = 'deny'
                    permissionDecisionReason = $reason } }
            [Console]::Out.Write(($out | ConvertTo-Json -Compress -Depth 4) + "`n")
            exit 0
        }
    }
} catch { }
exit 0
