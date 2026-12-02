# Popup of the yasb `clauth` widget (left click): one tab per account clauth manages, each with its
# usage windows (bar, percentage, reset). Same design language as the bar's other popups
# (styles.css "control-center" rules): acrylic rgba(32,32,32,.6), 16px gutters, hairline dividers,
# Segoe UI / Segoe Fluent Icons, #47AFF5 for the active choice, yellow / pink for high use.
# Data: the copy clauth-status.ps1 keeps (instant), refreshed from `clauth status --json` (clauth's
# cache: no fetch, no quota) by the header's refresh button. Closes when it loses focus or on Esc;
# a click on the widget while it is open only closes it (the click itself takes the focus away).
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Windows.Forms

$state = Join-Path $HOME '.local/state/clauth-widget'
$cache = Join-Path $state 'status.json'
$closed = Join-Path $state 'menu-closed'
# The click that closed the popup also starts this script: within a moment of that close, stay shut.
if ((Test-Path -LiteralPath $closed) -and ((Get-Date) - (Get-Item -LiteralPath $closed).LastWriteTime).TotalSeconds -lt 1.5) { exit 0 }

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

# --- look ------------------------------------------------------------------------------------
$conv = [Windows.Media.BrushConverter]::new()
function Brush([string]$c) { $conv.ConvertFromString($c) }
$white = Brush '#FFFFFF'; $dim = Brush '#80FFFFFF'; $soft = Brush '#99FFFFFF'
$line = Brush '#1AFFFFFF'; $track = Brush '#1AFFFFFF'
$accent = Brush '#47AFF5'; $yellow = Brush '#FCE100'; $pink = Brush '#FF99A4'
$ui = [Windows.Media.FontFamily]::new('Segoe UI')
$icons = [Windows.Media.FontFamily]::new('Segoe Fluent Icons')

function Text($s, $size, $brush, [switch]$Bold) {
    $t = [Windows.Controls.TextBlock]::new()
    $t.Text = $s; $t.FontFamily = $ui; $t.FontSize = $size; $t.Foreground = $brush
    if ($Bold) { $t.FontWeight = [Windows.FontWeights]::SemiBold }
    $t
}
function Level($pct) { if ($null -eq $pct) { 'low' } elseif ($pct -ge 80) { 'high' } elseif ($pct -ge 50) { 'medium' } else { 'low' } }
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

function New-Section($w) {
    $pct = if ($null -ne $w.utilization_pct) { [double]$w.utilization_pct } else { $null }
    $lvl = Level $pct
    $panel = [Windows.Controls.StackPanel]::new()
    [void]$panel.Children.Add((Text (Get-Title $w.label) 11 $dim -Bold))
    # Progress bar: a 4px track with a rounded fill, like the bar's other popups.
    $grid = [Windows.Controls.Grid]::new(); $grid.Height = 4; $grid.Margin = '0,8,0,6'
    $bg = [Windows.Controls.Border]::new(); $bg.Background = $track; $bg.CornerRadius = 2
    [void]$grid.Children.Add($bg)
    if ($null -ne $pct -and $pct -gt 0) {
        $c1 = [Windows.Controls.ColumnDefinition]::new(); $c1.Width = [Windows.GridLength]::new([math]::Min($pct, 100), 'Star')
        $c2 = [Windows.Controls.ColumnDefinition]::new(); $c2.Width = [Windows.GridLength]::new([math]::Max(100 - $pct, 0), 'Star')
        $grid.ColumnDefinitions.Add($c1); $grid.ColumnDefinitions.Add($c2)
        [Windows.Controls.Grid]::SetColumnSpan($bg, 2)
        $fill = [Windows.Controls.Border]::new(); $fill.CornerRadius = 2
        $fill.Background = switch ($lvl) { 'high' { $pink } 'medium' { $yellow } default { $accent } }
        [void]$grid.Children.Add($fill)
    }
    [void]$panel.Children.Add($grid)
    $foot = [Windows.Controls.DockPanel]::new()
    $value = if ($null -eq $pct) { [string][char]0x221E } else { '{0:0}%' -f $pct }
    $pt = Text $value 13 $(switch ($lvl) { 'high' { $pink } 'medium' { $yellow } default { $white } }) -Bold
    [Windows.Controls.DockPanel]::SetDock($pt, 'Left'); [void]$foot.Children.Add($pt)
    $reset = if ($null -eq $pct) { 'No limit' } else { Get-ResetText $w.resets_at -Relative:($w.label -eq '5h') }
    $rt = Text $reset 11 $dim; $rt.HorizontalAlignment = 'Right'; $rt.VerticalAlignment = 'Center'
    [void]$foot.Children.Add($rt)
    [void]$panel.Children.Add($foot)
    $panel
}

