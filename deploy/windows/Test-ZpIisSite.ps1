#Requires -Version 5.1
<#
.SYNOPSIS
    Prüft die IIS-Site und den Zugriffsschutz einer veröffentlichten Website (Abnahme-Hilfe).

.DESCRIPTION
    Ändert nichts. Prüft

    - die Einstellungen der Site (nur auf dem Webserver selbst, als Administrator):
      Windows-Anmeldung an, anonym aus, Dateien liest der Anwendungspool,
      Ordner mit früheren Versionen versteckt;
    - per HTTP gegen die Website <BaseUrl>/<Slug>/:
      anonym → 401, berechtigtes Konto → 200, Markierungsdatei, web.config und
      frühere Versionen → 404, optional ein Konto ohne Leserecht → 401/403.

    Ohne -AllowedCredential wird das angemeldete Konto verwendet. Das Ergebnis
    steht als Tabelle in der Ausgabe; der Exit-Code ist 0, wenn alles passt, sonst 1.

.PARAMETER BaseUrl
    Adresse der Site, z. B. "https://wissen.firma.local" oder "http://localhost".

.PARAMETER Slug
    Eine veröffentlichte Website (Ordnername), z. B. "vertrieb".

.PARAMETER AllowedCredential
    Konto, das die Website lesen darf. Vorgabe: das angemeldete Konto.

.PARAMETER DeniedCredential
    Optional: Konto, das die Website NICHT lesen darf.

.PARAMETER SiteName
    Name der IIS-Site für die Prüfung der Einstellungen, im Parallelbetrieb Site und
    Unterpfad (z. B. "wissen/_neu"). Ohne Angabe wird die Prüfung übersprungen.

.EXAMPLE
    .\Test-ZpIisSite.ps1 -SiteName wissen -BaseUrl 'https://wissen.firma.local' -Slug vertrieb `
        -DeniedCredential (Get-Credential 'FIRMA\test-ohne-recht')
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^https?://')]
    [string] $BaseUrl,

    [Parameter(Mandatory)]
    [string] $Slug,

    [System.Management.Automation.PSCredential] $AllowedCredential,

    [System.Management.Automation.PSCredential] $DeniedCredential,

    [string] $SiteName,

    [string] $ReleasesDir = '_releases'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$results = New-Object System.Collections.Generic.List[object]
function Add-Result([string] $Check, [bool] $Ok, [string] $Detail) {
    $results.Add([pscustomobject]@{ Ergebnis = $(if ($Ok) { 'OK' } else { 'FEHLER' }); Pruefung = $Check; Detail = $Detail })
}

function Get-HttpStatus {
    <# Statuscode einer GET-Anfrage; $null = anonym, 'default' = angemeldetes Konto. #>
    param([string] $Url, [object] $Login)
    $request = [System.Net.HttpWebRequest]::Create($Url)
    $request.AllowAutoRedirect = $false
    $request.Timeout = 30000
    if ($Login -is [System.Management.Automation.PSCredential]) {
        $request.Credentials = $Login.GetNetworkCredential()
    }
    elseif ($Login -eq 'default') {
        $request.UseDefaultCredentials = $true
    }
    try {
        $response = $request.GetResponse()
    }
    catch [System.Net.WebException] {
        $response = $_.Exception.Response
        if (-not $response) { return "keine Antwort: $($_.Exception.Message)" }
    }
    try { return [int]$response.StatusCode } finally { $response.Close() }
}

if ($SiteName) {
    Import-Module WebAdministration
    $psPath = 'MACHINE/WEBROOT/APPHOST'
    $anon = Get-WebConfigurationProperty -PSPath $psPath -Location $SiteName `
        -Filter 'system.webServer/security/authentication/anonymousAuthentication' -Name enabled
    $win = Get-WebConfigurationProperty -PSPath $psPath -Location $SiteName `
        -Filter 'system.webServer/security/authentication/windowsAuthentication' -Name enabled
    Add-Result -Check 'Anonyme Anmeldung aus' -Ok (-not $anon.Value) -Detail "enabled=$($anon.Value)"
    Add-Result -Check 'Windows-Anmeldung an' -Ok ([bool]$win.Value) -Detail "enabled=$($win.Value)"
    $override = Get-WebConfigurationProperty -PSPath $psPath -Location $SiteName `
        -Filter 'system.webServer/serverRuntime' -Name authenticatedUserOverride
    Add-Result -Check 'Dateien liest der Anwendungspool' -Ok ("$override" -eq 'UseWorkerProcessUser') -Detail "$override"
    $hidden = @(Get-WebConfiguration -PSPath $psPath -Location $SiteName `
            -Filter 'system.webServer/security/requestFiltering/hiddenSegments/add' | ForEach-Object { $_.segment })
    Add-Result -Check "'$ReleasesDir' versteckt" -Ok ($hidden -contains $ReleasesDir) -Detail ($hidden -join ', ')
}

$base = $BaseUrl.TrimEnd('/')
$allowed = if ($AllowedCredential) { $AllowedCredential } else { 'default' }
$checks = @(
    @{ Name = 'Anonym abgewiesen'; Url = "$base/$Slug/"; Cred = $null; Expect = @(401) },
    @{ Name = 'Berechtigtes Konto liest'; Url = "$base/$Slug/"; Cred = $allowed; Expect = @(200) },
    @{ Name = 'Markierungsdatei versteckt'; Url = "$base/$Slug/.publisher-release.json"; Cred = $allowed; Expect = @(404) },
    @{ Name = 'web.config nicht abrufbar'; Url = "$base/$Slug/web.config"; Cred = $allowed; Expect = @(404) },
    @{ Name = 'Frühere Versionen versteckt'; Url = "$base/$ReleasesDir/"; Cred = $allowed; Expect = @(404) },
    @{ Name = 'Frühere Version direkt'; Url = "$base/$ReleasesDir/$Slug/"; Cred = $allowed; Expect = @(404) }
)
if ($DeniedCredential) {
    $checks += @{ Name = 'Konto ohne Leserecht abgewiesen'; Url = "$base/$Slug/"; Cred = $DeniedCredential; Expect = @(401, 403) }
}
foreach ($check in $checks) {
    $status = Get-HttpStatus -Url $check.Url -Login $check.Cred
    Add-Result -Check $check.Name -Ok ($check.Expect -contains $status) -Detail "$($check.Url) → $status (erwartet $($check.Expect -join '/'))"
}

$results | Format-Table -AutoSize -Wrap | Out-String -Width 220 | Write-Host
$failed = @($results | Where-Object { $_.Ergebnis -ne 'OK' }).Count
if ($failed) {
    Write-Host "$failed Prüfung(en) fehlgeschlagen." -ForegroundColor Red
    exit 1
}
Write-Host 'Alle Prüfungen bestanden.' -ForegroundColor Green
exit 0
