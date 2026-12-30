# Opens the program and searches its windows from the first moment, as a screen reader does.
# In a PowerShell of its own each time: the first search a program makes is what ended or
# froze version 0.5.1 in one of four openings.
param($exe)
$p = Start-Process $exe -PassThru
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$named = New-Object Windows.Automation.PropertyCondition(
  [Windows.Automation.AutomationElement]::NameProperty, 'Nothing has this name')
$until = (Get-Date).AddSeconds(3.5)
while ((Get-Date) -lt $until -and -not $p.HasExited) {
  try { [Windows.Automation.AutomationElement]::RootElement.FindFirst('Descendants', $named) | Out-Null } catch {}
}
# Frozen: its window is there and doesn't answer (this waits 5 seconds for it), or never comes.
$answers = $false
foreach ($i in 1..20) {
  if ($p.HasExited) { "it ended by itself: {0:X8}" -f $p.ExitCode; exit 1 }
  $p.Refresh()
  if ($p.MainWindowTitle -eq 'Honeywise Macro' -and $p.Responding) { $answers = $true; break }
  Start-Sleep 1
}
Stop-Process $p -Force
$p.WaitForExit()
if (-not $answers) { 'it froze'; exit 2 }
exit 0
