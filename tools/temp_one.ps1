# TEMPORARY: opens the program and searches its windows from the first moment, as a new PowerShell.
param($exe)
$p = Start-Process $exe -PassThru
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$named = New-Object Windows.Automation.PropertyCondition(
  [Windows.Automation.AutomationElement]::NameProperty, 'Not now')
$until = (Get-Date).AddSeconds(3.5)
while ((Get-Date) -lt $until -and -not $p.HasExited) {
  try { [Windows.Automation.AutomationElement]::RootElement.FindFirst('Descendants', $named) | Out-Null } catch {}
}
if ($p.HasExited) { "ended by itself: {0:X8}" -f $p.ExitCode; exit 1 }
Stop-Process $p -Force
$p.WaitForExit()
exit 0
