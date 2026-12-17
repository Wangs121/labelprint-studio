#ifndef AppVersion
  #error AppVersion must be supplied by build_installer.ps1
#endif
#define AppName "LabelPrint Studio"
#define AppExe "LabelPrintStudio.exe"
#define DdlProgId "LabelPrintStudio.DLabel"
#define Capabilities "Software\LabelPrintStudio\Capabilities"
#define Payload "..\..\dist\LabelPrintStudio"
#define ThumbnailClsid "{d29075e9-6961-4971-8b86-96e87ab5ad2f}"
#define PreviewClsid "{8b59886d-8951-4731-9c52-8acacf85bb35}"
#define ThumbnailSlot "{e357fccd-a995-4576-b01f-234630154e96}"
#define PreviewSlot "{8895b1c6-b41f-4c1c-a562-0d564250836f}"
#define PreviewSurrogate "{6d2b5079-2f0b-48dd-ab7f-97cec514d30b}"

[Setup]
AppId=LabelPrintStudio
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=LabelPrint Studio
DefaultDirName={localappdata}\Programs\LabelPrintStudio
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll,*.pyd,*.py
RestartApplications=no
UninstallDisplayIcon={app}\{#AppExe}
SetupIconFile=..\..\app\icon.ico
OutputDir=..\..\dist
OutputBaseFilename=LabelPrintStudio-v{#AppVersion}-win64-setup
WizardStyle=modern
Compression=lzma2
SolidCompression=yes

[Files]
Source: "{#Payload}\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Payload}\web\*"; DestDir: "{app}\web"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Payload}\python\*"; DestDir: "{app}\python"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Payload}\run.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Payload}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Payload}\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Payload}\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Payload}\DLabelPreview.dll"; DestDir: "{app}"; Flags: ignoreversion restartreplace

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"

[Registry]
Root: HKCU; Subkey: "Software\Classes\{#DdlProgId}"; ValueType: string; ValueData: "DLabel label"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\{#DdlProgId}\DefaultIcon"; ValueType: string; ValueData: """{app}\{#AppExe}"",0"
Root: HKCU; Subkey: "Software\Classes\{#DdlProgId}\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\Applications\{#AppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\{#AppExe}\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".ddl"
Root: HKCU; Subkey: "Software\Classes\.ddl\OpenWithProgids"; ValueType: none; ValueName: "{#DdlProgId}"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "{#Capabilities}"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#AppName}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "{#Capabilities}"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Open, edit and print DLabel files."
Root: HKCU; Subkey: "{#Capabilities}\FileAssociations"; ValueType: string; ValueName: ".ddl"; ValueData: "{#DdlProgId}"
Root: HKCU; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "{#AppName}"; ValueData: "{#Capabilities}"; Flags: uninsdeletevalue
; Stream-based handlers use Windows' default isolated thumbnail and preview hosts.
Root: HKCU; Subkey: "Software\Classes\CLSID\{{#ThumbnailClsid}"; ValueType: string; ValueData: "LabelPrint Studio DLabel thumbnails"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\CLSID\{{#ThumbnailClsid}\InprocServer32"; ValueType: string; ValueData: "{app}\DLabelPreview.dll"
Root: HKCU; Subkey: "Software\Classes\CLSID\{{#ThumbnailClsid}\InprocServer32"; ValueType: string; ValueName: "ThreadingModel"; ValueData: "Apartment"
Root: HKCU; Subkey: "Software\Classes\CLSID\{{#PreviewClsid}"; ValueType: string; ValueData: "LabelPrint Studio DLabel preview"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\CLSID\{{#PreviewClsid}"; ValueType: string; ValueName: "AppID"; ValueData: "{{#PreviewSurrogate}"
Root: HKCU; Subkey: "Software\Classes\CLSID\{{#PreviewClsid}\InprocServer32"; ValueType: string; ValueData: "{app}\DLabelPreview.dll"
Root: HKCU; Subkey: "Software\Classes\CLSID\{{#PreviewClsid}\InprocServer32"; ValueType: string; ValueName: "ThreadingModel"; ValueData: "Apartment"
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\PreviewHandlers"; ValueType: string; ValueName: "{{#PreviewClsid}"; ValueData: "LabelPrint Studio DLabel preview"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\{#DdlProgId}\ShellEx\{{#ThumbnailSlot}"; ValueType: string; ValueData: "{{#ThumbnailClsid}"
Root: HKCU; Subkey: "Software\Classes\{#DdlProgId}\ShellEx\{{#PreviewSlot}"; ValueType: string; ValueData: "{{#PreviewClsid}"
Root: HKCU; Subkey: "Software\Classes\SystemFileAssociations\.ddl\ShellEx\{{#ThumbnailSlot}"; ValueType: string; ValueData: "{{#ThumbnailClsid}"; Flags: uninsdeletevalue uninsdeletekeyifempty
Root: HKCU; Subkey: "Software\Classes\SystemFileAssociations\.ddl\ShellEx\{{#PreviewSlot}"; ValueType: string; ValueData: "{{#PreviewClsid}"; Flags: uninsdeletevalue uninsdeletekeyifempty

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
