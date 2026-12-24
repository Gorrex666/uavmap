; Inno Setup script for the uavmap Windows installer.
; Build after PyInstaller (with a Python of the same bits), from the repository root:
;   ISCC.exe /DAppVersion=0.1 /DArch=x64 packaging\windows\uavmap.iss   (64-bit, the default)
;   ISCC.exe /DAppVersion=0.1 /DArch=x86 packaging\windows\uavmap.iss   (32-bit)
; Both use the same AppId and folder: installing one over the other replaces it.
; /DKind=browser (the default) or /DKind=standalone: the two versions of the program, each with its own AppId and
; folder, so that both can be installed. They share the data.
; Installs for the current user only (no administrator rights, no UAC prompt).
; Settings, city data, tiles, missions, recordings and downloaded areas live in %LOCALAPPDATA%\uavmap.
; Uninstalling removes EVERYTHING the program made: the program folder (only when it is a folder
; of its own at the default install path) and, unless the other version is still installed, that whole
; data folder, its temporary folders and, only on interactive confirmation, the Earth
; Engine sign-in. An update keeps the data: installing a new version over the old one does not run
; the uninstaller.

#ifndef AppVersion
  #define AppVersion "0.0"
#endif
#ifndef Arch
  #define Arch "x64"
#endif
#if Arch == "x64"
  #define Bits "64bit"
  #define BitsText "64-bit"
#elif Arch == "x86"
  #define Bits "32bit"
  #define BitsText "32-bit"
#else
  #error Arch must be x64 or x86
#endif
#ifndef Kind
  #define Kind "browser"
#endif
#if Kind == "browser"
  #define Id "6E0B8B1C-4C2F-4F7B-9A57-0F5C3E2B7D41"
  #define OtherId "B3A1F0D2-7C59-4E0E-8D36-2A9E51C7F604"
  #define Name "uavmap"
  #define Exe "uavmap.exe"
  #define Icon "uavmap.ico"
  #define NotThese "uavmap-standalone.exe,uavmap-window-*.exe"
  #define About "Mission check and live telemetry (opens in the browser)"
#elif Kind == "standalone"
  #define Id "B3A1F0D2-7C59-4E0E-8D36-2A9E51C7F604"
  #define OtherId "6E0B8B1C-4C2F-4F7B-9A57-0F5C3E2B7D41"
  #define Name "uavmap standalone"
  #define Exe "uavmap-standalone.exe"
  #define Icon "uavmap-window.ico"
  #define NotThese "\uavmap.exe"
  #define About "Live telemetry, map and video in its own window, for flying"
#else
  #error Kind must be browser or standalone
#endif
#define Folder StringChange(Name, " ", "-")

[Setup]
AppId={{{#Id}}
AppName={#Name}
AppVersion={#AppVersion}
AppVerName={#Name} {#AppVersion} ({#BitsText})
AppPublisher=Gorrex666
AppPublisherURL=https://github.com/Gorrex666/uavmap
AppSupportURL=https://github.com/Gorrex666/uavmap/issues
DefaultDirName={autopf}\{#Folder}
DefaultGroupName={#Name}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
#if Arch == "x64"
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#endif
; 32-bit: runs on any Windows 10/11 (32-bit, 64-bit, ARM)
OutputDir=..\..\Output
OutputBaseFilename=uavmap-{#AppVersion}-{#Kind}-windows-{#Bits}-setup
SetupIconFile={#Icon}
UninstallDisplayIcon={app}\{#Exe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; GroupDescription: "Icons:"

[InstallDelete]
; the libraries of the version installed before (or of the other bits): files it had and this
; one does not would stay and could be loaded. Only program files: the data is in {localappdata}.
; Only where uavmap is already installed (never another program's folder of the same name).
Type: filesandordirs; Name: "{app}\_internal"; Check: UavmapInstalledThere

[Files]
Source: "..\..\dist\uavmap\*"; DestDir: "{app}"; Excludes: "{#NotThese}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Dirs]
Name: "{localappdata}\uavmap"

[UninstallRun]
; a running uavmap keeps files open (Windows cannot delete them): stop it first
Filename: "{sys}\taskkill.exe"; Parameters: "/F /T /IM {#Exe}"; Flags: runhidden waituntilterminated; RunOnceId: "StopUavmap"

[Icons]
Name: "{group}\{#Name}"; Filename: "{app}\{#Exe}"; Comment: "{#About}"
Name: "{group}\uavmap - Earth Engine sign-in"; Filename: "{app}\{#Exe}"; Parameters: "--sign-in"; Comment: "Sign in once, to check new missions"
Name: "{group}\uavmap - Share areas"; Filename: "{app}\{#Exe}"; Parameters: "--share-areas"; Comment: "Copy downloaded areas and building outlines to or from another computer"
Name: "{group}\uavmap data folder"; Filename: "{localappdata}\uavmap"; Comment: "Settings (config.ini), city data, missions, recordings"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\{#Exe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Exe}"; Description: "Start {#Name}"; Flags: nowait postinstall skipifsilent

[Code]
function UavmapInstalledThere: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\{#Exe}'));
end;

// Installed over an older one: what still runs of it is stopped first, or its files could not be replaced (the
// 0.602 of 23 December left its helper processes behind, without a window to close)
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM {#Exe}', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;

// The browser version while the standalone one is removed, and the other way round (64-bit or 32-bit)
function OtherVersionInstalled: Boolean;
begin
  Result := RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#OtherId}}_is1');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Dir: String;
  Remove: Boolean;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    // Anything left in the program folder, but only in a folder of its own: the installer lets
    // the user type any folder, and one that holds other things must never be emptied.
    Dir := RemoveBackslashUnlessRoot(ExpandConstant('{app}'));
    if (CompareText(Dir, ExpandConstant('{autopf}\{#Folder}')) = 0) and DirExists(Dir) then
      DelTree(Dir, True, True, True);
    if OtherVersionInstalled then
      Exit;   // it needs the data and the sign-in
    // Everything uavmap wrote: settings, city data, tiles, missions, recordings, logs, downloaded areas;
    // and the temporary folders of building imports and self-tests
    DelTree(ExpandConstant('{localappdata}\uavmap'), True, True, True);
    DelTree(ExpandConstant('{%TEMP}\uavmap-*'), False, True, True);
    // The Earth Engine sign-in (uavmap --sign-in) is kept by the Earth Engine library in
    // %USERPROFILE%\.config\earthengine, where other programs that use Earth Engine read it too:
    // Preserve shared data on silent uninstall. Only the credentials file can be opted out.
    Dir := ExpandConstant('{%USERPROFILE}\.config\earthengine');
    if (not UninstallSilent) and FileExists(Dir + '\credentials') then
    begin
      Remove := MsgBox('Also remove the Earth Engine sign-in (' + Dir + ')?' + #13#10#13#10 +
          'Other programs on this computer that use Earth Engine would then need to sign in again.',
          mbConfirmation, MB_YESNO) = IDYES;
      if Remove then
        DeleteFile(Dir + '\credentials');
    end;
  end;
end;
