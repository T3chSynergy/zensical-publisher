#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Schritt 5 der Installation: das Portal als Anwendung in einer vorhandenen IIS-Site.

.DESCRIPTION
    Auszuführen als lokaler Administrator auf dem Publisher-Server, nach den
    Schritten 1 bis 3 (siehe docs/betrieb-windows.md). Das Portal läuft unter
    demselben Dienstkonto wie der Publisher: Es schreibt portal.db, liest die
    Quellordner und den Ordner der Wissens-Site und startet zensical-publisher als
    eigenen Prozess. Seine Zeitsteuerung läuft im App-Pool, der deshalb dauerhaft
    laufen muss.

    Das Portal wird als Anwendung in einer vorhandenen Website angelegt (z. B. der
    Site, in der schon das Portal von owui-folder-sync läuft). Bindungen,
    Zertifikat und die übrigen Anwendungen der Site bleiben unverändert.

    Das Skript ist idempotent. Erneut ausgeführt mit einem neueren Stand
    aktualisiert es die Programmdateien; appsettings.Production.json bleibt,
    solange keiner der Einstellungs-Parameter angegeben wird.

    Schritte:

    1. IIS mit Windows-Authentifizierung, Anwendungsinitialisierung und
       Verwaltungsskripten (Windows-Features), ASP.NET Core Module V2 prüfen.
    2. Programmdateien nach <InstallDir>\portal kopieren (App-Pool dafür kurz anhalten).
    3. appsettings.Production.json schreiben.
    4. config.yaml um den Abschnitt "portal" ergänzen (falls er fehlt) und
       portal.db mit "zensical-publisher portal init-db" anlegen bzw. anheben.
    5. App-Pool "zensical-publisher-portal": ohne .NET-CLR, Identität =
       Dienstkonto, Benutzerprofil laden, Dauerbetrieb (AlwaysRunning, kein
       Leerlauf-Timeout, kein zeitgesteuertes Recycling).
    6. Anwendung <AppPath> in der Site, preloadEnabled, nur Windows-Anmeldung.
       Entschlüsselt die Site Kerberos mit dem Konto ihres App-Pools
       (useAppPoolCredentials), kann der App-Pool des Portals diese Tickets
       nicht lesen; für die Anwendung gilt dann nur NTLM.
    7. Zeitsteuerung übernehmen: Die Uhrzeiten der Aufgabe
       "\zensical-publisher\Veroeffentlichen" werden Zeitpläne für alle Websites,
       die Aufgabe wird ausgeschaltet (nicht mit -KeepWindowsTask). Aufgabe
       "\zensical-publisher\Ueberwachung" anlegen: stündlich
       "portal check-scheduler" (Ereignis 2010, wenn die Zeitsteuerung steht).

    Das Portal selbst wird nicht hier gebaut. Den Stand erzeugt
    "dotnet publish portal/src/ZensicalPublisher.Portal -c Release -o <Ordner>"
    oder das Artefakt "zensical-portal" aus GitHub Actions.

.PARAMETER ServiceAccount
    Dienstkonto des Publishers: "FIRMA\gmsa-publisher$" oder "FIRMA\svc-publisher".

.PARAMETER Credential
    Nur für ein normales Konto: Benutzer und Kennwort (für App-Pool und Aufgabe).
    Ohne Angabe wird gefragt.

.PARAMETER PortalPath
    Ordner mit dem veröffentlichten Portal (enthält ZensicalPublisher.Portal.dll).

.PARAMETER SiteName
    Vorhandene Website im IIS, in der das Portal als Anwendung angelegt wird.

.PARAMETER AppPath
    Pfad der Anwendung in der Site. Vorgabe: /wissen-portal

.PARAMETER HostName
    Optional: Name für die Adresse am Ende und den Aufruftest. Vorgabe: Hostname
    aus der Bindung der Site, sonst der FQDN des Servers.

