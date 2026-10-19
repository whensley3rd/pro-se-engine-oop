; Inno Setup script. Build via packaging\build.ps1 (passes /DAppVersion=...).
; Per-user install: no administrator rights needed for the app itself.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6B0F9C1E-7A55-4E1D-9D0B-5F3C2A8E4B11}
AppName=ProSe Engine
AppVersion={#AppVersion}
AppPublisher=ProSe Engine
DefaultDirName={localappdata}\Programs\ProSeEngine
DefaultGroupName=ProSe Engine
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=ProSeEngine-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\ProSeEngine.exe

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\ProSeEngine\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\ProSe Engine"; Filename: "{app}\ProSeEngine.exe"
Name: "{group}\Uninstall ProSe Engine"; Filename: "{uninstallexe}"
Name: "{autodesktop}\ProSe Engine"; Filename: "{app}\ProSeEngine.exe"; Tasks: desktopicon

[Run]
; Ghostscript and Tesseract OCR ship inside the app folder (vendor\), so there is nothing to download.
Filename: "{app}\ProSeEngine.exe"; Description: "Start ProSe Engine"; Flags: nowait postinstall skipifsilent

[Code]
// Per-user installs map commonpf to the user's own Programs folder, so look at the real
// Program Files folders via the environment instead.
function ChromeInstalled: Boolean;
begin
  Result :=
    FileExists(GetEnv('ProgramW6432') + '\Google\Chrome\Application\chrome.exe') or
    FileExists(GetEnv('ProgramFiles') + '\Google\Chrome\Application\chrome.exe') or
    FileExists(GetEnv('ProgramFiles(x86)') + '\Google\Chrome\Application\chrome.exe') or
    FileExists(ExpandConstant('{localappdata}\Google\Chrome\Application\chrome.exe'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and (not ChromeInstalled) then
    SuppressibleMsgBox('Google Chrome was not found on this computer.' + #13#10 + #13#10 +
           'ProSe Engine uses Chrome to read the court portal. Please install it from ' +
           'https://www.google.com/chrome before running a search.', mbInformation, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    if SuppressibleMsgBox('Also delete your saved searches, settings and logs?' + #13#10 + #13#10 +
              'Choose No to keep them (your downloaded dockets and documents are never deleted).',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
    begin
      DelTree(ExpandConstant('{localappdata}\ProSeEngine'), True, True, True);
      DelTree(ExpandConstant('{userprofile}\.pro-se-litigation-engine'), True, True, True);
    end;
end;
