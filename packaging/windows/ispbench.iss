; The ISP Bench installer for Windows (Inno Setup 6.3 or newer). Built by
; packaging/windows/setup.py, which draws the pictures and passes the values below with /D.
; Why an installer besides the Store MSIX: docs/adr/0014-instalador-windows.md.

#ifndef AppVersion
  #error Pass /DAppVersion=X.Y.Z (packaging/windows/setup.py does it)
#endif
#ifndef SourceDir
  #error Pass /DSourceDir=the PyInstaller folder
#endif
#ifndef OutputDir
  #define OutputDir "."
#endif

[Setup]
; Never change the AppId: Windows recognizes an update of the same app by it.
AppId={{287DDAED-3798-40FD-B3F9-979B5924DB41}
AppName=ISP Bench
AppVersion={#AppVersion}
AppVerName=ISP Bench {#AppVersion}
AppPublisher=Canela-san
AppPublisherURL=https://canela-san.github.io/isp-benchmark-suite/
AppSupportURL=https://github.com/Canela-san/isp-benchmark-suite/issues
AppUpdatesURL=https://github.com/Canela-san/isp-benchmark-suite/releases
AppCopyright=Copyright 2026 Canela-san
VersionInfoVersion={#AppVersion}
VersionInfoProductName=ISP Bench
VersionInfoDescription=ISP Bench Setup
; For the current user, without administrator rights: %LOCALAPPDATA%\Programs\ISP Bench.
PrivilegesRequired=lowest
DefaultDirName={autopf}\ISP Bench
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Windows 10 1809 or newer, the same floor as the MSIX.
MinVersion=10.0.17763
OutputDir={#OutputDir}
OutputBaseFilename=ispbench-windows-x64-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
#ifdef IconFile
SetupIconFile={#IconFile}
#endif
#ifdef WizardImages
WizardImageFile={#WizardImages}
#endif
#ifdef WizardSmallImages
WizardSmallImageFile={#WizardSmallImages}
#endif
UninstallDisplayIcon={app}\ispbench-gui.exe
UninstallDisplayName=ISP Bench
; An update closes the running app (it holds its files open) and the PATH change reaches new
; terminals without signing out.
CloseApplications=force
RestartApplications=no
ChangesEnvironment=yes
ShowLanguageDialog=no
LanguageDetectionMethod=uilanguage

[Languages]
; Without a match for the Windows language, the first one is used.
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "pt_BR"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[CustomMessages]
en.AddToPath=Use the ispbench command in the terminal
pt_BR.AddToPath=Usar o comando ispbench no terminal
en.OpenApp=Open ISP Bench
pt_BR.OpenApp=Abrir o ISP Bench
en.AppComment=Measures your internet over time and compares connections
pt_BR.AppComment=Mede a sua internet ao longo do tempo e compara conexões

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "addtopath"; Description: "{cm:AddToPath}"

[InstallDelete]
; An update replaces the whole bundle: files of the old version must not linger next to the new.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; The AppUserModelID is what notifications are shown under (src/ispbench/campaigns/notify.py).
Name: "{autoprograms}\ISP Bench"; Filename: "{app}\ispbench-gui.exe"; Comment: "{cm:AppComment}"; AppUserModelID: "Canela-san.ISPBench"
Name: "{autodesktop}\ISP Bench"; Filename: "{app}\ispbench-gui.exe"; Comment: "{cm:AppComment}"; Tasks: desktopicon

[Run]
Filename: "{app}\ispbench-gui.exe"; Description: "{cm:OpenApp}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; The campaigns leave the Task Scheduler with the app. The measurements stay.
Filename: "{app}\ispbench.exe"; Parameters: "campaign unschedule"; Flags: runhidden; RunOnceId: "campaigns"

[Code]
const
  EnvKey = 'Environment';

function PathHas(Paths, Dir: String): Boolean;
begin
  Result := Pos(';' + Lowercase(Dir) + ';', ';' + Lowercase(Paths) + ';') > 0;
end;

procedure AddToPath(Dir: String);
var
  Paths: String;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, EnvKey, 'Path', Paths) then
    Paths := '';
  if PathHas(Paths, Dir) then
    exit;
  if (Paths <> '') and (Copy(Paths, Length(Paths), 1) <> ';') then
    Paths := Paths + ';';
  RegWriteExpandStringValue(HKEY_CURRENT_USER, EnvKey, 'Path', Paths + Dir);
end;

procedure RemoveFromPath(Dir: String);
var
  Paths, Rest, Part, Kept: String;
  Cut: Integer;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, EnvKey, 'Path', Paths) then
    exit;
  if not PathHas(Paths, Dir) then
    exit;
  Kept := '';
  Rest := Paths + ';';
  while Rest <> '' do
  begin
    Cut := Pos(';', Rest);
    Part := Copy(Rest, 1, Cut - 1);
    Rest := Copy(Rest, Cut + 1, Length(Rest));
    if (Part <> '') and (Lowercase(Part) <> Lowercase(Dir)) then
    begin
      if Kept <> '' then
        Kept := Kept + ';';
      Kept := Kept + Part;
    end;
  end;
  RegWriteExpandStringValue(HKEY_CURRENT_USER, EnvKey, 'Path', Kept);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    if WizardIsTaskSelected('addtopath') then
      AddToPath(ExpandConstant('{app}'))
    else
      RemoveFromPath(ExpandConstant('{app}'));
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  // The measurements stay in the user's data folder: uninstalling the app does not erase them.
  if CurUninstallStep = usPostUninstall then
    RemoveFromPath(ExpandConstant('{app}'));
end;