.PARAMETER AdminGroups
    Windows-Gruppen der Portal-Admins, z. B. 'FIRMA\Wissen-Admins'. Bei der
    Erstinstallation Pflicht. Sie dürfen auch jede Vorschau sehen
    (portal.preview_groups in config.yaml, nur beim ersten Anlegen).

.PARAMETER DefaultDomain
    NetBIOS-Name der Domäne für Gruppen ohne Präfix. Vorgabe: Domäne des Admins.

.PARAMETER SiteUrl
    Adresse der Wissens-Site für Links. Vorgabe: zensical.base_url aus config.yaml.

.PARAMETER PublishRoot
    Ordner der Wissens-Site (für die Liste der Versionen). Vorgabe: publish.root
    aus config.yaml.

.PARAMETER MinMinutesBetweenRuns
    Mindestabstand in Minuten zwischen zwei Aufträgen eines Bereichs für
    Bearbeiter (Vorgabe 5, 0 = keine Sperre). Für Admins gilt keine Sperre.

.PARAMETER KeepWindowsTask
    Die Aufgabe "Veroeffentlichen" nicht ausschalten und keine Zeitpläne anlegen.

.EXAMPLE
    .\Install-ZpPortal.ps1 -ServiceAccount 'FIRMA\gmsa-publisher$' -PortalPath C:\Temp\zensical-portal `
        -SiteName 'Portale' -AdminGroups 'FIRMA\Wissen-Admins'
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string] $ServiceAccount,

    [System.Management.Automation.PSCredential] $Credential,

    [Parameter(Mandatory)]
    [string] $PortalPath,

    [Parameter(Mandatory)]
    [string] $SiteName,

    [ValidatePattern('^/?[A-Za-z0-9._-]+/?$')]
    [string] $AppPath = '/wissen-portal',

    [string] $HostName,

    [string[]] $AdminGroups,

    [string] $DefaultDomain,

    [string] $SiteUrl,

    [string] $PublishRoot,

    [ValidateRange(0, 1440)]
    [int] $MinMinutesBetweenRuns = 5,

    [switch] $KeepWindowsTask,

    [string] $InstallDir = (Join-Path $env:ProgramFiles 'zensical-publisher'),

    [string] $DataDir = (Join-Path $env:ProgramData 'zensical-publisher'),

    [switch] $SkipTest
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

Import-Module (Join-Path $PSScriptRoot 'ZensicalPublisher.Deploy.psm1') -Force
$defaults = Get-ZpDefault

$appName = $AppPath.Trim('/')
$PortalPath = (Resolve-Path -LiteralPath $PortalPath).Path
if (-not (Test-Path -LiteralPath (Join-Path $PortalPath 'ZensicalPublisher.Portal.dll'))) {
    throw "In '$PortalPath' fehlt ZensicalPublisher.Portal.dll. Bitte den veröffentlichten Stand angeben (dotnet publish)."
}
$portalDir = Join-Path $InstallDir 'portal'
$toolExe = Join-Path $InstallDir 'venv\Scripts\zensical-publisher.exe'
$wrapper = Join-Path $InstallDir 'app\deploy\windows\Invoke-ZensicalPublisher.ps1'
$configFile = Join-Path $DataDir 'config.yaml'
$database = Join-Path $DataDir 'portal.db'
$settingsFile = Join-Path $portalDir 'appsettings.Production.json'
if (-not (Test-Path -LiteralPath $toolExe)) {
    throw "zensical-publisher ist nicht installiert ($toolExe fehlt). Zuerst Install-ZpUv.ps1 und Install-ZpProgram.ps1 ausführen."
}
if (-not (Test-Path -LiteralPath $configFile)) {
    throw "$configFile fehlt. Zuerst Initialize-ZpDataDir.ps1 ausführen."
}

function Get-ConfigValue([string] $Key) {
    # Einfacher Wert aus config.yaml (eingerückter Schlüssel, z. B. "  root: ...")
    $line = Select-String -LiteralPath $configFile -Pattern "^\s+$Key\s*:\s*(\S.*?)\s*$" | Select-Object -First 1
    if ($line) { $line.Matches[0].Groups[1].Value.Trim('"', "'") }
}

# 0. Konto ---------------------------------------------------------------------
Write-ZpStep 'Dienstkonto'
$svc = Resolve-ZpAccount -Name $ServiceAccount
if (-not $svc.IsGmsa) {
    if (-not $Credential) {
        $Credential = Get-Credential -UserName $svc.Account -Message "Kennwort von $($svc.Account) für App-Pool und Aufgabe"
    }
    $svc.Credential = $Credential
}
Write-ZpOk "$($svc.Account) ($($svc.Sid.Value))"

# 1. IIS ----------------------------------------------------------------------
Write-ZpStep 'IIS und ASP.NET Core Module'
if (Get-Command Install-WindowsFeature -ErrorAction SilentlyContinue) {
    # Web-AppInit: Anwendungsinitialisierung (preloadEnabled), damit die Zeitsteuerung
    # nach jedem Start des App-Pools sofort läuft, nicht erst beim ersten Aufruf.
    $features = 'Web-Server', 'Web-Windows-Auth', 'Web-AppInit', 'Web-Scripting-Tools', 'Web-Mgmt-Console'
    $missing = @($features | Where-Object { -not (Get-WindowsFeature -Name $_).Installed })
    if ($missing) {
        Write-ZpInfo "Installiere Windows-Features: $($missing -join ', ') (dauert oft einige Minuten) ..."
        $ProgressPreference = 'Continue'
        $result = Install-WindowsFeature -Name $missing
        $ProgressPreference = 'SilentlyContinue'
        if (-not $result.Success) { throw "Install-WindowsFeature ist fehlgeschlagen ($($result.ExitCode))." }
        if ($result.RestartNeeded -eq 'Yes') {
            Write-Warning 'Windows meldet: Neustart nötig, damit die Features vollständig aktiv sind.'
        }
    }
    Write-ZpOk 'IIS mit Windows-Authentifizierung und Anwendungsinitialisierung ist installiert.'
}
else {
    Write-Warning ('Install-WindowsFeature fehlt (kein Windows Server?). IIS, Windows-Authentifizierung, ' +
        'Anwendungsinitialisierung und die IIS-Verwaltungsskripte müssen installiert sein.')
}
$ancm = Join-Path $env:ProgramFiles 'IIS\Asp.Net Core Module\V2\aspnetcorev2.dll'
if (-not (Test-Path -LiteralPath $ancm)) {
    throw ('Das ASP.NET Core Module V2 fehlt. Bitte das ".NET 10 Hosting Bundle" installieren ' +
        '(https://dotnet.microsoft.com/download/dotnet/10.0, "Hosting Bundle") und das Skript erneut starten.')
}
Write-ZpOk 'ASP.NET Core Module V2 ist installiert.'
Import-Module WebAdministration
if (-not (Test-Path "IIS:\Sites\$SiteName")) {
    $names = (Get-Website | ForEach-Object { $_.Name }) -join ', '
    throw "Die Website '$SiteName' gibt es nicht. Vorhanden: $names"
}
if (Get-WebVirtualDirectory -Site $SiteName -Name $appName) {
    throw "In '$SiteName' gibt es '/$appName' schon als virtuelles Verzeichnis. Bitte anderen -AppPath wählen."
}

# 2. Programmdateien ----------------------------------------------------------
Write-ZpStep "Programmdateien nach $portalDir"
$pool = $defaults.PortalAppPool
$poolExists = Test-Path "IIS:\AppPools\$pool"
# Ein laufender Publisher ist ein eigener Prozess und läuft beim Anhalten des App-Pools weiter.
if ($poolExists -and (Get-WebAppPoolState -Name $pool).Value -eq 'Started') {
    Stop-WebAppPool -Name $pool
    for ($i = 0; $i -lt 30 -and (Get-WebAppPoolState -Name $pool).Value -ne 'Stopped'; $i++) { Start-Sleep -Seconds 1 }
}
if (-not (Test-Path -LiteralPath $portalDir)) { New-Item -ItemType Directory -Path $portalDir | Out-Null }
# /MIR ohne die Einstellungen des Servers und ohne Logs
& robocopy.exe $PortalPath $portalDir /MIR /NFL /NDL /NJH /NJS /NP /XF appsettings.Production.json /XD logs | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy ist fehlgeschlagen (Exit-Code $LASTEXITCODE)." }
Write-ZpOk 'kopiert.'

# 3. Einstellungen ------------------------------------------------------------
Write-ZpStep 'Einstellungen (appsettings.Production.json)'
$settingNames = 'AdminGroups', 'DefaultDomain', 'SiteUrl', 'PublishRoot', 'MinMinutesBetweenRuns'
$given = @($settingNames | Where-Object { $PSBoundParameters.ContainsKey($_) })
if ((Test-Path -LiteralPath $settingsFile) -and -not $given) {
    Write-ZpOk "$settingsFile ist vorhanden und bleibt unverändert."
    $AdminGroups = @((Get-Content -LiteralPath $settingsFile -Raw -Encoding UTF8 | ConvertFrom-Json).Portal.AdminGroups)
}
else {
    # Vorhandene Werte bleiben, nur die angegebenen Parameter werden ersetzt.
    $old = $null
    if (Test-Path -LiteralPath $settingsFile) {
        $old = (Get-Content -LiteralPath $settingsFile -Raw -Encoding UTF8 | ConvertFrom-Json).Portal
    }
    $oldValue = {
        param([string] $Name)
        if ($old -and $old.PSObject.Properties[$Name]) { $old.$Name }
    }
    if (-not $PSBoundParameters.ContainsKey('AdminGroups')) { $AdminGroups = & $oldValue 'AdminGroups' }
    if (-not $AdminGroups) {
        throw 'Bei der Erstinstallation -AdminGroups angeben (Windows-Gruppe der Portal-Admins).'
    }
    if (-not $DefaultDomain) { $DefaultDomain = & $oldValue 'DefaultDomain' }
    if (-not $DefaultDomain) { $DefaultDomain = $env:USERDOMAIN }
    if (-not $SiteUrl) { $SiteUrl = & $oldValue 'SiteUrl' }
    if (-not $SiteUrl) { $SiteUrl = Get-ConfigValue 'base_url' }
    if (-not $PublishRoot) { $PublishRoot = & $oldValue 'PublishRoot' }
    if (-not $PublishRoot) { $PublishRoot = Get-ConfigValue 'root' }
    $releasesDir = Get-ConfigValue 'releases_dir'
    if (-not $releasesDir) { $releasesDir = '_releases' }
    if (-not $PSBoundParameters.ContainsKey('MinMinutesBetweenRuns')) {
        $oldMinutes = & $oldValue 'MinMinutesBetweenRuns'
        if ($null -ne $oldMinutes) { $MinMinutesBetweenRuns = [int] $oldMinutes }
    }
    if (-not $PublishRoot) { Write-Warning 'publish.root fehlt in config.yaml: Das Portal zeigt keine Versionen.' }
    $settings = [ordered]@{
        Portal = [ordered]@{
            Database              = $database
            AdminGroups           = @($AdminGroups)
            DefaultDomain         = $DefaultDomain
            SiteUrl               = $SiteUrl
            PublishRoot           = $PublishRoot
            ReleasesDir           = $releasesDir
            MinMinutesBetweenRuns = $MinMinutesBetweenRuns
            PublisherExecutable   = $toolExe
            PublisherConfig       = $configFile
        }
    }
    $json = $settings | ConvertTo-Json -Depth 4
    [IO.File]::WriteAllText($settingsFile, $json, (New-Object Text.UTF8Encoding $false))
    Write-ZpOk "$settingsFile geschrieben (Mindestabstand für Bearbeiter: $MinMinutesBetweenRuns Minuten)."
}

# 4. Datenbank ----------------------------------------------------------------
Write-ZpStep 'Portal-Datenbank'
if (-not (Select-String -LiteralPath $configFile -Pattern '^portal:' -Quiet)) {
    $groups = (@($AdminGroups) | ForEach-Object { "'" + ($_ -replace "'", "''") + "'" }) -join ', '
    $block = ("`r`n# Portal (eingetragen von Install-ZpPortal.ps1)`r`nportal:`r`n  database: {0}`r`n" +
        "  # dürfen jede Vorschau sehen (zusätzlich zu den edit_groups des Bereichs)`r`n" +
        "  preview_groups: [{1}]`r`n") -f $database, $groups
    [IO.File]::AppendAllText($configFile, $block, (New-Object Text.UTF8Encoding $false))
    Write-ZpOk "Abschnitt 'portal' in $configFile ergänzt."
}
else {
    Write-ZpOk "$configFile enthält den Abschnitt 'portal'."
}
$env:PYTHONUTF8 = '1'
Invoke-ZpNative -FilePath $toolExe -Description 'zensical-publisher portal init-db' `
    -ArgumentList @('--config', $configFile, 'portal', 'init-db')
