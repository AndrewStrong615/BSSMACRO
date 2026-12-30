; The setup people download (Inno Setup): iscc /DVersion=0.3.0 packaging\setup.iss
; For this person only, so Windows asks for no administrator. Settings stay in
; %LOCALAPPDATA%\Honeywise Macro, which neither an update nor uninstalling touches.

[Setup]
AppId={{6B0B7B0E-2C55-4E0B-9C1B-8D2C6F3A9E41}
AppName=Honeywise Macro
AppVersion={#Version}
AppVerName=Honeywise Macro {#Version}
AppPublisher=Honeywise Macro
AppPublisherURL=https://github.com/AndrewStrong615/HONEYWISE
VersionInfoVersion={#Version}
PrivilegesRequired=lowest
DefaultDirName={autopf}\Honeywise Macro
; Not the folder of a version from before the new name.
UsePreviousAppDir=no
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
; bssmacro/installed.py holds this while the window is open.
AppMutex=HoneywiseMacro.running,BSSMacro.running
CloseApplications=force
RestartApplications=no
OutputDir=..\dist
OutputBaseFilename=Honeywise-Macro-Setup
SetupIconFile=bssmacro.ico
UninstallDisplayIcon={app}\Honeywise Macro.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes

[InstallDelete]
; What the last version had and this one doesn't would otherwise stay behind.
Type: filesandordirs; Name: "{app}\_internal"
; Until 0.3.0 it was called BSSMacro (same AppId, so Windows lists only this one).
Type: filesandordirs; Name: "{autopf}\BSSMacro"
Type: files; Name: "{autoprograms}\BSSMacro.lnk"
Type: files; Name: "{autodesktop}\BSSMacro.lnk"

[Files]
Source: "..\dist\Honeywise Macro\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Honeywise Macro"; Filename: "{app}\Honeywise Macro.exe"; AppUserModelID: "HoneywiseMacro"
Name: "{autodesktop}\Honeywise Macro"; Filename: "{app}\Honeywise Macro.exe"; AppUserModelID: "HoneywiseMacro"

[Run]
Filename: "{app}\Honeywise Macro.exe"; Description: "Open Honeywise Macro"; Flags: nowait postinstall skipifsilent
; An update from inside the program opens the new version again.
Filename: "{app}\Honeywise Macro.exe"; Flags: nowait; Check: Relaunch

[Code]
function Relaunch: Boolean;
begin
  Result := ExpandConstant('{param:relaunch|0}') = '1';
end;
