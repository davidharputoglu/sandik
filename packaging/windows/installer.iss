; SPDX-License-Identifier: AGPL-3.0-or-later
; Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
;
; Installateur Windows personnalisable (Inno Setup 6), commun à sandik et BatiPilot.
; Compilé par GitHub Actions, par exemple :
;   Deux modes : poste de travail (fenêtre de l'application) ou serveur (tâche planifiée au démarrage,
;   pare-feu ouvert sur le port choisi, connexion obligatoire, HTTPS intégré possible).
;   iscc /DEdition=sandik /DAppName=sandik /DAppVersion=0.1.0 /DSourceDir=..\..\dist\sandik ^
;        /DIconFile=..\..\sandik\editions\sandik\favicon.ico /DLicenseFile=..\..\LICENSE ^
;        /DInfoFile=..\..\DISCLAIMER.md /DOutputDir=..\..\dist\release packaging\windows\installer.iss

#ifndef Edition
  #define Edition "sandik"
#endif
#ifndef AppName
  #define AppName "sandik"
#endif
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\..\dist\" + AppName
#endif
#ifndef OutputDir
  #define OutputDir "..\..\dist\release"
#endif
#ifndef IconFile
  #define IconFile "..\..\sandik\editions\sandik\favicon.ico"
#endif
#ifndef LicenseFile
  #define LicenseFile "..\..\LICENSE"
#endif
#ifndef InfoFile
  #define InfoFile "..\..\DISCLAIMER.md"
#endif
#define ExeName AppName + ".exe"
#if Edition == "batipilot"
  #define AppGuid "{{65807EA4-6CDB-4FBB-8689-83EDBFEEC544}"
  #define AppUrl "mailto:kasparof57@gmail.com"
#else
  #define AppGuid "{{353CA82D-4DE2-49ED-B28E-EE4ED705AD4F}"
  #define AppUrl "https://github.com/davidharputoglu/sandik"
#endif

