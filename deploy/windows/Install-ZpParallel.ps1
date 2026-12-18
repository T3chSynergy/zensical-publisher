#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Umstieg: Unterpfad für den Parallelbetrieb in der bestehenden IIS-Site einrichten.

.DESCRIPTION
    Läuft auf dem Webserver. Im Parallelbetrieb veröffentlicht der Publisher in einen
    Unterordner der bestehenden Site (Vorgabe: _neu), während die alte Lösung
    unverändert weiterläuft. Das Skript ändert nur diesen Unterordner und seine
    Einstellungen; die Site selbst, ihr Ordner, ihre Rechte und ihre übrigen Inhalte
    bleiben, wie sie sind.

    1. prüft die IIS-Bestandteile (Windows-Anmeldung, URL-Autorisierung, Filter),
    2. legt <Ordner der Site>\<SubPath> an und setzt feste Rechte: SYSTEM und
       Administratoren Vollzugriff, das Dienstkonto des Publishers Ändern, das Konto
       des Anwendungspools der Site Lesen,
    3. stellt nur für <Site>/<SubPath> ein (applicationHost.config):
       - anonyme Anmeldung aus, Windows-Anmeldung an,
       - Dateien liest der Anwendungspool (authenticatedUserOverride =
         UseWorkerProcessUser); wer lesen darf, regelt die web.config je Website,
       - der Ordner mit früheren Versionen ist nicht abrufbar,
       - MIME-Typen für .json, .woff2 und .webmanifest, falls sie fehlen,
    4. gibt optional den Unterordner als SMB-Freigabe für das Dienstkonto frei.

    Erneut ausgeführt stellt das Skript denselben Zustand wieder her. Nach dem
    Umschalten (docs/umstieg.md) entfernt -Remove die Einstellungen für den
    Unterpfad wieder; den Ordner löscht das Skript nie.

.PARAMETER SiteName
    Bestehende IIS-Site. Vorgabe: wissen

.PARAMETER SubPath
    Unterordner für den Parallelbetrieb. Vorgabe: _neu

.PARAMETER PublisherAccount
    Dienstkonto des Publishers, z. B. "FIRMA\gmsa-publisher$".

.PARAMETER ReleasesDir
    Ordner für frühere Versionen (publish.releases_dir). Vorgabe: _releases

.PARAMETER ShareName
    Optional: Name einer SMB-Freigabe auf den Unterordner, z. B. "wissen-neu$".

.PARAMETER Remove
    Einstellungen für den Unterpfad entfernen (nach dem Umschalten).

.EXAMPLE
    .\Install-ZpParallel.ps1 -PublisherAccount 'FIRMA\gmsa-publisher$' -ShareName 'wissen-neu$'
#>
[CmdletBinding()]
param(
    [ValidatePattern('^[\w.-]+$')]
    [string] $SiteName = 'wissen',

    [ValidatePattern('^[\w.-]+$')]
    [string] $SubPath = '_neu',

    [string] $PublisherAccount,

    [ValidatePattern('^[\w.-]+$')]
    [string] $ReleasesDir = '_releases',

    [ValidatePattern('^[\w.-]+\$?$')]
    [string] $ShareName,

    [switch] $Remove
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'ZensicalPublisher.Deploy.psm1') -Force
Import-Module WebAdministration

$sitePath = "IIS:\Sites\$SiteName"
if (-not (Test-Path -LiteralPath $sitePath)) {
    $names = (Get-Website | ForEach-Object { $_.Name }) -join ', '
    throw "Die Website '$SiteName' gibt es nicht. Vorhanden: $names"
}
$site = Get-Item -LiteralPath $sitePath
$root = [Environment]::ExpandEnvironmentVariables($site.physicalPath)
$folder = Join-Path $root $SubPath
$location = "$SiteName/$SubPath"
$psPath = 'MACHINE/WEBROOT/APPHOST'

