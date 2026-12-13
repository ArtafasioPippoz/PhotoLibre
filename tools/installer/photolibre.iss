; Installer di PhotoLibre per Windows, costruito da tools/build_bundle.py con Inno Setup 6
; dalla cartella già pronta (Python e librerie dentro):
;
;   iscc /DAppVersion=1.0 /DSourceDir=...\PhotoLibre /DIconFile=...\photolibre.ico
;        /DOutputDir=dist /DOutputName=PhotoLibre-1.0-windows-x86_64-setup photolibre.iss
;
; Installa solo per l'utente attuale, in %LOCALAPPDATA%\Programs: non servono i diritti
; di amministratore, e la cartella resta scrivibile per i modelli AI scaricati al primo uso.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #error SourceDir must be given: the ready-made PhotoLibre folder
#endif
#ifndef IconFile
  #error IconFile must be given: tools\launcher\photolibre.ico
#endif
#ifndef OutputDir
  #define OutputDir "."
#endif
#ifndef OutputName
  #define OutputName "PhotoLibre-setup"
#endif

[Setup]
AppId={{3326BEAB-C6E6-4660-B6FE-2ACC407A3A81}
AppName=PhotoLibre
AppVersion={#AppVersion}
AppPublisher=PhotoLibre
AppPublisherURL=https://github.com/ArtafasioPippoz/PhotoLibre
DefaultDirName={localappdata}\Programs\PhotoLibre
DefaultGroupName=PhotoLibre
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename={#OutputName}
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\PhotoLibre.exe
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile={#SourceDir}\LICENSE

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\PhotoLibre"; Filename: "{app}\PhotoLibre.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\PhotoLibre"; Filename: "{app}\PhotoLibre.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\PhotoLibre.exe"; Description: "{cm:LaunchProgram,PhotoLibre}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Quello che PhotoLibre ha scritto nella sua cartella: Python e modelli scaricati.
; Le librerie di foto e le preferenze (in %USERPROFILE%\PhotoLibre) restano.
Type: filesandordirs; Name: "{app}\.python"
Type: filesandordirs; Name: "{app}\photolibre\models"
Type: dirifempty; Name: "{app}"
