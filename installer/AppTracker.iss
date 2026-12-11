; Inno Setup script for AppTracker. Built by scripts/build-windows.ps1, which
; passes /DAppVersion=<x.y.z>. The input is dist\AppTracker.exe (PyInstaller).
;
; Installs per user (no admin prompt) because the in-app updater replaces
; AppTracker.exe in place and needs write access to it. User data lives in
; %LOCALAPPDATA%\AppTracker and is never touched by install or uninstall.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F1D2B6E-3C57-4E0B-9A64-5C0A7E1B8D21}
AppName=AppTracker
AppVersion={#AppVersion}
AppPublisher=AppTracker
DefaultDirName={localappdata}\Programs\AppTracker
DefaultGroupName=AppTracker
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=AppTracker-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\AppTracker.exe
#ifexist "..\backend\assets\icon.ico"
SetupIconFile=..\backend\assets\icon.ico
#endif
; Let a running copy be closed so the exe can be replaced.
CloseApplications=yes
RestartApplications=no

[Files]
Source: "..\dist\AppTracker.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\AppTracker"; Filename: "{app}\AppTracker.exe"
Name: "{autodesktop}\AppTracker"; Filename: "{app}\AppTracker.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: unchecked

[Run]
Filename: "{app}\AppTracker.exe"; Description: "Launch AppTracker"; Flags: nowait postinstall skipifsilent
