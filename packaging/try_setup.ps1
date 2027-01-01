# Tries dist\Honeywise-Macro-Setup.exe the way someone would use it. Leaves pictures in pictures\.
$ErrorActionPreference = 'Stop'
$setup = Resolve-Path dist\Honeywise-Macro-Setup.exe
$app = "$env:LOCALAPPDATA\Programs\Honeywise Macro"
$exe = "$app\Honeywise Macro.exe"
$data = "$env:LOCALAPPDATA\Honeywise Macro"
$shortcut = "$([Environment]::GetFolderPath('Desktop'))\Honeywise Macro.lnk"
New-Item -ItemType Directory -Force pictures | Out-Null

function Must($what, $ok) {
  if (-not $ok) { throw "Not so: $what" }
  Write-Host "ok    $what"
}
function Run($file, $arguments) {
  $p = Start-Process $file $arguments -PassThru
  if (-not $p.WaitForExit(300000)) { throw "$file $arguments never ended" }
  $p.ExitCode
}
function Opened {       # the window shows within a minute
  foreach ($i in 1..60) {
    $p = Get-Process 'Honeywise Macro' -ErrorAction Ignore | Where-Object MainWindowTitle -eq 'Honeywise Macro'
    if ($p) { return $p }
    Start-Sleep 1
  }
}
function Picture($name) {
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  $b = [Windows.Forms.Screen]::PrimaryScreen.Bounds
  $img = New-Object Drawing.Bitmap $b.Width, $b.Height
  [Drawing.Graphics]::FromImage($img).CopyFromScreen($b.Location, [Drawing.Point]::Empty, $b.Size)
  $img.Save("$PWD\pictures\$name.png")
}
function HoneyIn($name) {        # the logo's colour, #FFC038, in the middle of the screen
  $img = New-Object Drawing.Bitmap "$PWD\pictures\$name.png"
  $honey = 0
  foreach ($x in -40..40) { foreach ($y in -85..0) {
    $c = $img.GetPixel($img.Width / 2 + $x, $img.Height / 2 + $y)
    if ([Math]::Abs($c.R - 255) + [Math]::Abs($c.G - 192) + [Math]::Abs($c.B - 56) -lt 30) { $honey++ }
  } }
  $img.Dispose()            # or the next picture can't be saved over it
  $honey
}
function Button($name, $seconds = 60) {      # by the words on it, in any of our windows
  Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
  $named = New-Object Windows.Automation.PropertyCondition(
    [Windows.Automation.AutomationElement]::NameProperty, $name)
  foreach ($i in 1..$seconds) {
    $b = [Windows.Automation.AutomationElement]::RootElement.FindFirst('Descendants', $named)
    if ($b) { return $b }
    Start-Sleep 1
  }
}
function Press($button) {
  $button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
}
function SelfCheck($program, $folder) {
  $code = Run $program 'selfcheck'
  Get-Content "$folder\selfcheck.txt" -Encoding UTF8 | Write-Host
  $code -eq 0
}