# Die Datei erbt die Rechte des Datenordners (Dienstkonto: Ändern). SQLite legt
# daneben -wal und -shm an; dafür braucht das Konto Schreibrechte im Ordner.

# 5. App-Pool -----------------------------------------------------------------
Write-ZpStep "App-Pool '$pool'"
if (-not $poolExists) { New-WebAppPool -Name $pool | Out-Null }
$poolPath = "IIS:\AppPools\$pool"
Set-ItemProperty $poolPath -Name managedRuntimeVersion -Value ''
# Dauerbetrieb: Der App-Pool trägt die Zeitsteuerung und darf nicht im Leerlauf
# beendet oder alle 29 Stunden recycelt werden.
Set-ItemProperty $poolPath -Name startMode -Value 'AlwaysRunning'
Set-ItemProperty $poolPath -Name autoStart -Value $true
Set-ItemProperty $poolPath -Name processModel.idleTimeout -Value ([TimeSpan]::Zero)
Set-ItemProperty $poolPath -Name recycling.periodicRestart.time -Value ([TimeSpan]::Zero)
Set-ItemProperty $poolPath -Name processModel.loadUserProfile -Value $true
Set-ItemProperty $poolPath -Name processModel.identityType -Value 3  # SpecificUser
Set-ItemProperty $poolPath -Name processModel.userName -Value $svc.Account
if ($svc.IsGmsa) {
    Set-ItemProperty $poolPath -Name processModel.password -Value ''
}
else {
    Set-ItemProperty $poolPath -Name processModel.password -Value $svc.Credential.GetNetworkCredential().Password
}
Write-ZpOk "läuft als $($svc.Account), ohne .NET-CLR, Benutzerprofil wird geladen, dauerhaft aktiv."

