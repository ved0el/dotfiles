# Popup of the yasb `agents_usage` widget: one tab per account clauth manages, each with its usage
# windows (bar, percentage, reset). No token counts: clauth reports none by day or week (only a live
# rate). Catppuccin Mocha like the rest of the bar, in the layout of its other popups: acrylic,
# 16px gutters, hairline dividers, Segoe UI / Segoe Fluent Icons, a segmented tab row, the accent
# (blue) for the selected tab, a green dot for the active account, yellow / red for high use.
#
# It stays resident, hidden, so a click shows it at once: clauth-status.ps1 starts it (hidden, on
# its timer run) and, on a click, sets the named event `Local\AgentsUsageToggle`, which shows or
# hides it. It shows the copy clauth-status.ps1 keeps, then reads `clauth status --json` (clauth's
# cache: no fetch, no quota) in the background and redraws. It hides on Esc or when it loses the
# focus (a click on the bar does not take it; that click toggles it instead). A newer copy of this
# file on disk makes it hand over to a fresh process at the next click. -ShowNow shows it at start.
param([switch]$ShowNow)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Windows.Forms

# One resident per user session.
$created = $false
$mutex = [Threading.Mutex]::new($true, 'Local\AgentsUsageMenu', [ref]$created)
$toggle = [Threading.EventWaitHandle]::new($false, 'AutoReset', 'Local\AgentsUsageToggle')
if (-not $created) {
    if ($ShowNow) { [void]$toggle.Set() }
    exit 0
}
$started = (Get-Item -LiteralPath $PSCommandPath).LastWriteTimeUtc

$state = Join-Path $HOME '.local/state/clauth-widget'
$cache = Join-Path $state 'status.json'

Add-Type -Namespace ClauthMenu -Name Dwm -MemberDefinition @'
[DllImport("dwmapi.dll")] public static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int value, int size);
[StructLayout(LayoutKind.Sequential)] public struct Margins { public int L, R, T, B; }
[DllImport("dwmapi.dll")] public static extern int DwmExtendFrameIntoClientArea(IntPtr hwnd, ref Margins m);
'@

function Read-Status([switch]$Live) {
    if (-not $Live -and (Test-Path -LiteralPath $cache)) {
        try { return Get-Content -LiteralPath $cache -Raw | ConvertFrom-Json -DateKind String } catch { }
    }
    $raw = (& clauth status --json 2>$null) -join "`n"
    if ($LASTEXITCODE -ne 0 -or -not $raw) { return $null }
    $raw | ConvertFrom-Json -DateKind String
}

# --- Catppuccin Mocha -------------------------------------------------------------------------
$conv = [Windows.Media.BrushConverter]::new()
function Brush([string]$c) { $conv.ConvertFromString($c) }
$m = @{
    base = Brush '#E61E1E2E'   # base at 90%, over the acrylic backdrop
    mantle = Brush '#181825'; crust = Brush '#11111B'
    surface0 = Brush '#313244'; surface1 = Brush '#45475A'
    overlay1 = Brush '#7F849C'; subtext0 = Brush '#A6ADC8'; text = Brush '#CDD6F4'
    blue = Brush '#89B4FA'; yellow = Brush '#F9E2AF'; red = Brush '#F38BA8'; green = Brush '#A6E3A1'
}
$clear = [Windows.Media.Brushes]::Transparent
$ui = [Windows.Media.FontFamily]::new('Segoe UI')
$icons = [Windows.Media.FontFamily]::new('Segoe Fluent Icons')

function Text($s, $size, $brush, [switch]$Bold) {
    $t = [Windows.Controls.TextBlock]::new()
    $t.Text = $s; $t.FontFamily = $ui; $t.FontSize = $size; $t.Foreground = $brush
    if ($Bold) { $t.FontWeight = [Windows.FontWeights]::SemiBold }
    $t
}
function Level($pct) { if ($null -eq $pct) { 'low' } elseif ($pct -ge 80) { 'high' } elseif ($pct -ge 50) { 'medium' } else { 'low' } }
function LevelBrush($lvl, $low) { switch ($lvl) { 'high' { $m.red } 'medium' { $m.yellow } default { $low } } }
function Get-Title($label) {
    switch -Regex ($label) {
        '^5h$' { '5-Hour'; break }
        '^7d$' { '7-Day'; break }
        '^7d (.+)$' { (Get-Culture).TextInfo.ToTitleCase($Matches[1]) + ' Weekly'; break }
        default { $label }
    }
}
function Get-ResetText([string]$iso, [switch]$Relative) {
    if (-not $iso) { return 'Reset time unknown' }
    $t = [DateTimeOffset]::Parse($iso, [Globalization.CultureInfo]::InvariantCulture).LocalDateTime
    $left = $t - (Get-Date)
    if ($Relative -and $left.TotalDays -lt 1) {
        if ($left.TotalMinutes -lt 1) { return 'Resets now' }
        return 'Resets in ' + $(if ($left.Hours -gt 0) { '{0}h {1}m' -f $left.Hours, $left.Minutes } else { '{0}m' -f $left.Minutes })
    }
    'Resets on ' + $t.ToString('ddd, MMM d @ h:mm tt', [Globalization.CultureInfo]::InvariantCulture)
}
function With-Gutter($child, [switch]$Divider, $top = 14, $bottom = 14) {
    $b = [Windows.Controls.Border]::new()
    $b.Padding = "16,$top,16,$bottom"; $b.Child = $child
    if ($Divider) { $b.BorderBrush = $m.surface0; $b.BorderThickness = '0,1,0,0' }
    $b
}

