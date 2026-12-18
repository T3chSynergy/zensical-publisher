#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Umstieg: die bestehende IIS-Site auf den Zugriffsschutz per web.config umstellen (mit Sicherung).

.DESCRIPTION
    Läuft auf dem Webserver, wenn der Parallelbetrieb abgenommen ist und die alte
    Lösung angehalten wurde (Ablauf: docs/umstieg.md). Bisher regeln NTFS-Rechte
    auf den Ordnern, wer was lesen darf. Nach dem Umstellen liest der
    Anwendungspool alle Dateien, und die web.config jedes Ordners entscheidet.

    1. Bestandsaufnahme der Ordner direkt unter der Site: Websites des Publishers
       (Markierungsdatei), Ordner mit eigener web.config und Ordner der alten Lösung.
    2. Sicherung nach -Backup (JSON): Rechte des Ordners der Site, Ordner und
       Anwendungspool der Site, Anmeldung und authenticatedUserOverride.
    3. Bestandsschutz: Jeder Ordner der alten Lösung ohne web.config bekommt eine
       web.config mit den Gruppen, die ihn heute per NTFS lesen dürfen. So bleibt
       der Zugriff gleich, bis der Publisher die Website ersetzt (der alte Ordner
       wandert dabei als Version "vor-..." nach _releases).
    4. Install-ZpIisSite.ps1 für die bestehende Site und ihren Ordner.
    5. Einstellungen für den Unterpfad des Parallelbetriebs entfernen
       (Install-ZpParallel.ps1 -Remove); der Ordner bleibt.

    -Plan zeigt nur die Bestandsaufnahme und ändert nichts.

    Rückweg: -Restore <Sicherung> stellt Rechte und Einstellungen der Site wieder
    her und entfernt die web.config-Dateien des Bestandsschutzes. Danach die alte
    Lösung wieder einschalten und einmal komplett laufen lassen.

.PARAMETER SiteName
    Bestehende IIS-Site. Vorgabe: wissen

.PARAMETER PublisherAccount
    Dienstkonto des Publishers, z. B. "FIRMA\gmsa-publisher$".

.PARAMETER ShareName
    Optional: Name der SMB-Freigabe auf den Ordner der Site (für publish.root).

.PARAMETER ParallelPath
    Unterpfad des Parallelbetriebs. Vorgabe: _neu

.PARAMETER ExcludeAccount
    Konten, die beim Bestandsschutz nicht übernommen werden (z. B. das Dienstkonto der alten Lösung).

.PARAMETER Backup
    Datei für die Sicherung. Vorgabe: <ProgramData>\zensical-publisher\umstieg\<Site>-<Zeit>.json

.PARAMETER Restore
    Sicherung zurückspielen (Rückweg).

.PARAMETER Plan
    Nur anzeigen, was geschehen würde.

.EXAMPLE
    .\Switch-ZpSite.ps1 -PublisherAccount 'FIRMA\gmsa-publisher$' -ShareName 'wissen$' -Plan

.EXAMPLE
    .\Switch-ZpSite.ps1 -Restore 'C:\ProgramData\zensical-publisher\umstieg\wissen-2026-01-15_0700.json'
#>
[CmdletBinding(DefaultParameterSetName = 'Switch')]
param(
    [Parameter(ParameterSetName = 'Switch')]
    [ValidatePattern('^[\w.-]+$')]
    [string] $SiteName = 'wissen',

    [Parameter(Mandatory, ParameterSetName = 'Switch')]
    [string] $PublisherAccount,

    [Parameter(ParameterSetName = 'Switch')]
    [ValidatePattern('^[\w.-]+\$?$')]
    [string] $ShareName,

    [Parameter(ParameterSetName = 'Switch')]
    [ValidatePattern('^[\w.-]+$')]
    [string] $ParallelPath = '_neu',

    [Parameter(ParameterSetName = 'Switch')]
    [ValidatePattern('^[\w.-]+$')]
    [string] $ReleasesDir = '_releases',

    [Parameter(ParameterSetName = 'Switch')]
    [string[]] $ExcludeAccount = @(),

    [Parameter(ParameterSetName = 'Switch')]
    [string] $Backup,

    [Parameter(ParameterSetName = 'Switch')]
    [switch] $Plan,

    [Parameter(Mandatory, ParameterSetName = 'Restore')]
    [string] $Restore
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'ZensicalPublisher.Deploy.psm1') -Force
Import-Module WebAdministration

