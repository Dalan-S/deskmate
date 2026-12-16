; Inno Setup script for Deskmate. Built by packaging\build.bat (or: ISCC /DMyAppVersion=1.0.0 packaging\deskmate.iss)
#ifndef MyAppVersion
  #define MyAppVersion "1.1.0"
#endif
#define MyAppName "Deskmate"
#define MyAppExe "Deskmate.exe"

[Setup]
AppId={{6E0C2B9A-4D1F-4F7E-9B2A-DE5C0A7D1E42}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=Deskmate (local)
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\installer
OutputBaseFilename=Deskmate-Setup-{#MyAppVersion}
SetupIconFile=..\static\icon.ico
UninstallDisplayIcon={app}\{#MyAppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "autostart"; Description: "Start Deskmate when Windows starts (runs in the tray; needed for scheduled tasks)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\Deskmate\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; IconFilename: "{app}\{#MyAppExe}"; AppUserModelID: "Deskmate.Desktop"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; IconFilename: "{app}\{#MyAppExe}"; AppUserModelID: "Deskmate.Desktop"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#MyAppName}"; ValueData: """{app}\{#MyAppExe}"" --background"; Tasks: autostart; Flags: uninsdeletevalue

[UninstallRun]
Filename: "{cmd}"; Parameters: "/C taskkill /IM {#MyAppExe} /F"; Flags: runhidden; RunOnceId: "KillDeskmate"

[UninstallDelete]
Type: dirifempty; Name: "{app}"

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Messages]
FinishedLabel=Deskmate is installed. Your chats, settings and memory live in %USERPROFILE%\.deskmate and are kept if you uninstall.