# 6. Anwendung ----------------------------------------------------------------
Write-ZpStep "Anwendung '/$appName' in der Website '$SiteName'"
$appItem = "IIS:\Sites\$SiteName\$appName"
if (-not (Get-WebApplication -Site $SiteName -Name $appName)) {
    New-WebApplication -Site $SiteName -Name $appName -PhysicalPath $portalDir -ApplicationPool $pool | Out-Null
    Write-ZpOk "Anwendung /$appName angelegt."
}
else {
    Set-ItemProperty $appItem -Name physicalPath -Value $portalDir
    Set-ItemProperty $appItem -Name applicationPool -Value $pool
    Write-ZpOk "Anwendung /$appName ist vorhanden, Pfad und App-Pool gesetzt."
}
# Anwendung beim Start des App-Pools laden, nicht erst beim ersten Aufruf.
Set-ItemProperty $appItem -Name preloadEnabled -Value $true
$location = "$SiteName/$appName"

$auth = 'system.webServer/security/authentication'
$psPath = 'MACHINE/WEBROOT/APPHOST'
Set-WebConfigurationProperty -PSPath $psPath -Location $location -Filter "$auth/anonymousAuthentication" -Name enabled -Value $false
Set-WebConfigurationProperty -PSPath $psPath -Location $location -Filter "$auth/windowsAuthentication" -Name enabled -Value $true
$useApc = (Get-WebConfigurationProperty -PSPath $psPath -Location $SiteName `
        -Filter "$auth/windowsAuthentication" -Name useAppPoolCredentials).Value
$appcmd = Join-Path $env:SystemRoot 'System32\inetsrv\appcmd.exe'
if ($useApc) {
    # Die Site entschlüsselt Kerberos mit dem Konto ihres App-Pools; das Portal läuft
    # unter einem anderen Konto und könnte die Tickets nicht lesen. Also nur NTLM.
    Invoke-ZpNative -FilePath $appcmd -Description 'appcmd (Anbieter NTLM)' -ArgumentList @(
        'set', 'config', $location, "-section:$auth/windowsAuthentication",
        '/~providers', "/+providers.[value='NTLM']", '/commit:apphost')
    Write-ZpOk ('Nur Windows-Anmeldung, anonym aus. Die Site nutzt useAppPoolCredentials, ' +
        'deshalb meldet sich das Portal per NTLM an.')
}
else {
    # Kerberos wie bei der Site (Computerkonto); eine frühere Einschränkung auf NTLM entfernen.
    try {
        Clear-WebConfiguration -PSPath $psPath -Location $location -Filter "$auth/windowsAuthentication/providers" `
            -ErrorAction SilentlyContinue
    }
    catch {
        Write-Verbose "Keine eigenen Anbieter für $location`: $($_.Exception.Message)"
    }
    Write-ZpOk 'Nur Windows-Anmeldung (Kerberos/NTLM wie bei der Site), anonym aus.'
}

