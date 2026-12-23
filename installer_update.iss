; YGO DIY 卡工坊 更新包（只含程序本体 _internal + exe + docs，不含模型/卡库）
; 同一 AppId：检测到已安装副本时自动装回原目录，保留 models/refs/cards.cdb。
; 用法：ISCC.exe installer_update.iss
; 注意：本文件必须保持 UTF-8 with BOM（含中文），否则 ISCC 可能按 ANSI 读取乱码。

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
OutputBaseFilename=YGO-DIY-Update-{#MyAppVersion}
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
; 更新包不覆盖用户数据：模型、卡库、refs、日志、userdata 都不在 [Files] 里
UsePreviousAppDir=yes

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "dist\ygo-backend\ygo-backend.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\ygo-backend\start.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\ygo-backend\names.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\ygo-backend\ypk520\520.cdb"; DestDir: "{app}\ypk520"; Flags: ignoreversion
Source: "dist\ygo-backend\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "docs\stable_release.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "docs\tester_guide.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "docs\lora_gguf.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "docs\feedback.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "docs\release_notes_v1.0.2.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "docs\user_guide.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "lua_gen.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "backend\README.md"; DestDir: "{app}\docs"; DestName: "backend-README.md"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\start.bat"; WorkingDir: "{app}"; Comment: "启动本地服务并打开浏览器"
Name: "{group}\使用指南"; Filename: "{app}\docs\user_guide.md"
Name: "{group}\版本说明"; Filename: "{app}\docs\stable_release.md"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"

[Code]
function InitializeSetup(): Boolean;
var
  Probe: String;
begin
  Result := True;
  { 已安装副本的目录里必须有模型文件，否则提示用完整安装包；静默模式不弹窗 }
  Probe := ExpandConstant('{localappdata}\Programs\YGO DIY Card Studio\models\qwen2.5-1.5b-instruct-q4_k_m.gguf');
  if (not FileExists(Probe)) and (not WizardSilent) then
  begin
    if MsgBox('没有检测到已安装的完整版本（缺 models 目录）。' + #13#10 +
              '更新包只替换程序本体，模型不会被安装。' + #13#10#13#10 +
              '如果你还没装过，请改用完整安装包 YGO-DIY-Card-Studio-Setup-{#MyAppVersion}.exe。' + #13#10 +
              '仍要继续安装更新包吗？', mbConfirmation, MB_YESNO) = IDNO then
      Result := False;
  end;
end;