[Setup]
AppId={#AppGuid}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=David HARPUTOGLU
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}
AppContact=kasparof57@gmail.com
AppCopyright=© 2026 David HARPUTOGLU
VersionInfoVersion={#AppVersion}
VersionInfoCompany=David HARPUTOGLU
VersionInfoDescription={#AppName} — CRM, devis et factures
; --- personnalisation
ShowLanguageDialog=yes
UsePreviousLanguage=no
DisableWelcomePage=no
DisableDirPage=no
DisableProgramGroupPage=no
AllowNoIcons=yes
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
LicenseFile={#LicenseFile}
InfoBeforeFile={#InfoFile}
; --- apparence et sortie
WizardStyle=modern
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\{#ExeName}
UninstallDisplayName={#AppName} {#AppVersion}
OutputDir={#OutputDir}
OutputBaseFilename={#LowerCase(AppName)}-{#AppVersion}-windows-x64-setup
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"
#if Edition != "batipilot"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "pt"; MessagesFile: "compiler:Languages\Portuguese.isl"
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"
  #if FileExists(CompilerPath + "Languages\Arabic.isl")
Name: "ar"; MessagesFile: "compiler:Languages\Arabic.isl"
  #endif
#endif

[CustomMessages]
ModeTitle=Installation type
ModeSubtitle=How will {#AppName} be used?
ModeText=Choose the installation type. You can change it later by running this installer again.
ModeDesktop=Workstation — {#AppName} opens in its own window on this computer
ModeServer=Server — always running, reachable from other computers, phones and the Internet (sign-in required)
ServerNeedsAdmin=Server mode needs an installation for all users (administrator rights).%n%nRestart the installer and choose "Install for all users".
PortTitle=Network port
PortSubtitle=On which port should the server listen?
PortText=Other devices will open http://<this computer>:<port>. HTTPS (secure connection) can then be enabled in Settings → Network.
PortLabel=Port (1024 to 65535):
BadPort=Enter a port between 1024 and 65535.
OpenInBrowser=Open {#AppName} in the browser
BizTitle=Your business
BizSubtitle=What kind of business do you run?
BizText=The matching modules will be downloaded and installed at first start (Internet connection needed). You can add others later in Settings → Modules.
BizBtp=Construction (building trades, renovation)
BizArtisan=Craftsman / repairs
BizCommerce=Retail / sales of goods
BizServices=Services, consulting, freelance
BizLocation=Rentals, subscriptions, maintenance contracts
BizFormation=Training
BizOther=Other / I will choose later
DataDirTitle=Data folder
DataDirSubtitle=Where should {#AppName} store its database and files?
DataDirText=Choose the data folder. A synced folder or a network drive makes backups easier.
AutoStartTask=Start {#AppName} when Windows starts
DeleteDataPrompt=Also delete your data (database, documents)?%n%n%1%n%nThis cannot be undone.
fr.ModeTitle=Type d'installation
fr.ModeSubtitle=Comment {#AppName} sera-t-il utilisé ?
fr.ModeText=Choisissez le type d'installation. Vous pourrez le changer en relançant cet installateur.
fr.ModeDesktop=Poste de travail — {#AppName} s'ouvre dans sa fenêtre, sur cet ordinateur
fr.ModeServer=Serveur — toujours en marche, accessible depuis les autres ordinateurs, les téléphones et Internet (connexion obligatoire)
fr.ServerNeedsAdmin=Le mode serveur demande une installation pour tous les utilisateurs (droits d'administrateur).%n%nRelancez l'installateur et choisissez « Installer pour tous les utilisateurs ».
fr.PortTitle=Port réseau
fr.PortSubtitle=Sur quel port le serveur doit-il écouter ?
fr.PortText=Les autres appareils ouvriront http://<cet ordinateur>:<port>. Le HTTPS (connexion sécurisée) s'active ensuite dans Paramètres → Réseau.
fr.PortLabel=Port (1024 à 65535) :
fr.BadPort=Indiquez un port entre 1024 et 65535.
fr.OpenInBrowser=Ouvrir {#AppName} dans le navigateur
fr.BizTitle=Votre activité
fr.BizSubtitle=Quel est le type de votre entreprise ?
fr.BizText=Les modules correspondants seront téléchargés et installés au premier lancement (connexion Internet nécessaire). Vous pourrez en ajouter d'autres dans Paramètres → Modules.
fr.BizBtp=Bâtiment et travaux (BTP, rénovation)
fr.BizArtisan=Artisan / dépannage
fr.BizCommerce=Commerce / vente de marchandises
fr.BizServices=Services, conseil, indépendant
fr.BizLocation=Location, abonnements, contrats d'entretien
fr.BizFormation=Formation
fr.BizOther=Autre / je choisirai plus tard
fr.DataDirTitle=Dossier des données
fr.DataDirSubtitle=Où {#AppName} doit-il enregistrer sa base et ses fichiers ?
fr.DataDirText=Choisissez le dossier des données. Un dossier synchronisé ou un disque réseau facilite les sauvegardes.
fr.AutoStartTask=Lancer {#AppName} au démarrage de Windows
fr.DeleteDataPrompt=Supprimer aussi vos données (base, documents) ?%n%n%1%n%nCette action est irréversible.
tr.ModeTitle=Kurulum türü
tr.ModeSubtitle={#AppName} nasıl kullanılacak?
tr.ModeText=Kurulum türünü seçin. Bu yükleyiciyi yeniden çalıştırarak daha sonra değiştirebilirsiniz.
tr.ModeDesktop=İş istasyonu — {#AppName} bu bilgisayarda kendi penceresinde açılır
tr.ModeServer=Sunucu — sürekli çalışır; diğer bilgisayarlardan, telefonlardan ve İnternet'ten erişilebilir (giriş zorunlu)
tr.ServerNeedsAdmin=Sunucu modu, tüm kullanıcılar için kurulum (yönetici hakları) gerektirir.%n%nYükleyiciyi yeniden başlatın ve “Tüm kullanıcılar için kur” seçeneğini seçin.
tr.PortTitle=Ağ portu
tr.PortSubtitle=Sunucu hangi portu dinlesin?
tr.PortText=Diğer cihazlar http://<bu bilgisayar>:<port> adresini açacak. HTTPS (güvenli bağlantı) daha sonra Ayarlar → Ağ bölümünden etkinleştirilebilir.
tr.PortLabel=Port (1024 - 65535):
tr.BadPort=1024 ile 65535 arasında bir port girin.
tr.OpenInBrowser={#AppName} uygulamasını tarayıcıda aç
tr.BizTitle=Faaliyetiniz
tr.BizSubtitle=İşletmenizin türü nedir?
tr.BizText=İlgili modüller ilk açılışta indirilip kurulacak (İnternet bağlantısı gerekir). Diğerlerini daha sonra Ayarlar → Modüller bölümünden ekleyebilirsiniz.
tr.BizBtp=İnşaat ve yapı işleri (tadilat)
tr.BizArtisan=Usta / tamir
tr.BizCommerce=Ticaret / mal satışı
tr.BizServices=Hizmet, danışmanlık, serbest çalışma
tr.BizLocation=Kiralama, abonelik, bakım sözleşmeleri
tr.BizFormation=Eğitim
tr.BizOther=Diğer / daha sonra seçeceğim
tr.DataDirTitle=Veri klasörü
tr.DataDirSubtitle={#AppName} veritabanını ve dosyalarını nereye kaydetsin?
tr.DataDirText=Veri klasörünü seçin. Eşitlenen bir klasör veya ağ sürücüsü yedeklemeyi kolaylaştırır.
tr.AutoStartTask={#AppName} Windows açılışında başlatılsın
tr.DeleteDataPrompt=Verileriniz de (veritabanı, belgeler) silinsin mi?%n%n%1%n%nBu işlem geri alınamaz.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "startup"; Description: "{cm:AutoStartTask}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
Name: "{code:GetDataDir}"; Permissions: users-modify; Flags: uninsneveruninstall; Check: IsAdminInstallMode
Name: "{code:GetDataDir}"; Flags: uninsneveruninstall; Check: not IsAdminInstallMode

[INI]
; lu par l'application au premier lancement (langue, dossier des données, mode et port)
Filename: "{app}\install.ini"; Section: "app"; Key: "language"; String: "{language}"
Filename: "{app}\install.ini"; Section: "app"; Key: "data_dir"; String: "{code:GetDataDir}"
Filename: "{app}\install.ini"; Section: "app"; Key: "mode"; String: "{code:GetMode}"
Filename: "{app}\install.ini"; Section: "app"; Key: "port"; String: "{code:GetPort}"; Check: IsServer
Filename: "{app}\install.ini"; Section: "app"; Key: "business"; String: "{code:GetBusiness}"; Check: HasBusiness
; mode serveur : raccourcis vers l'adresse de l'application (le serveur tourne en tâche de fond)
Filename: "{group}\{#AppName}.url"; Section: "InternetShortcut"; Key: "URL"; String: "http://localhost:{code:GetPort}/"; Check: IsServer
Filename: "{autodesktop}\{#AppName}.url"; Section: "InternetShortcut"; Key: "URL"; String: "http://localhost:{code:GetPort}/"; Tasks: desktopicon; Check: IsServer

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#ExeName}"; Check: not IsServer
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#ExeName}"; Tasks: desktopicon; Check: not IsServer
Name: "{userstartup}\{#AppName}"; Filename: "{app}\{#ExeName}"; Tasks: startup; Check: not IsServer

[Run]
; --- mode serveur : tâche planifiée au démarrage de Windows (compte système), pare-feu, démarrage immédiat
Filename: "{sys}\schtasks.exe"; Parameters: "/Create /F /TN ""{#AppName}"" /SC ONSTART /DELAY 0000:30 /RU SYSTEM /RL HIGHEST /TR ""\""{app}\{#ExeName}\"" --server"""; Flags: runhidden; Check: IsServer
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#AppName}"""; Flags: runhidden; Check: IsServer
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""{#AppName}"" dir=in action=allow protocol=TCP localport={code:GetPort}"; Flags: runhidden; Check: IsServer
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#AppName} HTTPS"""; Flags: runhidden; Check: IsServer
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""{#AppName} HTTPS"" dir=in action=allow protocol=TCP localport=80,443"; Flags: runhidden; Check: IsServer
Filename: "{sys}\schtasks.exe"; Parameters: "/Run /TN ""{#AppName}"""; Flags: runhidden; Check: IsServer
Filename: "http://localhost:{code:GetPort}/"; Description: "{cm:OpenInBrowser}"; Flags: shellexec postinstall nowait skipifsilent; Check: IsServer
; --- poste de travail
Filename: "{app}\{#ExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent; Check: not IsServer
; --- mise à jour automatique (installation silencieuse lancée par l'application) : relancer la fenêtre
Filename: "{app}\{#ExeName}"; Flags: nowait runasoriginaluser; Check: IsRelaunch

[UninstallRun]
Filename: "{sys}\schtasks.exe"; Parameters: "/End /TN ""{#AppName}"""; Flags: runhidden; RunOnceId: "EndTask"
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /F /TN ""{#AppName}"""; Flags: runhidden; RunOnceId: "DeleteTask"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#AppName}"""; Flags: runhidden; RunOnceId: "DeleteFirewall"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#AppName} HTTPS"""; Flags: runhidden; RunOnceId: "DeleteFirewallHttps"
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM {#ExeName}"; Flags: runhidden; RunOnceId: "KillApp"

[UninstallDelete]
Type: files; Name: "{app}\install.ini"
Type: files; Name: "{group}\{#AppName}.url"
Type: files; Name: "{autodesktop}\{#AppName}.url"
Type: filesandordirs; Name: "{app}\caddy"

[Code]
var
  BizPage: TInputOptionWizardPage;
  ModePage: TInputOptionWizardPage;
  PortPage: TInputQueryWizardPage;
  DataDirPage: TInputDirWizardPage;
  UninstallDataDir: String;

function IsServer(): Boolean;
begin
  Result := (ModePage <> nil) and (ModePage.SelectedValueIndex = 1);
end;

function GetMode(Param: String): String;
begin
  if IsServer then Result := 'server' else Result := 'desktop';
end;

function IsRelaunch(): Boolean;
begin
  Result := (ExpandConstant('{param:RELAUNCH|0}') = '1') and not IsServer;
end;

const
  BizIds = 'btp,artisan,commerce,services,location,formation,other';

function GetBusiness(Param: String): String;
var
  Rest: String;
  I, P: Integer;
begin
  Result := '';
  if BizPage = nil then Exit;
  Rest := BizIds + ',';
  for I := 0 to BizPage.SelectedValueIndex do
  begin
    P := Pos(',', Rest);
    Result := Copy(Rest, 1, P - 1);
    Rest := Copy(Rest, P + 1, Length(Rest));
  end;
end;

function HasBusiness(): Boolean;
begin
  Result := (BizPage <> nil) and (GetBusiness('') <> 'other');
end;

function GetPort(Param: String): String;
begin
  Result := Trim(PortPage.Values[0]);
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PortPage <> nil) and (PageID = PortPage.ID) and not IsServer;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Port: Integer;
begin
  Result := True;
  if (CurPageID = ModePage.ID) and IsServer and not IsAdminInstallMode then
  begin
    MsgBox(CustomMessage('ServerNeedsAdmin'), mbError, MB_OK);
    Result := False;
  end;
  if CurPageID = PortPage.ID then
  begin
    Port := StrToIntDef(Trim(PortPage.Values[0]), 0);
    if (Port < 1024) or (Port > 65535) then
    begin
      MsgBox(CustomMessage('BadPort'), mbError, MB_OK);
      Result := False;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
begin
  // mise à jour : arrêter le serveur en tâche de fond avant de remplacer les fichiers
  if (CurStep = ssInstall) and IsAdminInstallMode then
  begin
    Exec(ExpandConstant('{sys}\schtasks.exe'), '/End /TN "{#AppName}"', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#ExeName}', '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
  // retour au mode poste de travail : plus de tâche de fond
  if (CurStep = ssPostInstall) and IsAdminInstallMode and not IsServer then
    Exec(ExpandConstant('{sys}\schtasks.exe'), '/Delete /F /TN "{#AppName}"', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function DefaultDataDir(): String;
begin
  if IsAdminInstallMode then
    Result := ExpandConstant('{commonappdata}\{#Edition}')
  else
    Result := ExpandConstant('{localappdata}\{#Edition}');
end;

procedure InitializeWizard;
begin
  ModePage := CreateInputOptionPage(wpSelectDir, CustomMessage('ModeTitle'), CustomMessage('ModeSubtitle'),
    CustomMessage('ModeText'), True, False);
  ModePage.Add(CustomMessage('ModeDesktop'));
  ModePage.Add(CustomMessage('ModeServer'));
  ModePage.SelectedValueIndex := StrToIntDef(GetPreviousData('Mode', '0'), 0);
  PortPage := CreateInputQueryPage(ModePage.ID, CustomMessage('PortTitle'), CustomMessage('PortSubtitle'),
    CustomMessage('PortText'));
  PortPage.Add(CustomMessage('PortLabel'), False);
  PortPage.Values[0] := GetPreviousData('Port', '8460');
  DataDirPage := CreateInputDirPage(PortPage.ID, CustomMessage('DataDirTitle'), CustomMessage('DataDirSubtitle'),
    CustomMessage('DataDirText'), False, '');
  // métier (sauf édition à métier imposé) : modules téléchargés au premier lancement
  if '{#Edition}' <> 'batipilot' then
  begin
    BizPage := CreateInputOptionPage(DataDirPage.ID, CustomMessage('BizTitle'), CustomMessage('BizSubtitle'),
      CustomMessage('BizText'), True, False);
    BizPage.Add(CustomMessage('BizBtp'));
    BizPage.Add(CustomMessage('BizArtisan'));
    BizPage.Add(CustomMessage('BizCommerce'));
    BizPage.Add(CustomMessage('BizServices'));
    BizPage.Add(CustomMessage('BizLocation'));
    BizPage.Add(CustomMessage('BizFormation'));
    BizPage.Add(CustomMessage('BizOther'));
    BizPage.SelectedValueIndex := StrToIntDef(GetPreviousData('Business', '6'), 6);
  end;
  DataDirPage.Add('');
  DataDirPage.Values[0] := GetPreviousData('DataDir', DefaultDataDir());
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'DataDir', DataDirPage.Values[0]);
  SetPreviousData(PreviousDataKey, 'Mode', IntToStr(ModePage.SelectedValueIndex));
  if BizPage <> nil then SetPreviousData(PreviousDataKey, 'Business', IntToStr(BizPage.SelectedValueIndex));
  SetPreviousData(PreviousDataKey, 'Port', Trim(PortPage.Values[0]));
end;

function GetDataDir(Param: String): String;
begin
  Result := DataDirPage.Values[0];
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    UninstallDataDir := GetIniString('app', 'data_dir', '', ExpandConstant('{app}\install.ini'));
  if (CurUninstallStep = usPostUninstall) and (UninstallDataDir <> '') and DirExists(UninstallDataDir) then
    if SuppressibleMsgBox(FmtMessage(CustomMessage('DeleteDataPrompt'), [UninstallDataDir]),
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(UninstallDataDir, True, True, True);
end;