try {
  # What version 0.3.0 left on a PC, from when it was called BSSMacro.
  $old = "$env:LOCALAPPDATA\Programs\BSSMacro"
  $oldShortcut = $shortcut -replace 'Honeywise Macro.lnk', 'BSSMacro.lnk'
  $oldPresets = "$env:LOCALAPPDATA\BSSMacro\presets"
  New-Item -ItemType Directory -Force $old, $oldPresets | Out-Null
  'old' | Set-Content "$old\BSSMacro.exe"
  'old' | Set-Content $oldShortcut
  (Get-Content data\presets\default.yaml) -replace '^  walkspeed: .*', '  walkspeed: 29.0' |
    Set-Content "$oldPresets\default.yaml"

  Must 'it installs without a question' ((Run $setup '/VERYSILENT /SUPPRESSMSGBOXES') -eq 0)
  Must 'there is an icon on the desktop' (Test-Path $shortcut)
  Must 'every part works' (SelfCheck $exe $data)
  # This machine has no graphics card to try, so see that what drives one came along.
  Must 'it can find tokens on the graphics card' ((Select-String -Quiet DmlExecutionProvider "$data\selfcheck.txt") `
    -and (Get-ChildItem $app -Recurse -Filter DirectML.dll))

  Must 'the copy under the old name is gone' (-not (Test-Path $old) -and -not (Test-Path $oldShortcut))
  Must 'its settings came along' (Select-String -Quiet 'walkspeed: 29.0' "$data\presets\default.yaml")

  Start-Process $shortcut
  $first = Opened
  Must 'the icon opens the window' $first
  Start-Sleep 5
  Picture 'opened'
  Must 'it stays open' (-not $first.HasExited)
  Must 'a second click opens no second copy' ((Run $exe '') -eq 0)
  Must 'only one is open' (@(Get-Process 'Honeywise Macro').Count -eq 1)

  Stop-Process $first -Force
  $first.WaitForExit()

  # A fast machine shows it for a third of a second (0.64 s for all of opening, Jan 2027), which
  # is over by the second look: then open it again.
  $seen = $false
  $honey = 0
  foreach ($opening in 1..5) {
    $p = Start-Process $exe -PassThru
    foreach ($i in 1..400) {
      $p.Refresh()
      if ($p.MainWindowTitle -eq 'Honeywise Macro is opening') {
        $seen = $true
        Picture 'opening'
        $p.Refresh()          # still the picture, not the window after it
        if ($p.MainWindowTitle -eq 'Honeywise Macro is opening') { $honey = HoneyIn 'opening' }
        # The window is there a moment before Windows has drawn it: then look again.
        if ($honey -gt 500) { break }
      } elseif ($p.MainWindowTitle) { break }
      Start-Sleep -Milliseconds 10
    }
    if ($honey -gt 500 -or $opening -eq 5) { break }
    Write-Host "opening ${opening}: $honey honey pixels"
    Opened | Out-Null
    Stop-Process $p -Force
    $p.WaitForExit()
  }
  Must 'a picture shows while it loads' $seen
  Write-Host "$honey honey pixels"
  Must 'with the logo in it' ($honey -gt 500)
  Must 'and then the window' (Opened)
  Stop-Process $p -Force
  $p.WaitForExit()

  # How long it takes to open, as its log says; also with a virus scanner looking on.
  foreach ($scanner in $false, $true) {
    if ($scanner) {
      Set-MpPreference -DisableRealtimeMonitoring $false -ErrorAction Continue
      Get-MpComputerStatus | Format-List RealTimeProtectionEnabled, AntivirusEnabled | Out-String | Write-Host
      Remove-Item -Recurse -Force "$env:RUNNER_TEMP\copy" -ErrorAction Ignore
      Copy-Item $app "$env:RUNNER_TEMP\copy" -Recurse
    }
    $try = if ($scanner) { "$env:RUNNER_TEMP\copy\Honeywise Macro.exe" } else { $exe }
    foreach ($i in 1..3) {
      $p = Start-Process $try -PassThru
      Opened | Out-Null
      Start-Sleep 4
      Stop-Process $p -Force
      $p.WaitForExit()
    }
  }
  Set-MpPreference -DisableRealtimeMonitoring $true -ErrorAction Continue
  Select-String 'Opening took' "$data\macro.log" | ForEach-Object Line | Write-Host

  foreach ($i in 1..20) {
    pwsh -NoProfile -File "$PSScriptRoot\open_searched.ps1" $exe
    if ($LASTEXITCODE) { throw "Not so: it stays open and answers while another program searches its window (opening $i)" }
  }
  Write-Host 'ok    it stays open and answers while another program searches its window'

  $preset = "$data\presets\default.yaml"
  (Get-Content $preset) -replace '^  walkspeed: .*', '  walkspeed: 31.5' | Set-Content $preset
  & "$PSScriptRoot\try_update.ps1"
  Must 'the update keeps the settings' (Select-String -Quiet 'walkspeed: 31.5' $preset)

  # Someone called José: not every library opens a folder with such a name.
  $odd = "$env:RUNNER_TEMP\Jos$([char]233)"
  Copy-Item $app "$odd\Honeywise Macro" -Recurse -Force
  $home_ = $env:LOCALAPPDATA
  $env:LOCALAPPDATA = $odd + '\Local'
  New-Item -ItemType Directory -Force $env:LOCALAPPDATA | Out-Null
  $fine = SelfCheck "$odd\Honeywise Macro\Honeywise Macro.exe" "$env:LOCALAPPDATA\Honeywise Macro"
  $env:LOCALAPPDATA = $home_
  Must 'every part works in a folder with an accent' $fine

  Run "$app\unins000.exe" '/VERYSILENT /SUPPRESSMSGBOXES' | Out-Null
  Start-Sleep 5       # it finishes in a copy of itself
  Must 'uninstalling removes it' (-not (Test-Path $exe))
  Must 'and its icon' (-not (Test-Path $shortcut))
  Must 'but keeps the settings' (Test-Path $preset)
} catch {
  Picture 'failed'
  Get-Content "$data\macro.log" -Tail 60 -ErrorAction Ignore | Write-Host
  Get-Content "$data\crash.log" -Tail 80 -ErrorAction Ignore | Write-Host     # if it ended by itself
  throw
}
