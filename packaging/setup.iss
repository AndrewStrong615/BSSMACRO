; The setup people download (Inno Setup): iscc /DVersion=0.3.0 packaging\setup.iss
; For this person only, so Windows asks for no administrator. Settings stay in
; %LOCALAPPDATA%\BSSMacro, which neither an update nor uninstalling touches.

[Setup]
AppId={{6B0B7B0E-2C55-4E0B-9C1B-8D2C6F3A9E41}
AppName=BSSMacro
AppVersion={#Version}
AppVerName=BSSMacro {#Version}
AppPublisher=BSSMacro
AppPublisherURL=https://github.com/AndrewStrong615/BSSMACRO
VersionInfoVersion={#Version}
PrivilegesRequired=lowest
DefaultDirName={autopf}\BSSMacro
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
; bssmacro/installed.py holds this while the window is open.
AppMutex=BSSMacro.running
CloseApplications=force
RestartApplications=no
OutputDir=..\dist
OutputBaseFilename=BSSMacro-Setup
SetupIconFile=bssmacro.ico
UninstallDisplayIcon={app}\BSSMacro.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes

[InstallDelete]
; What the last version had and this one doesn't would otherwise stay behind.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\BSSMacro\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\BSSMacro"; Filename: "{app}\BSSMacro.exe"; AppUserModelID: "BSSMacro"
Name: "{autodesktop}\BSSMacro"; Filename: "{app}\BSSMacro.exe"; AppUserModelID: "BSSMacro"

[Run]
Filename: "{app}\BSSMacro.exe"; Description: "Open BSSMacro"; Flags: nowait postinstall skipifsilent
; An update from inside the program opens the new version again.
Filename: "{app}\BSSMacro.exe"; Flags: nowait; Check: Relaunch

[Code]
function Relaunch: Boolean;
begin
  Result := ExpandConstant('{param:relaunch|0}') = '1';
end;
