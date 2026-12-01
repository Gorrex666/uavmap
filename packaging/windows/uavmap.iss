; Inno Setup script for the uavmap Windows installer.
; Build after PyInstaller, from the repository root:
;   ISCC.exe /DAppVersion=0.1 packaging\windows\uavmap.iss
; Installs for the current user only (no administrator rights, no UAC prompt).
; Settings, city data, tiles, missions and recordings live in %LOCALAPPDATA%\uavmap
; and are kept when uavmap is uninstalled or updated.

#ifndef AppVersion
  #define AppVersion "0.0"
#endif

[Setup]
AppId={{6E0B8B1C-4C2F-4F7B-9A57-0F5C3E2B7D41}
AppName=uavmap
AppVersion={#AppVersion}
AppVerName=uavmap {#AppVersion}
AppPublisher=Gorrex666
AppPublisherURL=https://github.com/Gorrex666/uavmap
AppSupportURL=https://github.com/Gorrex666/uavmap/issues
DefaultDirName={autopf}\uavmap
DefaultGroupName=uavmap
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\Output
OutputBaseFilename=uavmap-{#AppVersion}-windows-setup
SetupIconFile=uavmap.ico
UninstallDisplayIcon={app}\uavmap.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; GroupDescription: "Icons:"

[Files]
Source: "..\..\dist\uavmap\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Dirs]
Name: "{localappdata}\uavmap"

[Icons]
Name: "{group}\uavmap"; Filename: "{app}\uavmap.exe"; Comment: "Mission check and live telemetry (opens in the browser)"
Name: "{group}\uavmap - Earth Engine sign-in"; Filename: "{app}\uavmap.exe"; Parameters: "--sign-in"; Comment: "Sign in once, to check new missions"
Name: "{group}\uavmap data folder"; Filename: "{localappdata}\uavmap"; Comment: "Settings (config.ini), city data, missions, recordings"
Name: "{autodesktop}\uavmap"; Filename: "{app}\uavmap.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\uavmap.exe"; Description: "Start uavmap"; Flags: nowait postinstall skipifsilent