$binding = @(Get-WebBinding -Name $SiteName | Where-Object { $_.protocol -in 'https', 'http' } |
        Sort-Object { $_.protocol -ne 'https' }) | Select-Object -First 1
if (-not $binding) { throw "Die Website '$SiteName' hat keine HTTP- oder HTTPS-Bindung." }
$protocol = $binding.protocol
$parts = $binding.bindingInformation.Split(':')
$port = [int]$parts[1]
if (-not $HostName) {
    $HostName = if ($parts[2]) { $parts[2] } else { [Net.Dns]::GetHostEntry($env:COMPUTERNAME).HostName }
}
$isDefaultPort = ($protocol -eq 'https' -and $port -eq 443) -or ($protocol -eq 'http' -and $port -eq 80)
$baseUrl = if ($isDefaultPort) { "${protocol}://$HostName/$appName/" } else { "${protocol}://$HostName`:$port/$appName/" }
Write-ZpOk "Bindungen und Zertifikat der Site bleiben unverändert ($protocol, Port $port)."
if ($protocol -ne 'https') { Write-Warning "Die Site '$SiteName' hat keine HTTPS-Bindung. Im Betrieb HTTPS verwenden." }

Start-WebAppPool -Name $pool -ErrorAction SilentlyContinue
if ((Get-Website -Name $SiteName).State -ne 'Started') {
    Write-Warning "Die Website '$SiteName' läuft nicht. Das Portal und seine Zeitsteuerung starten erst mit ihr."
}