$psPath = 'MACHINE/WEBROOT/APPHOST'
$guardTag = 'zensical-publisher: Bestandsschutz'
$utf8 = New-Object Text.UTF8Encoding $false
$settings = [ordered]@{
    anonymous     = @('system.webServer/security/authentication/anonymousAuthentication', 'enabled')
    windows       = @('system.webServer/security/authentication/windowsAuthentication', 'enabled')
    userOverride  = @('system.webServer/serverRuntime', 'authenticatedUserOverride')
    directoryList = @('system.webServer/directoryBrowse', 'enabled')
}

function Get-SiteValue([string] $Site, [string[]] $Setting) {
    $value = Get-WebConfigurationProperty -PSPath $psPath -Location $Site -Filter $Setting[0] -Name $Setting[1]
    if ($value -and $value.PSObject.Properties['Value']) { $value = $value.Value }
    return "$value"
}

# Rückweg ---------------------------------------------------------------------
if ($PSCmdlet.ParameterSetName -eq 'Restore') {
    $saved = Get-Content -LiteralPath $Restore -Raw -Encoding UTF8 | ConvertFrom-Json
    $site = $saved.site
    Write-ZpStep "Sicherung zurückspielen: Site '$site'"
    $sitePath = "IIS:\Sites\$site"
    Set-ItemProperty -LiteralPath $sitePath -Name physicalPath -Value $saved.physicalPath
    Set-ItemProperty -LiteralPath $sitePath -Name applicationPool -Value $saved.applicationPool
    foreach ($key in $settings.Keys) {
        $value = $saved.settings.$key
        if ($value -in 'True', 'False') { $value = [bool]::Parse($value) }
        Set-WebConfigurationProperty -PSPath $psPath -Location $site -Filter $settings[$key][0] `
            -Name $settings[$key][1] -Value $value
    }
    Write-ZpOk "Ordner $($saved.physicalPath), Anwendungspool $($saved.applicationPool), Anmeldung wie vorher."

    $root = [Environment]::ExpandEnvironmentVariables($saved.physicalPath)
    $acl = Get-Acl -LiteralPath $root
    $acl.SetSecurityDescriptorSddlForm($saved.rootSddl, 'Access')
    Set-Acl -LiteralPath $root -AclObject $acl
    Write-ZpOk "Rechte auf $root wie vorher."

    foreach ($file in @($saved.guards)) {
        if ($file -and (Test-Path -LiteralPath $file) -and (Select-String -LiteralPath $file -Pattern $guardTag -Quiet -SimpleMatch)) {
            Remove-Item -LiteralPath $file
            Write-ZpInfo "entfernt: $file"
        }
    }
    Write-ZpOk 'web.config-Dateien des Bestandsschutzes entfernt.'
    Write-ZpInfo 'Jetzt die alte Lösung wieder einschalten und einmal komplett laufen lassen.'
    exit 0
}

# Bestandsaufnahme -------------------------------------------------------------
$sitePath = "IIS:\Sites\$SiteName"
if (-not (Test-Path -LiteralPath $sitePath)) {
    $names = (Get-Website | ForEach-Object { $_.Name }) -join ', '
    throw "Die Website '$SiteName' gibt es nicht. Vorhanden: $names"
}
$site = Get-Item -LiteralPath $sitePath
$rawPath = $site.physicalPath
$root = [Environment]::ExpandEnvironmentVariables($rawPath)
$excludeSids = foreach ($name in $ExcludeAccount) {
    try {
        (New-Object System.Security.Principal.NTAccount $name).Translate(
            [System.Security.Principal.SecurityIdentifier]).Value
    }
    catch { Write-Warning "-ExcludeAccount '$name' ist unbekannt und wird ignoriert." }
}

Write-ZpStep "Bestandsaufnahme $root"
$skip = @($ReleasesDir, '_vorschau', $ParallelPath, 'aspnet_client')
$guards = New-Object System.Collections.Generic.List[object]
foreach ($dir in Get-ChildItem -LiteralPath $root -Directory | Sort-Object Name) {
    if ($skip -contains $dir.Name) { continue }
    $config = Join-Path $dir.FullName 'web.config'
    if (Test-Path -LiteralPath (Join-Path $dir.FullName '.publisher-release.json')) {
        Write-ZpInfo "$($dir.Name): Website des Publishers"
        continue
    }
    if ((Test-Path -LiteralPath $config) -and -not (Select-String -LiteralPath $config -Pattern $guardTag -Quiet -SimpleMatch)) {
        Write-Warning "$($dir.Name): eigene web.config vorhanden, kein Bestandsschutz. Zugriffsregeln darin prüfen."
        continue
    }
    $found = Get-ZpAclGroup -Path $dir.FullName -Kind read -ExcludeSid @($excludeSids)
    foreach ($n in $found.Notes) { Write-Warning "$($dir.Name): $n" }
    if ($found.Everyone) {
        $rule = '        <add accessType="Allow" users="*" />'
        $who = 'alle angemeldeten Benutzer'
    }
    elseif ($found.Groups.Count) {
        $roles = [Security.SecurityElement]::Escape(($found.Groups -join ', '))
        $rule = "        <add accessType=`"Allow`" roles=`"$roles`" />"
        $who = $found.Groups -join ', '
    }
    else {
        $rule = $null
        $who = 'niemand (keine Lesegruppe gefunden)'
        Write-Warning "$($dir.Name): keine Lesegruppe gefunden, der Ordner wird gesperrt."
    }
    Write-ZpInfo "$($dir.Name): alte Lösung, lesen dürfen: $who"
    $guards.Add([pscustomobject]@{ Path = $config; Rule = $rule })
}
foreach ($file in Get-ChildItem -LiteralPath $root -File) {
    if ($file.Name -ne 'web.config') {
        Write-Warning "Datei $($file.Name) direkt in der Site: nach dem Umstellen für alle Angemeldeten lesbar."
    }
}
if ($Plan) {
    Write-ZpOk "Nur angezeigt (-Plan). $($guards.Count) Ordner bekämen Bestandsschutz."
    exit 0
}

