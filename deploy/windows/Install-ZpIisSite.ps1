#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Richtet auf dem Webserver die IIS-Site für die veröffentlichten Websites ein.

.DESCRIPTION
    Läuft auf dem Webserver (nicht zwingend auf dem Server des Publishers). Das Skript

    1. installiert die nötigen IIS-Bestandteile: statische Inhalte,
       Windows-Authentifizierung, URL-Autorisierung, Verwaltungsskripte,
    2. legt den Ordner der Site an und setzt feste Rechte: SYSTEM und
       Administratoren Vollzugriff, das Dienstkonto des Publishers Ändern, der
       Anwendungspool Lesen, sonst niemand. Leser brauchen keine NTFS-Rechte:
       Wer was lesen darf, regeln die web.config-Dateien, die der Publisher je
       Website schreibt (IIS-URL-Autorisierung).
    3. legt Anwendungspool und Site an (oder passt sie an),
    4. stellt die Site ein (in applicationHost.config, nicht im Ordner der Site):
       - anonyme Anmeldung aus, Windows-Anmeldung an,
       - Dateien liest der Anwendungspool, nicht der angemeldete Benutzer
         (authenticatedUserOverride = UseWorkerProcessUser),
       - der Ordner mit früheren Versionen ist nie abrufbar (hiddenSegments),
       - MIME-Typen für .json, .woff2 und .webmanifest, falls sie fehlen,
    5. gibt optional den Ordner als SMB-Freigabe für das Dienstkonto frei
       (Ändern), damit der Publisher von einem anderen Server dorthin schreibt.

    Erneut ausgeführt stellt das Skript denselben Zustand wieder her.

.PARAMETER SiteName
    Name der IIS-Site. Vorgabe: wissen

.PARAMETER PhysicalPath
    Ordner der Site, z. B. "D:\wissen". Entspricht publish.root in config.yaml
    (bzw. der Freigabe darauf).

.PARAMETER PublisherAccount
    Dienstkonto des Publishers, z. B. "FIRMA\gmsa-publisher$" oder "FIRMA\svc-publisher".

.PARAMETER Port
    HTTP-Port der Bindung. Vorgabe: 80. HTTPS-Bindung und Zertifikat richtet die
    Administration selbst ein.

.PARAMETER HostHeader
    Optional: Hostname der Bindung, z. B. "wissen.firma.local".

.PARAMETER ReleasesDir
    Ordner für frühere Versionen (publish.releases_dir). Vorgabe: _releases

.PARAMETER ShareName
    Optional: Name einer SMB-Freigabe auf den Ordner, z. B. "wissen$".

.EXAMPLE
    .\Install-ZpIisSite.ps1 -PhysicalPath 'D:\wissen' -PublisherAccount 'FIRMA\gmsa-publisher$' `
        -HostHeader 'wissen.firma.local' -ShareName 'wissen$'
#>
[CmdletBinding()]
param(
    [ValidatePattern('^[\w.-]+$')]
    [string] $SiteName = 'wissen',

    [Parameter(Mandatory)]
    [string] $PhysicalPath,

    [Parameter(Mandatory)]
    [string] $PublisherAccount,

    [ValidateRange(1, 65535)]
    [int] $Port = 80,

    [string] $HostHeader = '',

    [ValidatePattern('^[\w.-]+$')]
    [string] $ReleasesDir = '_releases',

    [ValidatePattern('^[\w.-]+\$?$')]
    [string] $ShareName
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'ZensicalPublisher.Deploy.psm1') -Force

Write-ZpStep 'Dienstkonto des Publishers'
$svc = Resolve-ZpAccount -Name $PublisherAccount
Write-ZpOk "$($svc.Account) ($($svc.Sid.Value))"

Write-ZpStep 'IIS-Bestandteile'
if (Get-Command Install-WindowsFeature -ErrorAction SilentlyContinue) {
    $features = 'Web-Server', 'Web-Static-Content', 'Web-Default-Doc', 'Web-Http-Errors',
    'Web-Windows-Auth', 'Web-Url-Auth', 'Web-Filtering', 'Web-Scripting-Tools'
    $result = Install-WindowsFeature -Name $features
    if (-not $result.Success) { throw 'Install-WindowsFeature ist fehlgeschlagen.' }
    if ($result.RestartNeeded -eq 'Yes') { Write-Warning 'Windows verlangt einen Neustart.' }
}
else {
    # Windows 10/11 (Test-Rechner): optionale Features statt Serverrollen
    $features = 'IIS-WebServerRole', 'IIS-WebServer', 'IIS-StaticContent', 'IIS-DefaultDocument',
    'IIS-HttpErrors', 'IIS-WindowsAuthentication', 'IIS-URLAuthorization', 'IIS-RequestFiltering',
    'IIS-ManagementScriptingTools'
    Enable-WindowsOptionalFeature -Online -FeatureName $features -All -NoRestart | Out-Null
}
Import-Module WebAdministration
Write-ZpOk 'vorhanden.'

$appPool = $SiteName
Write-ZpStep "Anwendungspool '$appPool'"
$poolPath = "IIS:\AppPools\$appPool"
if (-not (Test-Path -LiteralPath $poolPath)) {
    New-WebAppPool -Name $appPool | Out-Null
    Write-ZpInfo 'angelegt.'
}
Set-ItemProperty -LiteralPath $poolPath -Name managedRuntimeVersion -Value ''
Set-ItemProperty -LiteralPath $poolPath -Name processModel.identityType -Value 'ApplicationPoolIdentity'
$poolSid = (New-Object System.Security.Principal.NTAccount "IIS AppPool\$appPool").Translate(
    [System.Security.Principal.SecurityIdentifier])
Write-ZpOk "ohne .NET, Identität IIS AppPool\$appPool"

Write-ZpStep "Ordner $PhysicalPath"
if (-not (Test-Path -LiteralPath $PhysicalPath)) {
    New-Item -ItemType Directory -Path $PhysicalPath | Out-Null
    Write-ZpInfo 'angelegt.'
}
Set-ZpAcl -Path $PhysicalPath -AccountSid $svc.Sid -AccountRights Modify -ReadSid $poolSid
Write-ZpOk "Rechte: SYSTEM und Administratoren Vollzugriff, $($svc.Account) Ändern, IIS AppPool\$appPool Lesen."

Write-ZpStep "Site '$SiteName'"
$sitePath = "IIS:\Sites\$SiteName"
if (-not (Test-Path -LiteralPath $sitePath)) {
    New-Website -Name $SiteName -PhysicalPath $PhysicalPath -Port $Port -HostHeader $HostHeader `
        -ApplicationPool $appPool | Out-Null
    Write-ZpInfo 'angelegt.'
}
else {
    Set-ItemProperty -LiteralPath $sitePath -Name physicalPath -Value $PhysicalPath
    Set-ItemProperty -LiteralPath $sitePath -Name applicationPool -Value $appPool
    Write-ZpInfo 'vorhanden, Ordner und Anwendungspool gesetzt (Bindungen bleiben unverändert).'
}