# 7. Zeitsteuerung ------------------------------------------------------------
Write-ZpStep 'Zeitsteuerung im Portal'
$runTask = Get-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $defaults.RunTaskName -ErrorAction SilentlyContinue
if ($KeepWindowsTask) {
    Write-ZpOk 'Aufgabe "Veroeffentlichen" bleibt wie sie ist (-KeepWindowsTask).'
}
elseif ($runTask) {
    $triggers = @($runTask.Triggers | Where-Object { $_.StartBoundary })
    $interval = @($triggers | Where-Object { $_.Repetition -and $_.Repetition.Interval })
    if ($interval -or -not $triggers) {
        # Wiederholung (-EveryMinutes) kennt das Portal nicht; feste Uhrzeiten legt der Admin an.
        Write-Warning ('Die Aufgabe "Veroeffentlichen" läuft in Abständen statt zu festen Uhrzeiten und bleibt ' +
            "wie sie ist. Zeitpläne im Portal anlegen (${baseUrl}admin/zeitplaene) und die Aufgabe danach ausschalten.")
    }
    else {
        $times = @($triggers | ForEach-Object { ([datetime]$_.StartBoundary).ToString('HH:mm') } | Sort-Object -Unique)
        $ensure = @('--config', $configFile, 'portal', 'ensure-schedule')
        foreach ($t in $times) { $ensure += '--time', $t }
        # War die Aufgabe aus (vor der Abnahme), bleiben auch die Zeitpläne aus.
        if ($runTask.State -eq 'Disabled') { $ensure += '--disabled' }
        Invoke-ZpNative -FilePath $toolExe -ArgumentList $ensure -Description 'zensical-publisher portal ensure-schedule'
        if ($runTask.State -ne 'Disabled') {
            Disable-ScheduledTask -InputObject $runTask | Out-Null
            Write-ZpOk "$($defaults.TaskPath)$($defaults.RunTaskName): ausgeschaltet, die Läufe startet jetzt das Portal."
        }
    }
}
else {
    Write-ZpOk "Keine Aufgabe $($defaults.RunTaskName); Zeitpläne im Portal anlegen."
}
# Wächter: meldet Ereignis 2010, wenn die Zeitsteuerung steht (App-Pool aus, Kennwort falsch).
if (-not (Test-Path -LiteralPath $wrapper)) { throw "$wrapper fehlt. Zuerst Install-ZpProgram.ps1 ausführen." }
$watchArgs = ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{0}" -Command check -InstallDir "{1}" -DataDir "{2}"' -f
    $wrapper, $InstallDir, $DataDir)
