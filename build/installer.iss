; Inno Setup 6 script  -  https://jrsoftware.org/isinfo.php
; 1) Build the EXE first (build\build_exe.bat)   2) Open this file in Inno Setup   3) Compile
[Setup]
AppName=WhatsApp Campaigns
AppVersion=1.0.0
AppPublisher=Tech Hub
DefaultDirName={autopf}\WhatsApp Campaigns
DefaultGroupName=WhatsApp Campaigns
OutputDir=..\installer
OutputBaseFilename=WhatsAppCampaigns-Setup
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
DisableProgramGroupPage=yes

[Files]
Source: "..\dist\WhatsAppCampaigns\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\WhatsApp Campaigns"; Filename: "{app}\WhatsAppCampaigns.exe"
Name: "{autodesktop}\WhatsApp Campaigns"; Filename: "{app}\WhatsAppCampaigns.exe"

[Run]
Filename: "{app}\WhatsAppCampaigns.exe"; Description: "Launch WhatsApp Campaigns"; Flags: nowait postinstall skipifsilent
