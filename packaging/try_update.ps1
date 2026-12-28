# Part of try_setup.ps1: opens an older version (older\, version 0.0.1) while a newer one is out,
# says "Not now", opens it again and says "Update now". It's the program people get, unchanged, so
# this machine is made to take fake_github.py for GitHub: never run it on a PC you use.
if (-not $env:CI) { throw 'Only for GitHub''s own machine: it changes which sites this PC trusts.' }

$hosts = "$env:SystemRoot\System32\drivers\etc\hosts"
$before = Get-Content $hosts -Raw
$new = (Get-Item $exe).VersionInfo.ProductVersion.Trim()
$made = "$env:RUNNER_TEMP\github"
New-Item -ItemType Directory -Force $made | Out-Null
$asked = "$made\asked.txt"
function Asked { @(Select-String 'releases/latest' $asked).Count }

try {
  & openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj '/CN=api.github.com' `
    -addext 'subjectAltName=DNS:api.github.com' -keyout "$made\key.pem" -out "$made\site.crt" 2>$null
  $trusted = Import-Certificate "$made\site.crt" -CertStoreLocation Cert:\LocalMachine\Root
  $github = Start-Process python -PassThru -NoNewWindow -RedirectStandardOutput $asked `
    -ArgumentList 'packaging\fake_github.py', $setup, $new, "$made\site.crt", "$made\key.pem"
  foreach ($i in 1..30) { if (Select-String -Quiet ready $asked) { break }; Start-Sleep 1 }
  Add-Content $hosts "`r`n127.0.0.1 api.github.com"
  Clear-DnsClientCache

  Copy-Item 'older\Honeywise Macro\Honeywise Macro.exe' $exe -Force
  Must 'an older version is installed' ((Get-Item $exe).VersionInfo.ProductVersion.Trim() -eq '0.0.1')

  $p = Start-Process $exe -PassThru
  $no = Button 'Not now'
  Must 'it asks to update when it opens' $no
  Picture 'asks'
  Press $no
  Start-Sleep 5
  Must '"Not now" leaves it open, and as it was' (-not $p.HasExited -and -not (Select-String -Quiet setup.exe $asked))
  Stop-Process $p -Force
  $p.WaitForExit()

  $p = Start-Process $exe -PassThru
  $yes = Button 'Update now'
  Must 'it asks again the next time' ($yes -and (Asked) -eq 2)
  Press $yes
  Must '"Update now" closes it to install the new one' ($p.WaitForExit(120000))
  foreach ($i in 1..120) {      # the setup is still at it
    if ((Asked) -gt 2) { break }
    Start-Sleep 1
  }
  $after = Opened
  Must 'the new version opens by itself' $after
  Must "and it is $new" ($after.MainModule.FileVersionInfo.ProductVersion.Trim() -eq $new)
  Must 'which has nothing left to ask' (-not (Button 'Update now' 8))
  Picture 'updated'
  Must 'only one is open' (@(Get-Process 'Honeywise Macro').Count -eq 1)
  Must 'every part of it works' (SelfCheck $exe $data)
  Stop-Process $after -Force
  $after.WaitForExit()

  Stop-Process $github -Force
  $p = Start-Process $exe -PassThru
  Must 'it opens without internet too' (Opened)
  Start-Sleep 5
  Must 'and stays open' (-not $p.HasExited)
  Stop-Process $p -Force
  $p.WaitForExit()
} finally {
  Get-Content $asked -ErrorAction Ignore | Write-Host
  Set-Content $hosts $before -NoNewline
  if ($github -and -not $github.HasExited) { Stop-Process $github -Force }
  if ($trusted) { Remove-Item "Cert:\LocalMachine\Root\$($trusted.Thumbprint)" }
}