if ($Remove) {
    Write-ZpStep "Einstellungen für $location entfernen"
    $sections = 'security/authentication/anonymousAuthentication', 'security/authentication/windowsAuthentication',
    'serverRuntime', 'directoryBrowse', 'security/requestFiltering/hiddenSegments', 'staticContent'
    foreach ($section in $sections) {
        Clear-WebConfiguration -PSPath $psPath -Location $location -Filter "system.webServer/$section" `
            -ErrorAction SilentlyContinue
    }
    Write-ZpOk "entfernt. Der Ordner $folder bleibt; bei Bedarf von Hand löschen."
    if ($ShareName -and (Get-SmbShare -Name $ShareName -ErrorAction SilentlyContinue)) {
        Remove-SmbShare -Name $ShareName -Force
        Write-ZpOk "Freigabe $ShareName entfernt."
    }
    exit 0
}
if (-not $PublisherAccount) { throw '-PublisherAccount angeben (Dienstkonto des Publishers).' }

Write-ZpStep 'Dienstkonto des Publishers'
$svc = Resolve-ZpAccount -Name $PublisherAccount
Write-ZpOk "$($svc.Account) ($($svc.Sid.Value))"

Write-ZpStep 'IIS-Bestandteile'
if (Get-Command Install-WindowsFeature -ErrorAction SilentlyContinue) {
    $features = 'Web-Windows-Auth', 'Web-Url-Auth', 'Web-Filtering', 'Web-Scripting-Tools'
    $missing = @($features | Where-Object { -not (Get-WindowsFeature -Name $_).Installed })
    if ($missing) {
        $result = Install-WindowsFeature -Name $missing
        if (-not $result.Success) { throw 'Install-WindowsFeature ist fehlgeschlagen.' }
    }
}
Write-ZpOk 'vorhanden.'

Write-ZpStep "Konto des Anwendungspools der Site"
$pool = Get-Item -LiteralPath "IIS:\AppPools\$($site.applicationPool)"
$identity = switch ($pool.processModel.identityType) {
    'ApplicationPoolIdentity' { "IIS AppPool\$($pool.Name)" }
    'SpecificUser' { $pool.processModel.userName }
    'NetworkService' { 'NT AUTHORITY\NETWORK SERVICE' }
    'LocalSystem' { 'NT AUTHORITY\SYSTEM' }
    'LocalService' { 'NT AUTHORITY\LOCAL SERVICE' }
    default { throw "Unbekannte Identität des Anwendungspools: $($pool.processModel.identityType)" }
}
$poolSid = (New-Object System.Security.Principal.NTAccount $identity).Translate(
    [System.Security.Principal.SecurityIdentifier])
Write-ZpOk "$identity (Anwendungspool $($pool.Name))"

Write-ZpStep "Ordner $folder"
if (-not (Test-Path -LiteralPath $folder)) {
    New-Item -ItemType Directory -Path $folder | Out-Null
    Write-ZpInfo 'angelegt.'
}
Set-ZpAcl -Path $folder -AccountSid $svc.Sid -AccountRights Modify -ReadSid $poolSid
Write-ZpOk "Rechte: SYSTEM und Administratoren Vollzugriff, $($svc.Account) Ändern, $identity Lesen."
Write-ZpOk "Ordner der Site ($root) und seine übrigen Inhalte bleiben unverändert."

Write-ZpStep "Einstellungen für $location"
function Set-SubValue([string] $Filter, [string] $Name, $Value) {
    Set-WebConfigurationProperty -PSPath $psPath -Location $location -Filter $Filter -Name $Name -Value $Value
}
Set-SubValue -Filter 'system.webServer/security/authentication/anonymousAuthentication' -Name 'enabled' -Value $false
Set-SubValue -Filter 'system.webServer/security/authentication/windowsAuthentication' -Name 'enabled' -Value $true
Set-SubValue -Filter 'system.webServer/serverRuntime' -Name 'authenticatedUserOverride' -Value 'UseWorkerProcessUser'
Set-SubValue -Filter 'system.webServer/directoryBrowse' -Name 'enabled' -Value $false
Write-ZpOk 'Windows-Anmeldung an, anonym aus; Dateien liest der Anwendungspool.'

$hiddenFilter = 'system.webServer/security/requestFiltering/hiddenSegments'
$hidden = @(Get-WebConfiguration -PSPath $psPath -Location $location -Filter "$hiddenFilter/add" |
        ForEach-Object { $_.segment })
if ($hidden -notcontains $ReleasesDir) {
    Add-WebConfigurationProperty -PSPath $psPath -Location $location -Filter $hiddenFilter -Name '.' `
        -Value @{ segment = $ReleasesDir }
}
Write-ZpOk "'$ReleasesDir' ist nicht abrufbar."

$mimeFilter = 'system.webServer/staticContent'
$known = @(Get-WebConfiguration -PSPath $psPath -Location $location -Filter "$mimeFilter/mimeMap" |
        ForEach-Object { $_.fileExtension.ToLowerInvariant() })
$wanted = [ordered]@{ '.json' = 'application/json'; '.woff2' = 'font/woff2'; '.webmanifest' = 'application/manifest+json' }
foreach ($ext in $wanted.Keys) {
    if ($known -notcontains $ext) {
        Add-WebConfigurationProperty -PSPath $psPath -Location $location -Filter $mimeFilter -Name '.' `
            -Value @{ fileExtension = $ext; mimeType = $wanted[$ext] }
        Write-ZpInfo "MIME-Typ ergänzt: $ext"
    }
}
Write-ZpOk 'MIME-Typen vorhanden.'

if ($ShareName) {
    Write-ZpStep "Freigabe \\$env:COMPUTERNAME\$ShareName"
    $share = Get-SmbShare -Name $ShareName -ErrorAction SilentlyContinue
    if (-not $share) {
        New-SmbShare -Name $ShareName -Path $folder -ChangeAccess $svc.Account -FullAccess '*S-1-5-32-544' | Out-Null
        Write-ZpInfo 'angelegt.'
    }
    elseif ($share.Path.TrimEnd('\') -ne $folder.TrimEnd('\')) {
        throw "Die Freigabe '$ShareName' zeigt auf $($share.Path), nicht auf $folder."
    }
    else {
        Grant-SmbShareAccess -Name $ShareName -AccountName $svc.Account -AccessRight Change -Force | Out-Null
    }
    Write-ZpOk "$($svc.Account) darf über die Freigabe ändern."
}

Write-Host ''
$target = if ($ShareName) { "\\$env:COMPUTERNAME\$ShareName" } else { $folder }
Write-ZpInfo 'In config.yaml des Publishers für den Parallelbetrieb:'
Write-ZpInfo "  publish.root:      $target"
Write-ZpInfo "  zensical.base_url: <Adresse der Site>/$SubPath"
Write-ZpInfo "Prüfen: .\Test-ZpIisSite.ps1 -SiteName '$location' -BaseUrl <Adresse der Site>/$SubPath -Slug <Website>"
