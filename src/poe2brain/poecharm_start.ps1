# SPDX-License-Identifier: GPL-3.0-only
# PoeCharm 3.8 exposes its PoE2 launch control through Windows UI Automation.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
$process = Get-Process -Id ([int]$env:WORKSHOP_POECHARM_PID)
$automationId = 'QApplication.PoeCharm3.centralWidget.tabWidget.qt_tabwidget_stackedwidget.tab.pobScrollArea.qt_scrollarea_viewport.pobContainer.PobSection.POBWidget.launchBtn'
$condition = [System.Windows.Automation.PropertyCondition]::new(
    [System.Windows.Automation.AutomationElement]::AutomationIdProperty, $automationId)
$timer = [Diagnostics.Stopwatch]::StartNew()
while ($timer.Elapsed.TotalSeconds -lt 12 -and !$process.HasExited) {
    $process.Refresh()
    if ($process.MainWindowHandle -ne 0) {
        $root = [System.Windows.Automation.AutomationElement]::FromHandle($process.MainWindowHandle)
        if ($root.Current.ProcessId -eq $process.Id) {
            $buttons = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
            if ($buttons.Count -eq 1 -and $buttons[0].Current.IsEnabled) {
                $buttons[0].GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
                exit 0
            }
        }
    }
    Start-Sleep -Milliseconds 200
}
exit 1