function With-Gutter($child, [switch]$Divider, $top = 14, $bottom = 14) {
    $b = [Windows.Controls.Border]::new()
    $b.Padding = "16,$top,16,$bottom"; $b.Child = $child
    if ($Divider) { $b.BorderBrush = $line; $b.BorderThickness = '0,1,0,0' }
    $b
}

# --- window ----------------------------------------------------------------------------------
$win = [Windows.Window]::new()
$win.WindowStyle = 'None'; $win.ResizeMode = 'NoResize'; $win.ShowInTaskbar = $false; $win.Topmost = $true
$win.SizeToContent = 'Height'; $win.Width = 360; $win.Background = [Windows.Media.Brushes]::Transparent
$win.WindowStartupLocation = 'Manual'; $win.Left = -10000; $win.Top = -10000
$root = [Windows.Controls.Border]::new(); $root.Background = Brush '#99202020'
$win.Content = $root
$body = [Windows.Controls.StackPanel]::new(); $root.Child = $body

$script:status = Read-Status
$script:selected = $null

function Render {
    $body.Children.Clear()
    # Header: title + refresh.
    $head = [Windows.Controls.DockPanel]::new()
    $btn = [Windows.Controls.Button]::new()
    $btn.Content = [string][char]0xE72C; $btn.FontFamily = $icons; $btn.FontSize = 13
    $btn.Width = 28; $btn.Height = 28; $btn.Foreground = Brush '#CCFFFFFF'; $btn.Cursor = 'Hand'
    $btn.Template = [Windows.Markup.XamlReader]::Parse(@'
<ControlTemplate xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" TargetType="Button">
  <Border x:Name="b" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" Background="#0FFFFFFF" CornerRadius="6">
    <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
  </Border>
  <ControlTemplate.Triggers>
    <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="b" Property="Background" Value="#1FFFFFFF"/></Trigger>
  </ControlTemplate.Triggers>
</ControlTemplate>
'@)
    $btn.ToolTip = 'Refresh'
    $btn.Add_Click({ $s = Read-Status -Live; if ($s) { $script:status = $s }; Render })
    [Windows.Controls.DockPanel]::SetDock($btn, 'Right'); [void]$head.Children.Add($btn)
    $title = Text 'Claude accounts' 14 $white -Bold; $title.VerticalAlignment = 'Center'
    [void]$head.Children.Add($title)
    [void]$body.Children.Add((With-Gutter $head -top 14 -bottom 10))

    $profiles = @($script:status.profiles)
    if (-not $profiles) {
        [void]$body.Children.Add((With-Gutter (Text 'clauth reports no account.' 12 $soft) -Divider))
        return
    }
    if (-not ($profiles.name -contains $script:selected)) {
        $script:selected = (@($profiles | Where-Object { $_.active -and $_.harness -eq 'claude' }) + $profiles)[0].name
    }

    # Tabs: one per account, the segmented style of the bar's period toggles.
    $seg = [Windows.Controls.Border]::new()
    $seg.Background = Brush '#0FFFFFFF'; $seg.BorderBrush = Brush '#14FFFFFF'; $seg.BorderThickness = 1
    $seg.CornerRadius = 6; $seg.Padding = 2
    $grid = [Windows.Controls.Primitives.UniformGrid]::new(); $grid.Rows = 1; $seg.Child = $grid
    foreach ($p in $profiles) {
        $on = $p.name -eq $script:selected
        $tab = [Windows.Controls.Border]::new(); $tab.CornerRadius = 4; $tab.Padding = '6,4,6,4'; $tab.Cursor = 'Hand'
        $tab.Background = if ($on) { $accent } else { [Windows.Media.Brushes]::Transparent }
        $label = $p.name + $(if ($p.active) { ' ' + [char]0x25CF })
        $t = Text $label 12 $(if ($on) { Brush '#000000' } else { Brush '#B3FFFFFF' }) -Bold
        $t.HorizontalAlignment = 'Center'; $t.TextTrimming = 'CharacterEllipsis'; $tab.Child = $t
        $tab.Tag = $p.name; $tab.ToolTip = $p.name
        $tab.Add_MouseLeftButtonUp({ param($s) $script:selected = $s.Tag; Render })
        if (-not $on) {
            $tab.Add_MouseEnter({ param($s) $s.Background = Brush '#14FFFFFF' })
            $tab.Add_MouseLeave({ param($s) $s.Background = [Windows.Media.Brushes]::Transparent })
        }
        [void]$grid.Children.Add($tab)
    }
    [void]$body.Children.Add((With-Gutter $seg -top 0 -bottom 10))

    $p = @($profiles | Where-Object { $_.name -eq $script:selected })[0]
    $facts = @($p.tier, $p.harness) + $(if ($p.active) { 'active' }) + $(if ($p.has_live_session) { 'in use' })
    $info = Text (($facts | Where-Object { $_ }) -join ('  ' + [char]0x00B7 + '  ')) 12 $soft -Bold
    if ($p.auth_status -and $p.auth_status -ne 'ok') { $info.Text += '  ' + [char]0x00B7 + '  sign-in: ' + $p.auth_status; $info.Foreground = $pink }
    elseif ($p.stale) { $info.Text += '  ' + [char]0x00B7 + '  stale'; $info.Foreground = $yellow }
    [void]$body.Children.Add((With-Gutter $info -top 0 -bottom 12))

    $windows = @($p.windows)
    if (-not $windows) { $windows = @([pscustomobject]@{ label = 'Usage'; utilization_pct = $null; resets_at = $null }) }
    foreach ($w in $windows) { [void]$body.Children.Add((With-Gutter (New-Section $w) -Divider)) }
}

if (-not $script:status) { exit 0 }
Render

$win.Add_SourceInitialized({
    $h = [Windows.Interop.WindowInteropHelper]::new($win).Handle
    [Windows.Interop.HwndSource]::FromHwnd($h).CompositionTarget.BackgroundColor = [Windows.Media.Colors]::Transparent
    $m = [ClauthMenu.Dwm+Margins]@{ L = -1; R = -1; T = -1; B = -1 }
    [void][ClauthMenu.Dwm]::DwmExtendFrameIntoClientArea($h, [ref]$m)
    $v = 1; [void][ClauthMenu.Dwm]::DwmSetWindowAttribute($h, 20, [ref]$v, 4)   # dark mode
    $v = 3; [void][ClauthMenu.Dwm]::DwmSetWindowAttribute($h, 38, [ref]$v, 4)   # acrylic backdrop
    $v = 3; [void][ClauthMenu.Dwm]::DwmSetWindowAttribute($h, 33, [ref]$v, 4)   # small round corners
})
$win.Add_ContentRendered({
    # Under the click, right edge kept on the screen, just below the bar (the work area's top).
    $pt = [Windows.Forms.Cursor]::Position
    $scr = [Windows.Forms.Screen]::FromPoint($pt)
    $k = [Windows.PresentationSource]::FromVisual($win).CompositionTarget.TransformFromDevice.M11
    $wa = $scr.WorkingArea
    $x = [math]::Min([math]::Max($pt.X - $win.ActualWidth / $k / 2, $wa.Left + 8), $wa.Right - $win.ActualWidth / $k - 8)
    $win.Left = $x * $k; $win.Top = ($wa.Top + 6) * $k
    $win.Activate() | Out-Null
})
$win.Add_Deactivated({
    try { [void][IO.Directory]::CreateDirectory($state); [IO.File]::WriteAllText($closed, '') } catch { }
    $win.Close()
})
$win.Add_KeyDown({ param($s, $e) if ($e.Key -eq 'Escape') { $win.Close() } })
[void]$win.ShowDialog()
