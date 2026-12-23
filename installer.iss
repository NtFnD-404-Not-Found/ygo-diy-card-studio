#define MyAppName "YGO DIY 卡工坊"
#define MyAppVersion "1.0.2"
#define MyAppPublisher "mcpro-ygo-db"
#define MyAppExeName "ygo-backend.exe"

[Setup]
AppId={{8C3A1F52-6C55-4E61-9A0B-2D79C0B7E4A1}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\YGO DIY Card Studio
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist\installer
OutputBaseFilename=YGO-DIY-Card-Studio-Setup-{#MyAppVersion}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} {#MyAppVersion}
SetupLogging=yes
ShowLanguageDialog=no

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"; Flags: unchecked

[Files]
Source: "dist\ygo-backend\*"; DestDir: "{app}"; Excludes: "*.log"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "lua_gen.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "backend\README.md"; DestDir: "{app}\docs"; DestName: "backend-README.md"; Flags: ignoreversion
Source: "docs\stable_release.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "docs\tester_guide.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "docs\lora_gguf.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "docs\feedback.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "docs\user_guide.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "CHANGELOG.md"; DestDir: "{app}\docs"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\start.bat"; WorkingDir: "{app}"; Comment: "启动本地服务并打开浏览器"
Name: "{group}\使用指南"; Filename: "{app}\docs\user_guide.md"
Name: "{group}\更新记录"; Filename: "{app}\docs\CHANGELOG.md"
Name: "{group}\版本说明"; Filename: "{app}\docs\stable_release.md"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\start.bat"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\start.bat"; Description: "启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
