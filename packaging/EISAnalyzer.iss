; Inno Setup script: produces dist\EIS-Analyzer-Setup.exe (a normal Windows installer)
#define AppName "EIS Analyzer"
#define AppVersion "1.0.0"
[Setup]
AppId={{6B0E9C1E-5D2A-4F7E-9B57-1E2D0C3A9F11}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Aritra Jana, Purdue University
AppPublisherURL=https://github.com/AritraJana1810/EIS-Analyzer
AppCopyright=Copyright (C) 2026 Aritra Jana
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=EIS-Analyzer-Setup
SetupIconFile=..\eisanalyzer\gui\resources\app_icon.ico
UninstallDisplayIcon={app}\EIS Analyzer.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequiredOverridesAllowed=dialog
ChangesAssociations=yes
ArchitecturesInstallIn64BitMode=x64compatible
[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: unchecked
Name: "assoc"; Description: "Open .mpr files with {#AppName}"; Flags: unchecked
[Files]
Source: "..\dist\EIS Analyzer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\EIS Analyzer.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\EIS Analyzer.exe"; Tasks: desktopicon
[Registry]
Root: HKA; Subkey: "Software\Classes\.mpr\OpenWithProgids"; ValueType: string; ValueName: "EISAnalyzer.mpr"; ValueData: ""; Flags: uninsdeletevalue; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\EISAnalyzer.mpr"; ValueType: string; ValueName: ""; ValueData: "BioLogic EC-Lab data"; Flags: uninsdeletekey; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\EISAnalyzer.mpr\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\EIS Analyzer.exe,0"; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\EISAnalyzer.mpr\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\EIS Analyzer.exe"" ""%1"""; Tasks: assoc
[Run]
Filename: "{app}\EIS Analyzer.exe"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
