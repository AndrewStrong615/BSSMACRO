# Tries dist\BSSMacro-Setup.exe the way someone would use it. Leaves pictures in pictures\.
$ErrorActionPreference = 'Stop'
$setup = Resolve-Path dist\BSSMacro-Setup.exe
$app = "$env:LOCALAPPDATA\Programs\BSSMacro"
$exe = "$app\BSSMacro.exe"
$data = "$env:LOCALAPPDATA\BSSMacro"
$shortcut = "$([Environment]::GetFolderPath('Desktop'))\BSSMacro.lnk"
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
    $p = Get-Process BSSMacro -ErrorAction Ignore | Where-Object MainWindowTitle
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
  $img.Save("$PWD\pictures\$name.jpg", [Drawing.Imaging.ImageFormat]::Jpeg)
  Write-Host "PICTURE $name $([Convert]::ToBase64String([IO.File]::ReadAllBytes("$PWD\pictures\$name.jpg")))"
}
function SelfCheck($program, $folder) {
  $code = Run $program 'selfcheck'
  Get-Content "$folder\selfcheck.txt" -Encoding UTF8 | Write-Host
  $code -eq 0
}

try {
  Must 'it installs without a question' ((Run $setup '/VERYSILENT /SUPPRESSMSGBOXES') -eq 0)
  Must 'there is an icon on the desktop' (Test-Path $shortcut)
  Must 'every part works' (SelfCheck $exe $data)
  # This machine has no graphics card to try, so see that what drives one came along.
  Must 'it can find tokens on the graphics card' ((Select-String -Quiet DmlExecutionProvider "$data\selfcheck.txt") `
    -and (Get-ChildItem $app -Recurse -Filter DirectML.dll))

  Start-Process $shortcut
  $first = Opened
  Must 'the icon opens the window' $first
  Start-Sleep 5
  Picture 'opened'
  Must 'it stays open' (-not $first.HasExited)
  Must 'a second click opens no second copy' ((Run $exe '') -eq 0)
  Must 'only one is open' (@(Get-Process BSSMacro).Count -eq 1)

  $preset = "$data\presets\default.yaml"
  (Get-Content $preset) -replace '^  walkspeed: .*', '  walkspeed: 31.5' | Set-Content $preset
  Stop-Process $first -Force
  $first.WaitForExit()
  Must 'an update installs over it' ((Run $setup '/SILENT /NORESTART /relaunch=1') -eq 0)
  $second = Opened
  Must 'the update opens it again' $second
  Start-Sleep 3
  Picture 'updated'
  Must 'the update keeps the settings' (Select-String -Quiet 'walkspeed: 31.5' $preset)
  Stop-Process $second -Force
  $second.WaitForExit()

  # Someone called José: not every library opens a folder with such a name.
  $odd = "$env:RUNNER_TEMP\Jos$([char]233)"
  Copy-Item $app "$odd\BSSMacro" -Recurse -Force
  $home_ = $env:LOCALAPPDATA
  $env:LOCALAPPDATA = $odd + '\Local'
  New-Item -ItemType Directory -Force $env:LOCALAPPDATA | Out-Null
  $fine = SelfCheck "$odd\BSSMacro\BSSMacro.exe" "$env:LOCALAPPDATA\BSSMacro"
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
  throw
}
