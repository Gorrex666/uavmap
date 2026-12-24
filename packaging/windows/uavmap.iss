; Inno Setup script for the uavmap Windows installer.
; Build after PyInstaller (with a Python of the same bits), from the repository root:
;   ISCC.exe /DAppVersion=0.1 /DArch=x64 packaging\windows\uavmap.iss   (64-bit, the default)
;   ISCC.exe /DAppVersion=0.1 /DArch=x86 packaging\windows\uavmap.iss   (32-bit)
; Both use the same AppId and folder: installing one over the other replaces it.
; Installs both versions of the program, in the browser (uavmap.exe) and in its own window (uavmap-standalone.exe),
; with an icon for each (since 0.603; 0.602 had an installer for each: a standalone version of that one is replaced).
; Installs for the current user only (no administrator rights, no UAC prompt).
; Settings, city data, tiles, missions, recordings and downloaded areas live in %LOCALAPPDATA%\uavmap.
; Uninstalling removes EVERYTHING the program made: the program folder (only when it is a folder
; of its own at the default install path), that whole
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
; the standalone version of 0.602, that had an installer of its own
#define OldId "B3A1F0D2-7C59-4E0E-8D36-2A9E51C7F604"

[Setup]
AppId={{6E0B8B1C-4C2F-4F7B-9A57-0F5C3E2B7D41}
AppName=uavmap
AppVersion={#AppVersion}
AppVerName=uavmap {#AppVersion} ({#BitsText})
AppPublisher=Gorrex666
AppPublisherURL=https://github.com/Gorrex666/uavmap
AppSupportURL=https://github.com/Gorrex666/uavmap/issues
DefaultDirName={autopf}\uavmap
DefaultGroupName=uavmap
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
#if Arch == "x64"
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#endif
; 32-bit: runs on any Windows 10/11 (32-bit, 64-bit, ARM)
OutputDir=..\..\Output
OutputBaseFilename=uavmap-{#AppVersion}-windows-{#Bits}-setup
SetupIconFile=uavmap.ico
UninstallDisplayIcon={app}\uavmap.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create two desktop icons: uavmap (in the browser) and uavmap standalone (its own window)"; GroupDescription: "Icons:"

[InstallDelete]
; the libraries of the version installed before (or of the other bits): files it had and this
; one does not would stay and could be loaded. Only program files: the data is in {localappdata}.
; Only where uavmap is already installed (never another program's folder of the same name).
Type: filesandordirs; Name: "{app}\_internal"; Check: UavmapInstalledThere

[Files]
Source: "..\..\dist\uavmap\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Dirs]
Name: "{localappdata}\uavmap"

[UninstallRun]
; a running uavmap keeps files open (Windows cannot delete them): stop it first
Filename: "{sys}\taskkill.exe"; Parameters: "/F /T /IM uavmap.exe /IM uavmap-standalone.exe"; Flags: runhidden waituntilterminated; RunOnceId: "StopUavmap"

[Icons]
Name: "{group}\uavmap"; Filename: "{app}\uavmap.exe"; Comment: "Mission check and live telemetry, in the browser"
Name: "{group}\uavmap standalone"; Filename: "{app}\uavmap-standalone.exe"; Comment: "The same in its own window, lighter: for flying"
Name: "{group}\uavmap - Earth Engine sign-in"; Filename: "{app}\uavmap.exe"; Parameters: "--sign-in"; Comment: "Sign in once, to check new missions"
Name: "{group}\uavmap - Share areas"; Filename: "{app}\uavmap.exe"; Parameters: "--share-areas"; Comment: "Copy downloaded areas and building outlines to or from another computer"
Name: "{group}\uavmap data folder"; Filename: "{localappdata}\uavmap"; Comment: "Settings (config.ini), city data, missions, recordings"
Name: "{autodesktop}\uavmap"; Filename: "{app}\uavmap.exe"; Tasks: desktopicon
Name: "{autodesktop}\uavmap standalone"; Filename: "{app}\uavmap-standalone.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\uavmap.exe"; Description: "Start uavmap (in the browser)"; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\uavmap-standalone.exe"; Description: "Start uavmap standalone (its own window)"; Flags: nowait postinstall skipifsilent

[Code]
function UavmapInstalledThere: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\uavmap.exe'));
end;

// Installed over an older one: what still runs of it is stopped first, or its files could not be replaced (the
// 0.602 of 23 December left its helper processes behind, without a window to close)
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM uavmap.exe /IM uavmap-standalone.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;

// The standalone version of 0.602 had its own installer and folder. This one has that program too, so the old one goes:
// only its program files, its icons and its line in Settings > Apps. Its uninstaller is not used: without the
// browser version it would remove the missions and settings, which both share.
procedure RemoveOldStandalone;
var
  Key, Dir: String;
begin
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#OldId}}_is1';
  if not RegQueryStringValue(HKCU, Key, 'InstallLocation', Dir) then
    Exit;
  Dir := RemoveBackslashUnlessRoot(Dir);
  if (Dir <> '') and FileExists(Dir + '\uavmap-standalone.exe') and
     (CompareText(Dir, RemoveBackslashUnlessRoot(ExpandConstant('{app}'))) <> 0) then
  begin
    DelTree(Dir + '\_internal', True, True, True);
    DelTree(Dir + '\unins*.*', False, True, False);
    DeleteFile(Dir + '\uavmap-standalone.exe');
    RemoveDir(Dir);   // only when nothing else is in it
  end;
  DelTree(ExpandConstant('{userprograms}\uavmap standalone'), True, True, True);
  DeleteFile(ExpandConstant('{userdesktop}\uavmap standalone.lnk'));
  RegDeleteKeyIncludingSubkeys(HKCU, Key);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    RemoveOldStandalone;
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
    if (CompareText(Dir, ExpandConstant('{autopf}\uavmap')) = 0) and DirExists(Dir) then
      DelTree(Dir, True, True, True);
    if RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#OldId}}_is1') then
      Exit;   // the standalone version of 0.602, installed again later: it needs the data and the sign-in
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
