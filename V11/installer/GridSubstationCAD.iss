; Установщик Grid Substation CAD. Собирается через build_installer.bat.
#define AppName "Grid Substation CAD"
#define AppExe "GridSubstationCAD.exe"

[Setup]
AppId={{6F1B2C7E-4D3A-4B8E-9C21-5A7D3E9F0B11}
AppName={#AppName}
AppVersion=11
AppPublisher=Madi
DefaultDirName={localappdata}\Programs\GridSubstationCAD
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
OutputDir=output
OutputBaseFilename=GridSubstationCAD_Setup_v11
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExe}
DisableProgramGroupPage=yes

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "psnet"; Description: "Открывать файлы .psnet этой программой"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\GridSubstationCAD\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Удалить {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.psnet"; ValueType: string; ValueData: "GridSubstation.Project"; Flags: uninsdeletevalue; Tasks: psnet
Root: HKA; Subkey: "Software\Classes\GridSubstation.Project"; ValueType: string; ValueData: "Проект сети ПС"; Flags: uninsdeletekey; Tasks: psnet
Root: HKA; Subkey: "Software\Classes\GridSubstation.Project\DefaultIcon"; ValueType: string; ValueData: "{app}\{#AppExe},0"; Tasks: psnet
Root: HKA; Subkey: "Software\Classes\GridSubstation.Project\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: psnet

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\map_tile_cache"