# Sicherung --------------------------------------------------------------------
if (-not $Backup) {
    $dir = Join-Path $env:ProgramData 'zensical-publisher\umstieg'
    $Backup = Join-Path $dir ('{0}-{1:yyyy-MM-dd_HHmmss}.json' -f $SiteName, (Get-Date))
}
$backupDir = Split-Path -Parent $Backup
if ($backupDir -and -not (Test-Path -LiteralPath $backupDir)) { New-Item -ItemType Directory -Path $backupDir | Out-Null }
if (Test-Path -LiteralPath $Backup) { throw "$Backup gibt es schon. Bitte eine andere Datei angeben." }
$state = [ordered]@{
    site            = $SiteName
    created         = (Get-Date).ToString('s')
    physicalPath    = $rawPath
    applicationPool = $site.applicationPool
    rootSddl        = (Get-Acl -LiteralPath $root).GetSecurityDescriptorSddlForm('Access')
    settings        = [ordered]@{}
    guards          = @($guards | ForEach-Object { $_.Path })
}
foreach ($key in $settings.Keys) { $state.settings[$key] = Get-SiteValue -Site $SiteName -Setting $settings[$key] }
[IO.File]::WriteAllText($Backup, ($state | ConvertTo-Json -Depth 4), $utf8)
Write-ZpOk "Sicherung: $Backup (Rückweg: .\Switch-ZpSite.ps1 -Restore `"$Backup`")"

# Bestandsschutz ---------------------------------------------------------------
Write-ZpStep 'Bestandsschutz für Ordner der alten Lösung'
foreach ($g in $guards) {
    $lines = @(
        '<?xml version="1.0" encoding="utf-8"?>',
        "<!-- $guardTag (Switch-ZpSite.ps1): Leserechte wie bisher per NTFS. Wird beim Veröffentlichen ersetzt. -->",
        '<configuration>', '  <system.webServer>', '    <security>', '      <authorization>', '        <clear />')
    if ($g.Rule) { $lines += $g.Rule }
    $lines += '      </authorization>', '    </security>', '  </system.webServer>', '</configuration>'
    [IO.File]::WriteAllText($g.Path, (($lines -join "`r`n") + "`r`n"), $utf8)
}
Write-ZpOk "$($guards.Count) Ordner geschützt."

# Site umstellen ---------------------------------------------------------------
$siteArgs = @{ SiteName = $SiteName; PhysicalPath = $root; PublisherAccount = $PublisherAccount; ReleasesDir = $ReleasesDir }
if ($ShareName) { $siteArgs.ShareName = $ShareName }
& (Join-Path $PSScriptRoot 'Install-ZpIisSite.ps1') @siteArgs
if (Test-Path -LiteralPath (Join-Path $root $ParallelPath)) {
    & (Join-Path $PSScriptRoot 'Install-ZpParallel.ps1') -SiteName $SiteName -SubPath $ParallelPath -Remove
}

Write-Host ''
Write-ZpInfo 'Nächste Schritte (docs/umstieg.md):'
Write-ZpInfo '  1. config.yaml: publish.root auf die Site (bzw. Freigabe), zensical.base_url auf ihre Adresse'
Write-ZpInfo '  2. zensical-publisher run --force (alte Ordner werden zu Versionen "vor-..." in _releases)'
Write-ZpInfo "  3. .\Test-ZpIisSite.ps1 -SiteName '$SiteName' -BaseUrl <Adresse> -Slug <Website>"
exit 0
