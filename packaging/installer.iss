; Inno Setup script for SreeKa i369 Datalogger
#ifndef AppVersion
  #define AppVersion "0.2.1"
#endif

[Setup]
AppId={{6E2B6C1E-3A9D-4F0B-9C4E-1369A1B2C3D4}
AppName=SreeKa i369 Datalogger
AppVersion={#AppVersion}
AppPublisher=SreeKa
DefaultDirName={autopf}\SreeKa\i369 Datalogger
DefaultGroupName=SreeKa
OutputDir=..\installer\Output
OutputBaseFilename=SreeKa-i369-Datalogger-Setup-{#AppVersion}
SetupIconFile=..\i369\assets\i369.ico
UninstallDisplayIcon={app}\i369Datalogger.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\i369Datalogger\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\SreeKa i369 Datalogger"; Filename: "{app}\i369Datalogger.exe"
Name: "{autodesktop}\SreeKa i369 Datalogger"; Filename: "{app}\i369Datalogger.exe"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.i369proj"; ValueType: string; ValueName: ""; ValueData: "SreeKa.i369Project"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\SreeKa.i369Project"; ValueType: string; ValueName: ""; ValueData: "i369 Datalogger project"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SreeKa.i369Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\i369Datalogger.exe,0"
Root: HKA; Subkey: "Software\Classes\SreeKa.i369Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\i369Datalogger.exe"" ""%1"""

[Run]
Filename: "{app}\i369Datalogger.exe"; Description: "Start SreeKa i369 Datalogger"; Flags: nowait postinstall skipifsilent