function New-Footer($left, $right) {
    $d = [Windows.Controls.DockPanel]::new()
    [Windows.Controls.DockPanel]::SetDock($left, 'Left'); [void]$d.Children.Add($left)
    $right.HorizontalAlignment = 'Right'; $right.VerticalAlignment = 'Center'; [void]$d.Children.Add($right)
    $d
}

function New-Section($w) {
    $pct = if ($null -ne $w.utilization_pct) { [double]$w.utilization_pct } else { $null }
    $lvl = Level $pct
    $panel = [Windows.Controls.StackPanel]::new()
    [void]$panel.Children.Add((Text (Get-Title $w.label) 11 $m.overlay1 -Bold))
    # A 4px track with a rounded fill.
    $grid = [Windows.Controls.Grid]::new(); $grid.Height = 4; $grid.Margin = '0,8,0,6'
    $bg = [Windows.Controls.Border]::new(); $bg.Background = $m.surface0; $bg.CornerRadius = 2
    [void]$grid.Children.Add($bg)
    if ($null -ne $pct -and $pct -gt 0) {
        $c1 = [Windows.Controls.ColumnDefinition]::new(); $c1.Width = [Windows.GridLength]::new([math]::Min($pct, 100), 'Star')
        $c2 = [Windows.Controls.ColumnDefinition]::new(); $c2.Width = [Windows.GridLength]::new([math]::Max(100 - $pct, 0), 'Star')
        $grid.ColumnDefinitions.Add($c1); $grid.ColumnDefinitions.Add($c2)
        [Windows.Controls.Grid]::SetColumnSpan($bg, 2)
        $fill = [Windows.Controls.Border]::new(); $fill.CornerRadius = 2; $fill.Background = LevelBrush $lvl $m.blue
        [void]$grid.Children.Add($fill)
    }
    [void]$panel.Children.Add($grid)
    $value = if ($null -eq $pct) { [string][char]0x221E } else { '{0:0}%' -f $pct }
    $reset = if ($null -eq $pct) { 'No limit' } else { Get-ResetText $w.resets_at -Relative:($w.label -eq '5h') }
    [void]$panel.Children.Add((New-Footer (Text $value 13 (LevelBrush $lvl $m.text) -Bold) (Text $reset 11 $m.subtext0)))
    $panel
}

# --- window ----------------------------------------------------------------------------------
$win = [Windows.Window]::new()
$win.WindowStyle = 'None'; $win.ResizeMode = 'NoResize'; $win.ShowInTaskbar = $false; $win.Topmost = $true
$win.SizeToContent = 'Height'; $win.Width = 360; $win.Background = $clear; $win.Title = 'Agents Usage'
$win.WindowStartupLocation = 'Manual'; $win.Left = -10000; $win.Top = -10000
$root = [Windows.Controls.Border]::new(); $root.Background = $m.base
$win.Content = $root
$body = [Windows.Controls.StackPanel]::new(); $root.Child = $body

$script:status = Read-Status
$script:selected = $null

