#define AppName "Gold AI Bridge"
#define AppVersion "3.1.0"
#define AppExe "Gold-AI-Bridge.exe"
[Setup]
AppId={{8EC7E5CB-89AA-4C8A-A25A-BEA7D006FCDB}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Gold AI Bridge
AppPublisherURL=https://github.com/md17ll/goldpywoz
DefaultDirName={localappdata}\Programs\Gold AI Bridge
DefaultGroupName=Gold AI Bridge
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile=assets\gold-ai.ico
UninstallDisplayIcon={app}\{#AppExe}
OutputDir=installer-output
OutputBaseFilename=Gold-AI-Bridge-Setup-3.1.0
Compression=lzma2
SolidCompression=yes
AppMutex=Local\GoldAIBridgeDesktop
CloseApplications=no
RestartApplications=no
UsePreviousAppDir=yes
UsePreviousTasks=yes
InfoBeforeFile=INSTALL-NOTES.txt

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "autostart"; Description: "Start Gold AI Bridge when I sign in to Windows"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "dist\Gold-AI-Bridge\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "INSTALL-NOTES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[InstallDelete]
Type: files; Name: "{userdesktop}\Gold AI Bridge.lnk"
Type: files; Name: "{userstartup}\Gold AI Bridge.lnk"

[Icons]
Name: "{group}\Gold AI Bridge"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{group}\Uninstall Gold AI Bridge"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Gold AI Bridge"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{userstartup}\Gold AI Bridge"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch Gold AI Bridge"; Flags: nowait postinstall skipifsilent unchecked