$psPath = 'MACHINE/WEBROOT/APPHOST'
function Set-SiteValue([string] $Filter, [string] $Name, $Value) {
    Set-WebConfigurationProperty -PSPath $psPath -Location $SiteName -Filter $Filter -Name $Name -Value $Value
}
Set-SiteValue -Filter 'system.webServer/security/authentication/anonymousAuthentication' -Name 'enabled' -Value $false
Set-SiteValue -Filter 'system.webServer/security/authentication/windowsAuthentication' -Name 'enabled' -Value $true
Set-SiteValue -Filter 'system.webServer/serverRuntime' -Name 'authenticatedUserOverride' -Value 'UseWorkerProcessUser'
Set-SiteValue -Filter 'system.webServer/directoryBrowse' -Name 'enabled' -Value $false
Write-ZpOk 'Windows-Anmeldung an, anonym aus; Dateien liest der Anwendungspool.'

$hiddenFilter = 'system.webServer/security/requestFiltering/hiddenSegments'
$hidden = @(Get-WebConfiguration -PSPath $psPath -Location $SiteName -Filter "$hiddenFilter/add" |
        ForEach-Object { $_.segment })
if ($hidden -notcontains $ReleasesDir) {
    Add-WebConfigurationProperty -PSPath $psPath -Location $SiteName -Filter $hiddenFilter -Name '.' `
        -Value @{ segment = $ReleasesDir }
}
Write-ZpOk "'$ReleasesDir' ist nicht abrufbar."

$mimeFilter = 'system.webServer/staticContent'
$known = @(Get-WebConfiguration -PSPath $psPath -Location $SiteName -Filter "$mimeFilter/mimeMap" |
        ForEach-Object { $_.fileExtension.ToLowerInvariant() })
$wanted = [ordered]@{ '.json' = 'application/json'; '.woff2' = 'font/woff2'; '.webmanifest' = 'application/manifest+json' }
foreach ($ext in $wanted.Keys) {
    if ($known -notcontains $ext) {
        Add-WebConfigurationProperty -PSPath $psPath -Location $SiteName -Filter $mimeFilter -Name '.' `
            -Value @{ fileExtension = $ext; mimeType = $wanted[$ext] }
        Write-ZpInfo "MIME-Typ ergänzt: $ext"
    }
}
Write-ZpOk 'MIME-Typen vorhanden.'

if ($ShareName) {
    Write-ZpStep "Freigabe \\$env:COMPUTERNAME\$ShareName"
    $share = Get-SmbShare -Name $ShareName -ErrorAction SilentlyContinue
    if (-not $share) {
        New-SmbShare -Name $ShareName -Path $PhysicalPath -ChangeAccess $svc.Account `
            -FullAccess '*S-1-5-32-544' | Out-Null
        Write-ZpInfo 'angelegt.'
    }
    elseif ($share.Path.TrimEnd('\') -ne $PhysicalPath.TrimEnd('\')) {
        throw "Die Freigabe '$ShareName' zeigt auf $($share.Path), nicht auf $PhysicalPath."
    }
    else {
        Grant-SmbShareAccess -Name $ShareName -AccountName $svc.Account -AccessRight Change -Force | Out-Null
    }
    Write-ZpOk "$($svc.Account) darf über die Freigabe ändern (NTFS-Rechte siehe oben)."
}

Write-Host ''
Write-ZpInfo "In config.yaml des Publishers: publish.root auf den Ordner bzw. die Freigabe setzen."
Write-ZpInfo "Prüfen nach dem ersten Lauf: .\Test-ZpIisSite.ps1 -SiteName '$SiteName' -BaseUrl <Adresse> -Slug <Website>"