$watchAction = New-ScheduledTaskAction -Execute (Get-ZpPowerShellExe) -Argument $watchArgs -WorkingDirectory $DataDir
$watchTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Hours 1)
$watchSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ZpTask -TaskPath $defaults.TaskPath -TaskName $defaults.WatchTaskName -Account $svc `
    -Action $watchAction -Trigger $watchTrigger -Settings $watchSettings `
    -Description 'zensical-publisher: prüft stündlich die Zeitsteuerung im Portal (portal check-scheduler, Ereignis 2010)'
Write-ZpOk "$($defaults.TaskPath)$($defaults.WatchTaskName): stündlich"

# 8. Test ---------------------------------------------------------------------
if (-not $SkipTest) {
    Write-ZpStep 'Aufruf prüfen'
    try {
        $res = Invoke-WebRequest -Uri $baseUrl -UseDefaultCredentials -UseBasicParsing -TimeoutSec 60
        Write-ZpOk "$baseUrl antwortet mit $($res.StatusCode)."
    }
    catch {
        Write-Warning "$baseUrl antwortet nicht wie erwartet: $($_.Exception.Message). Siehe Ereignisprotokoll (IIS AspNetCore Module V2)."
    }
}

Write-ZpStep 'Portal installiert'
Write-ZpInfo "Adresse:       $baseUrl"
Write-ZpInfo "Programm:      $portalDir"
Write-ZpInfo "Einstellungen: $settingsFile"
Write-ZpInfo "Datenbank:     $database"
Write-ZpInfo "Zeitpläne:     ${baseUrl}admin/zeitplaene"

# Exit-Code von robocopy nicht an den Aufrufer durchreichen
exit 0
