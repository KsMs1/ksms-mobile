; Сценарий Inno Setup для полноэкранной установки KS-MS.
#define MyAppName "KS-MS (ver1.03)"
#define MyAppVersion "1.03"
#define MyAppPublisher "KINGSTORE"
#define MyAppExeName "KS-MS.exe"
#define SourceFolder "C:\Users\RashDevilson\.copilot\chats\2026-12-08\gui-windows-python-tkinter-1-4-entry-lab-513e0548"
#define OutputFolder "C:\Users\RashDevilson\Desktop\KS-MS (ver1.03)"

[Setup]
AppId={{E1C47B7A-B8C8-43D9-9F2B-A72347CC143A}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\KS-MS
DefaultGroupName=KS-MS
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=KS-MS_Setup_v1.03
SetupIconFile=app.ico
UninstallDisplayIcon={app}\KS-MS.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
OutputDir={#OutputFolder}

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
Source: "{#SourceFolder}\dist\KS-MS.exe"; DestDir: "{app}"; DestName: "{#MyAppExeName}"; Flags: ignoreversion

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на Рабочем столе"; GroupDescription: "Дополнительные значки:"; Flags: checkedonce

[Icons]
Name: "{autoprograms}\KS-MS (ver1.03)"; Filename: "{app}\KS-MS.exe"
Name: "{autodesktop}\KS-MS (ver1.03)"; Filename: "{app}\KS-MS.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\KS-MS.exe"; Description: "Запустить KS-MS после установки"; Flags: nowait postinstall skipifsilent
