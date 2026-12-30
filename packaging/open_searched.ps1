# Opens the program and searches its windows from the first moment, as a screen reader does.
# In a PowerShell of its own each time: the first search a program makes is what ended
# version 0.5.1 in one of four openings.
param($exe)
$p = Start-Process $exe -PassThru
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$named = New-Object Windows.Automation.PropertyCondition(
  [Windows.Automation.AutomationElement]::NameProperty, 'Nothing has this name')
$until = (Get-Date).AddSeconds(3.5)
while ((Get-Date) -lt $until -and -not $p.HasExited) {
  try { [Windows.Automation.AutomationElement]::RootElement.FindFirst('Descendants', $named) | Out-Null } catch {}
}
if ($p.HasExited) { "it ended by itself: {0:X8}" -f $p.ExitCode; exit 1 }
Stop-Process $p -Force
$p.WaitForExit()
exit 0