function New-IconButton($glyph, $tip, $onClick) {
    $btn = [Windows.Controls.Button]::new()
    $btn.Content = $glyph; $btn.FontFamily = $icons; $btn.FontSize = 13; $btn.Foreground = $m.text
    $btn.Width = 28; $btn.Height = 28; $btn.Cursor = 'Hand'; $btn.ToolTip = $tip
    $btn.Template = [Windows.Markup.XamlReader]::Parse(@'
<ControlTemplate xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
                 xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" TargetType="Button">
  <Border x:Name="b" Background="#313244" CornerRadius="6">
    <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
  </Border>
  <ControlTemplate.Triggers>
    <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="b" Property="Background" Value="#45475A"/></Trigger>
  </ControlTemplate.Triggers>
</ControlTemplate>
'@)
    $btn.Add_Click($onClick)
    $btn
}

function Render {
    $body.Children.Clear()
    $head = [Windows.Controls.DockPanel]::new()
    $btn = New-IconButton ([string][char]0xE72C) 'Refresh' { Start-LiveRead }
    [Windows.Controls.DockPanel]::SetDock($btn, 'Right'); [void]$head.Children.Add($btn)
    $title = Text 'Agents Usage' 14 $m.text -Bold; $title.VerticalAlignment = 'Center'
    [void]$head.Children.Add($title)
    [void]$body.Children.Add((With-Gutter $head -top 14 -bottom 10))

    $profiles = @($script:status.profiles)
    if (-not $profiles) {
        [void]$body.Children.Add((With-Gutter (Text 'clauth reports no account.' 12 $m.subtext0) -Divider))
        return
    }
    if (-not ($profiles.name -contains $script:selected)) {
        $script:selected = (@($profiles | Where-Object { $_.active -and $_.harness -eq 'claude' }) + $profiles)[0].name
    }

    # One tab per account; the active Claude account carries a green dot.
    $seg = [Windows.Controls.Border]::new()
    $seg.Background = $m.mantle; $seg.BorderBrush = $m.surface0; $seg.BorderThickness = 1
    $seg.CornerRadius = 6; $seg.Padding = 2
    $grid = [Windows.Controls.Primitives.UniformGrid]::new(); $grid.Rows = 1; $seg.Child = $grid
    foreach ($p in $profiles) {
        $on = $p.name -eq $script:selected
        $tab = [Windows.Controls.Border]::new(); $tab.CornerRadius = 4; $tab.Padding = '6,4,6,4'; $tab.Cursor = 'Hand'
        $tab.Background = if ($on) { $m.blue } else { $clear }
        $t = Text $p.name 12 $(if ($on) { $m.crust } else { $m.subtext0 }) -Bold
        $t.TextTrimming = 'CharacterEllipsis'
        $row = [Windows.Controls.StackPanel]::new(); $row.Orientation = 'Horizontal'; $row.HorizontalAlignment = 'Center'
        if ($p.active -and $p.harness -eq 'claude') {
            # The active account: a green dot before its name, ringed dark on the selected (blue) tab.
            $ck = [Windows.Shapes.Ellipse]::new(); $ck.Width = 7; $ck.Height = 7; $ck.Fill = $m.green
            if ($on) { $ck.Stroke = $m.crust; $ck.StrokeThickness = 1.5; $ck.Width = 9; $ck.Height = 9 }
            $ck.Margin = '0,0,6,0'; $ck.VerticalAlignment = 'Center'
            [void]$row.Children.Add($ck)
        }
        [void]$row.Children.Add($t); $tab.Child = $row
        $tab.Tag = $p.name; $tab.ToolTip = $p.name
        $tab.Add_MouseLeftButtonUp({ param($s) $script:selected = $s.Tag; Render })
        if (-not $on) {
            $tab.Add_MouseEnter({ param($s) $s.Background = $m.surface0 })
            $tab.Add_MouseLeave({ param($s) $s.Background = $clear })
        }
        [void]$grid.Children.Add($tab)
    }
    [void]$body.Children.Add((With-Gutter $seg -top 0 -bottom 10))

    $p = @($profiles | Where-Object { $_.name -eq $script:selected })[0]
    $facts = @($p.tier, $p.harness) + $(if ($p.active) { 'active' }) + $(if ($p.has_live_session) { 'in use' })
    $sep = '  ' + [char]0x00B7 + '  '
    $info = Text (($facts | Where-Object { $_ }) -join $sep) 12 $m.subtext0 -Bold
    if ($p.auth_status -and $p.auth_status -ne 'ok') { $info.Text += $sep + 'sign-in: ' + $p.auth_status; $info.Foreground = $m.red }
    elseif ($p.stale) { $info.Text += $sep + 'stale'; $info.Foreground = $m.yellow }
    [void]$body.Children.Add((With-Gutter $info -top 0 -bottom 12))

    $windows = @($p.windows)
    if (-not $windows) { $windows = @([pscustomobject]@{ label = 'Usage'; utilization_pct = $null; resets_at = $null }) }
    foreach ($w in $windows) { [void]$body.Children.Add((With-Gutter (New-Section $w) -Divider)) }

}

# Live read: `clauth status --json` in its own process, picked up by the poll below; the popup
# never waits for it.
$script:live = $null
function Start-LiveRead {
    if ($script:live -and -not $script:live.HasExited) { return }
    $psi = [Diagnostics.ProcessStartInfo]::new('clauth', 'status --json')
    $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true; $psi.RedirectStandardOutput = $true
    $psi.StandardOutputEncoding = [Text.Encoding]::UTF8
    try { $script:live = [Diagnostics.Process]::Start($psi); $script:liveOut = $script:live.StandardOutput.ReadToEndAsync() } catch { $script:live = $null }
}

$script:hiddenAt = [datetime]::MinValue
function Hide-Menu { if ($win.IsVisible) { $win.Hide(); $script:hiddenAt = Get-Date } }
function Show-Menu {
    $s = Read-Status; if ($s) { $script:status = $s }
    if (-not $script:status) { return }
    Render
    $win.Show()
    $win.UpdateLayout()
    # Under the click, kept on the screen, just below the bar (the work area's top).
    $pt = [Windows.Forms.Cursor]::Position
    $scr = [Windows.Forms.Screen]::FromPoint($pt)
    $k = [Windows.PresentationSource]::FromVisual($win).CompositionTarget.TransformFromDevice.M11
    $wa = $scr.WorkingArea
    $x = [math]::Min([math]::Max($pt.X - $win.ActualWidth / $k / 2, $wa.Left + 8), $wa.Right - $win.ActualWidth / $k - 8)
    $win.Left = $x * $k; $win.Top = ($wa.Top + 6) * $k
    [void]$win.Activate()
    Start-LiveRead
}

$win.Add_SourceInitialized({
    $h = [Windows.Interop.WindowInteropHelper]::new($win).Handle
    [Windows.Interop.HwndSource]::FromHwnd($h).CompositionTarget.BackgroundColor = [Windows.Media.Colors]::Transparent
    $mg = [ClauthMenu.Dwm+Margins]@{ L = -1; R = -1; T = -1; B = -1 }
    [void][ClauthMenu.Dwm]::DwmExtendFrameIntoClientArea($h, [ref]$mg)
    $v = 1; [void][ClauthMenu.Dwm]::DwmSetWindowAttribute($h, 20, [ref]$v, 4)   # dark mode
    $v = 3; [void][ClauthMenu.Dwm]::DwmSetWindowAttribute($h, 38, [ref]$v, 4)   # acrylic backdrop
    $v = 3; [void][ClauthMenu.Dwm]::DwmSetWindowAttribute($h, 33, [ref]$v, 4)   # small round corners
})
$win.Add_Deactivated({ Hide-Menu })
$win.Add_Closing({ param($s, $e) $e.Cancel = $true; Hide-Menu })
$win.Add_KeyDown({ param($s, $e) if ($e.Key -eq 'Escape') { Hide-Menu } })

# Poll the toggle event and the live read (cheap: a wait with no timeout every 50 ms).
$tick = [Windows.Threading.DispatcherTimer]::new()
$tick.Interval = [TimeSpan]::FromMilliseconds(50)
$tick.Add_Tick({
    if ($toggle.WaitOne(0)) {
        if ($win.IsVisible) { Hide-Menu }
        elseif (((Get-Date) - $script:hiddenAt).TotalMilliseconds -gt 400) {
            if ((Get-Item -LiteralPath $PSCommandPath).LastWriteTimeUtc -gt $started) {
                # A newer script: hand over to a fresh process, which shows itself.
                $mutex.ReleaseMutex(); $mutex.Dispose()
                Start-Process -FilePath (Get-Process -Id $PID).Path -WindowStyle Hidden -ArgumentList @(
                    '-NoLogo', '-NoProfile', '-NonInteractive', '-File', $PSCommandPath, '-ShowNow')
                [Windows.Threading.Dispatcher]::CurrentDispatcher.InvokeShutdown(); return
            }
            Show-Menu
        }
    }
    if ($script:live -and $script:live.HasExited) {
        try {
            $raw = $script:liveOut.Result
            if ($script:live.ExitCode -eq 0 -and $raw) {
                $script:status = $raw | ConvertFrom-Json -DateKind String
                if ($win.IsVisible) { Render }
            }
        } catch { }
        $script:live.Dispose(); $script:live = $null
    }
})
$tick.Start()

# Build the window once, off screen, so the first click only has to show it.
$win.Show(); $win.Hide()
if ($ShowNow) { Show-Menu }
[Windows.Threading.Dispatcher]::Run()
