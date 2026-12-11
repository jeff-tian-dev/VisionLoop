; Inno Setup script for Clash Auto Loot. Built by build_nuitka.py, which passes:
;   /DAppVersion=1.2.3-beta     version from app/__init__.py (shown to users)
;   /DAppNumVersion=1.2.3       numeric part, for the Windows version resource
;   /DSourceDir=<path>          Nuitka standalone folder (contains ClashAutoLoot.exe)
;   /DOutputDir=<path>          where to write the setup exe
;   /DIconFile=<path>           app icon (.ico)
;
; Installs per user to %LOCALAPPDATA%\Programs\Clash Auto Loot: no UAC prompt, and
; upgrades just install over the old version. User data (license, settings, logs) lives in
; %LOCALAPPDATA%\ClashAutoLoot and is left alone by both upgrade and uninstall.

#ifndef AppVersion
  #error AppVersion not defined; build with build_nuitka.py
#endif
#ifndef AppNumVersion
  #define AppNumVersion AppVersion
#endif
#ifndef SourceDir
  #error SourceDir not defined; build with build_nuitka.py
#endif

#define AppName "Clash Auto Loot"
#define AppExe "ClashAutoLoot.exe"

[Setup]
; Never change AppId: Windows uses it to recognise upgrades and uninstalls.
AppId={{3BEB05E1-A436-4C76-B07B-C8E28018793A}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
VersionInfoVersion={#AppNumVersion}
VersionInfoCompany={#AppName}
VersionInfoDescription={#AppName} Setup
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppNumVersion}
VersionInfoProductTextVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Fixed location: [InstallDelete] below empties {app}, so it must never be a user-picked folder.
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=ClashAutoLoot-Setup-{#AppVersion}
#ifdef IconFile
SetupIconFile={#IconFile}
#endif
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Close a running copy (Restart Manager) so its files can be replaced on upgrade.
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Drop files from the previous version first so stale compiled modules / DLLs never linger.
Type: filesandordirs; Name: "{app}\*"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
