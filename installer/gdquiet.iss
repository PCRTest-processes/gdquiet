#ifndef MyAppVersion
  #define MyAppVersion "3.1.0"
#endif
; The file version needs numbers only: 8.3.7 (a "-beta" part is left off).
#define MyAppNumVersion Copy(MyAppVersion, 1, Pos("-", MyAppVersion + "-") - 1)

[Setup]
AppId={{D9C6E4A2-8F3B-4A9E-B1F2-9B83C745D109}
AppName=GD Quiet
AppVersion={#MyAppVersion}
AppVerName=GD Quiet {#MyAppVersion}
AppPublisher=GD Quiet
; Shown in Windows' Installed apps (Support link, Update link) and the Setup file's details.
AppPublisherURL=https://plugtopower.com/gdquiet
AppSupportURL=https://plugtopower.com/gdquiet
AppUpdatesURL=https://plugtopower.com/gdquiet
VersionInfoProductName=GD Quiet
VersionInfoDescription=GD Quiet Setup
VersionInfoCompany=GD Quiet
VersionInfoVersion={#MyAppNumVersion}
; GD Quiet is a 64-bit Windows 10/11 app (WebView2 window, Windows OCR): say so up front
; instead of installing something that can't run.
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DefaultDirName={autopf}\GD Quiet
DefaultGroupName=GD Quiet
PrivilegesRequired=lowest
DisableWelcomePage=no
DisableDirPage=no
DisableProgramGroupPage=yes
DisableReadyPage=no
LicenseFile=TERMS.txt
SetupIconFile=..\app\assets\gdquiet.ico
UninstallDisplayIcon={app}\GDQuiet.exe
UninstallDisplayName=GD Quiet
WizardStyle=modern
WizardImageFile=..\app\assets\wizard_side.bmp
WizardSmallImageFile=..\app\assets\wizard_small.bmp
; A running GD Quiet holds this mutex (app/single_instance.py): Setup and the
; uninstaller ask to close it first.
AppMutex=Local\GDQuiet.SingleInstance
CloseApplications=yes
CloseApplicationsFilter=*.exe
RestartApplications=no
Compression=lzma2/max
SolidCompression=yes
OutputDir=..\dist
OutputBaseFilename=GDQuiet-Setup
; Setup writes a log to %TEMP% (Setup Log *.txt): for a bug report when installing fails.
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

; This installer stays the same between releases (like Steam's): it installs the
; launcher, which updates GD Quiet every time it's opened, plus the app as it was
; when this installer was built so a fresh install works right away. The live
; app is kept in %LOCALAPPDATA%\GDQuiet\app by the launcher.
[Files]
Source: "..\dist\launcher\GDQuiet.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\bundled\*"; DestDir: "{app}\bundled"; Flags: ignoreversion recursesubdirs

[InstallDelete]
; Leftover from before the launcher (the old self-updater's staging files).
Type: files; Name: "{app}\.GDQuiet.exe.*.update"

[UninstallDelete]
; The app the launcher installed and its downloads (settings in %APPDATA% are kept).
Type: filesandordirs; Name: "{localappdata}\GDQuiet"
; Left by GD Quiet when it updates the launcher itself.
Type: files; Name: "{app}\launcher_version.txt"
Type: files; Name: "{app}\GDQuiet.exe.new"

[Icons]
Name: "{group}\GD Quiet"; Filename: "{app}\GDQuiet.exe"; IconFilename: "{app}\GDQuiet.exe"
Name: "{group}\Uninstall GD Quiet"; Filename: "{uninstallexe}"
Name: "{autodesktop}\GD Quiet"; Filename: "{app}\GDQuiet.exe"; IconFilename: "{app}\GDQuiet.exe"; Tasks: desktopicon

[Registry]
; "Start with Windows" (Settings) adds this value; remove it on uninstall.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "GD Quiet"; Flags: uninsdeletevalue
; The same for GD Quiet Watcher (Settings, only if it was turned on).
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "GD Quiet Watcher"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\GDQuiet.exe"; Description: "{cm:LaunchProgram,GD Quiet}"; Flags: nowait postinstall skipifsilent

[Code]
// GD Quiet's window is Microsoft Edge WebView2. Windows 11 always has it, and almost every
// Windows 10 PC does (Edge installs it), but a PC without it can't show GD Quiet at all:
// say so, and offer Microsoft's download page, instead of GD Quiet just not opening.
const
  WebView2Client = 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

// GD Quiet Watcher (Settings, only if it was turned on) runs from the app's folder: ask it to
// close, as the launcher does (app/launcher.py, stop_background), and wait until it has.
function OpenEvent(Access: LongWord; Inherit: Boolean; Name: String): LongWord; external 'OpenEventW@kernel32.dll stdcall';
function SetEvent(Event: LongWord): Boolean; external 'SetEvent@kernel32.dll stdcall';
function CloseHandle(Handle: LongWord): Boolean; external 'CloseHandle@kernel32.dll stdcall';

procedure CloseBackground();
var
  Event: LongWord;
  Tries: Integer;
begin
  Event := OpenEvent($0002, False, 'Local\GDQuiet.Background.Stop');
  if Event = 0 then
    Exit;
  SetEvent(Event);
  CloseHandle(Event);
  for Tries := 1 to 50 do
  begin
    if not CheckForMutexes('Local\GDQuiet.Background') then
      Break;
    Sleep(100);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CloseBackground();
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    CloseBackground();
end;

function WebView2At(RootKey: Integer): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(RootKey, WebView2Client, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0');
end;

function WebView2Installed(): Boolean;
begin
  Result := WebView2At(HKLM32) or WebView2At(HKLM) or WebView2At(HKCU);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ErrorCode: Integer;
begin
  if (CurStep = ssPostInstall) and (not WizardSilent) and (not WebView2Installed()) then
  begin
    if MsgBox('GD Quiet needs Microsoft Edge WebView2 Runtime to show its window, and this PC doesn''t have it yet (Windows 11 always does).' + #13#10#13#10 +
              'Open Microsoft''s download page now? Install the "Evergreen Bootstrapper", then open GD Quiet.',
              mbConfirmation, MB_YESNO) = IDYES then
      ShellExec('open', 'https://developer.microsoft.com/microsoft-edge/webview2/', '', '', SW_SHOWNORMAL, ewNoWait, ErrorCode);
  end;
end;
