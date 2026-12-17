#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Schritt 3 der Installation: Datenordner, Rechte des Dienstkontos, Konfiguration, Ereignisquelle.

.DESCRIPTION
    Voraussetzung: Schritt 2 (Install-ZpProgram.ps1).

    Das Skript
    1. legt den Datenordner mit "logs", "state" und "work" an und setzt die Rechte:
       nur SYSTEM, Administratoren und das Dienstkonto (Ändern).
    2. legt config.yaml und zensical.defaults.toml aus den Vorlagen an, falls es
       sie noch nicht gibt (vorhandene bleiben unverändert). Ist Mermaid
       installiert, wird zensical.mermaid_js gesetzt. Das Dienstkonto darf beide
       Dateien nur lesen.
    3. registriert die Ereignisquelle "zensical-publisher" im Anwendungsprotokoll.
    4. gibt dem Dienstkonto lokal das Recht "Anmelden als Batchauftrag" (für die
       geplanten Aufgaben). Wird das Recht per GPO verwaltet, dort eintragen.

    Rechte auf den Quellordnern (Lesen) und auf dem Ziel im Webserver (Ändern)
    richtet dieses Skript nicht ein; siehe docs/betrieb-windows.md.

.PARAMETER InstallDir
    Programmordner aus Schritt 2. Vorgabe: "C:\Program Files\zensical-publisher".

.PARAMETER DataDir
    Daten- und Konfigurationsordner. Vorgabe: "C:\ProgramData\zensical-publisher".

.PARAMETER ServiceAccount
    Dienstkonto, unter dem der Publisher läuft: "FIRMA\svc-publisher" (normales
    Konto) oder "FIRMA\gmsa-publisher$" (gMSA, endet auf "$").

.EXAMPLE
    .\Initialize-ZpDataDir.ps1 -ServiceAccount 'FIRMA\gmsa-publisher$'
#>
[CmdletBinding()]
param(
    [string] $InstallDir = (Join-Path $env:ProgramFiles 'zensical-publisher'),

    [string] $DataDir = (Join-Path $env:ProgramData 'zensical-publisher'),

    [Parameter(Mandatory)]
    [string] $ServiceAccount
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'ZensicalPublisher.Deploy.psm1') -Force
$defaults = Get-ZpDefault

$toolExe = Join-Path $InstallDir 'venv\Scripts\zensical-publisher.exe'
if (-not (Test-Path -LiteralPath $toolExe)) {
    throw "zensical-publisher fehlt ($toolExe). Zuerst Schritt 2 ausführen: .\Install-ZpProgram.ps1 -InstallDir '$InstallDir'"
}
$appDir = Join-Path $InstallDir 'app'
$mermaidFile = Join-Path $InstallDir 'assets\mermaid.min.js'
$utf8 = New-Object Text.UTF8Encoding $false

Write-ZpStep 'Dienstkonto'
$svc = Resolve-ZpAccount -Name $ServiceAccount
Write-ZpOk "$($svc.Account) ($($svc.Sid.Value)), $(if ($svc.IsGmsa) { 'gMSA' } else { 'Konto mit Kennwort' })"

Write-ZpStep "Datenordner $DataDir"
foreach ($dir in $DataDir, (Join-Path $DataDir 'logs'), (Join-Path $DataDir 'state'), (Join-Path $DataDir 'work')) {
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Path $dir | Out-Null
        Write-ZpInfo "angelegt: $dir"
    }
}
Set-ZpAcl -Path $DataDir -AccountSid $svc.Sid -AccountRights Modify
Write-ZpOk "Rechte: SYSTEM und Administratoren Vollzugriff, $($svc.Account) Ändern, sonst niemand."

$configFile = Join-Path $DataDir 'config.yaml'
$defaultsFile = Join-Path $DataDir 'zensical.defaults.toml'
Write-ZpStep 'Konfiguration'
foreach ($pair in @(@($configFile, 'config.example.yaml'), @($defaultsFile, 'zensical.defaults.example.toml'))) {
    $target, $templateName = $pair
    if (Test-Path -LiteralPath $target) {
        Write-ZpOk "$target ist vorhanden und bleibt unverändert."
        continue
    }
    $text = [IO.File]::ReadAllText((Join-Path $appDir $templateName))
    if ($templateName -eq 'config.example.yaml' -and (Test-Path -LiteralPath $mermaidFile)) {
        $text = [regex]::Replace($text, '(?m)^  # mermaid_js: .*$', "  mermaid_js: $mermaidFile")
    }
    [IO.File]::WriteAllText($target, $text, $utf8)
    Write-ZpOk "$target aus $templateName angelegt."
}
foreach ($file in $configFile, $defaultsFile) {
    Set-ZpAcl -Path $file -AccountSid $svc.Sid -AccountRights ReadAndExecute
}
Write-ZpOk "$($svc.Account) darf beide Dateien nur lesen."
Write-Warning "$configFile anpassen: publish.root (Ziel im Webserver), base_url und die Einträge unter 'sites'."

Write-ZpStep "Ereignisquelle '$($defaults.EventSource)'"
if ([System.Diagnostics.EventLog]::SourceExists($defaults.EventSource)) {
    Write-ZpOk 'bereits registriert.'
}
else {
    New-EventLog -LogName Application -Source $defaults.EventSource
    Write-ZpOk 'im Anwendungsprotokoll registriert.'
}

Write-ZpStep 'Recht "Anmelden als Batchauftrag"'
if (Grant-ZpBatchLogonRight -Sid $svc.Sid) {
    Write-ZpOk 'vergeben (lokale Sicherheitsrichtlinie).'
}
else {
    Write-ZpOk 'war bereits vergeben.'
}
Write-ZpInfo 'Wird dieses Recht per GPO verwaltet, das Dienstkonto dort eintragen.'

Write-Host ''
Write-ZpInfo "Jetzt $configFile anpassen und prüfen:"
Write-ZpInfo "  & '$toolExe' --config '$configFile' validate"
Write-ZpInfo "Das Dienstkonto braucht Lesen auf den Quellordnern und Ändern auf publish.root."
Write-ZpInfo "Dann: .\Register-ZpTasks.ps1 -InstallDir '$InstallDir' -DataDir '$DataDir' -ServiceAccount '$($svc.Account)'"
