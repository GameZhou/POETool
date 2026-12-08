# SPDX-License-Identifier: GPL-3.0-only
# Only operate on the one PoE2 entry in the workshop's private PoeCharm profile.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class CharmWindow {
    [StructLayout(LayoutKind.Sequential)] public struct Point { public int X, Y; }
    [DllImport("user32")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32")] public static extern IntPtr WindowFromPoint(Point point);
    [DllImport("user32")] public static extern bool SetWindowPos(IntPtr window, IntPtr after, int x, int y, int w, int h, uint flags);
    [DllImport("user32")] public static extern bool IsIconic(IntPtr window);
    [DllImport("user32")] public static extern bool ShowWindow(IntPtr window, int command);
    [DllImport("user32")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32")] public static extern bool GetCursorPos(out Point point);
    [DllImport("user32")] public static extern void mouse_event(uint flags, int x, int y, int data, UIntPtr extra);
}
'@
[void][CharmWindow]::SetThreadDpiAwarenessContext([IntPtr](-4))
function Invoke-LegacyStart($window, $row) {
    $r = $row.Current.BoundingRectangle
    if ($r.Height -le 0 -or $r.Width -le 3 * $r.Height) { return $false }
    # The right-hand control is centred 0.62 row heights in from the edge.
    $p = New-Object CharmWindow+Point
    $p.X = [int]($r.Right - 0.62 * $r.Height)
    $p.Y = [int]($r.Top + 0.5 * $r.Height)
    [void][CharmWindow]::SetWindowPos($window, [IntPtr](-1), 0,0,0,0,19)
    try {
        if ([CharmWindow]::WindowFromPoint($p) -ne $window) { return $false }
        $old = New-Object CharmWindow+Point
        $now = New-Object CharmWindow+Point
        if (![CharmWindow]::GetCursorPos([ref]$old) -or ![CharmWindow]::SetCursorPos($p.X,$p.Y)) { return $false }
        try {
            Start-Sleep -Milliseconds 80
            if (![CharmWindow]::GetCursorPos([ref]$now) -or $now.X -ne $p.X -or $now.Y -ne $p.Y -or
                [CharmWindow]::WindowFromPoint($now) -ne $window) { return $false }
            [CharmWindow]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero)
            [CharmWindow]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
            Start-Sleep -Milliseconds 80
        } finally {
            if ([CharmWindow]::GetCursorPos([ref]$now) -and $now.X -eq $p.X -and $now.Y -eq $p.Y) {
                [void][CharmWindow]::SetCursorPos($old.X,$old.Y)
            }
        }
        return $true
    } finally { [void][CharmWindow]::SetWindowPos($window, [IntPtr](-2), 0,0,0,0,19) }
}
$process = Get-Process -Id ([int]$env:WORKSHOP_POECHARM_PID)
$scope = [System.Windows.Automation.TreeScope]::Descendants
$all = [System.Windows.Automation.Condition]::TrueCondition
$timer = [Diagnostics.Stopwatch]::StartNew()
while ($timer.Elapsed.TotalSeconds -lt 20 -and !$process.HasExited) {
    $process.Refresh()
    $window = $process.MainWindowHandle
    if ($window -ne 0) {
        if ([CharmWindow]::IsIconic($window)) { [void][CharmWindow]::ShowWindow($window,9) }
        $root = [System.Windows.Automation.AutomationElement]::FromHandle($window)
        $controls = $root.FindAll($scope, $all)
        $launch = @($controls | Where-Object { $_.Current.AutomationId -like '*.launchBtn' -and $_.Current.IsEnabled })
        if ($launch.Count -eq 1) {
            $launch[0].GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
            exit 0
        }
        # Qt 3.6 paints its launch action inside the single version row.
        if ($process.MainWindowTitle -match 'Version:\s*3\.6\.') {
            $list = $controls | Where-Object { $_.Current.AutomationId -like '*.tab.listWidget' } | Select-Object -First 1
            if ($list) {
                $rows = @($list.FindAll([System.Windows.Automation.TreeScope]::Children, $all) | Where-Object {
                    $_.Current.ControlType.ProgrammaticName -eq 'ControlType.ListItem' -and !$_.Current.IsOffscreen })
                if ($rows.Count -eq 1 -and (Invoke-LegacyStart $window $rows[0])) { exit 0 }
            }
        }
    }
    Start-Sleep -Milliseconds 200
}
exit 1
