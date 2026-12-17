#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Prüft die Installation von zensical-publisher (Abnahme-Hilfe).

.DESCRIPTION
    Prüft ohne Änderungen am System:

    - Programm, Mermaid-Bibliothek, Datenordner (Rechte) und Konfiguration,
    - Ereignisquelle, Recht "Anmelden als Batchauftrag" und geplante Aufgaben.

    Optional:

    -RunPlan  startet die Aufgabe "Probelauf" (plan, ändert nichts) unter dem
              Dienstkonto, wartet und zeigt die Ausgabe. Das ist der eigentliche
              Test für die Rechte auf Quellen und Ziel.
    -RunNow   startet die Aufgabe "Veroeffentlichen" (run, VERÖFFENTLICHT) einmal
              von Hand. Ist sie noch ausgeschaltet, wird sie dafür kurz
              eingeschaltet und danach wieder ausgeschaltet.

    Der Exit-Code ist 0, wenn alles passt, sonst 1.

.PARAMETER ServiceAccount
    Dienstkonto: "FIRMA\gmsa-publisher$" oder "FIRMA\svc-publisher".

.EXAMPLE
    .\Test-ZensicalPublisher.ps1 -ServiceAccount 'FIRMA\gmsa-publisher$' -RunPlan
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string] $ServiceAccount,

    [string] $InstallDir = (Join-Path $env:ProgramFiles 'zensical-publisher'),

    [string] $DataDir = (Join-Path $env:ProgramData 'zensical-publisher'),

    [switch] $RunPlan,

    [switch] $RunNow
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'ZensicalPublisher.Deploy.psm1') -Force
$defaults = Get-ZpDefault

$results = New-Object System.Collections.Generic.List[object]
function Add-Result([string] $Check, [bool] $Ok, [string] $Detail) {
    $results.Add([pscustomobject]@{ Ergebnis = $(if ($Ok) { 'OK' } else { 'FEHLER' }); Pruefung = $Check; Detail = $Detail })
}

$svc = Resolve-ZpAccount -Name $ServiceAccount
Add-Result 'Dienstkonto' $true "$($svc.Account) ($($svc.Sid.Value))"
if ($svc.IsGmsa -and (Get-Command Test-ADServiceAccount -ErrorAction SilentlyContinue)) {
    $gmsaOk = Test-ADServiceAccount -Identity $svc.SamAccountName
    Add-Result 'gMSA auf diesem Server nutzbar' $gmsaOk 'Test-ADServiceAccount'
}
Add-Result 'Anmelden als Batchauftrag' (Test-ZpBatchLogonRight -Sid $svc.Sid) 'lokale Sicherheitsrichtlinie'

$toolExe = Join-Path $InstallDir 'venv\Scripts\zensical-publisher.exe'
if (Test-Path -LiteralPath $toolExe) {
    $env:PYTHONUTF8 = '1'
    Add-Result 'Programm' $true ((& $toolExe info) -join ', ')
}
else {
    Add-Result 'Programm' $false "$toolExe fehlt"
}
$mermaid = Join-Path $InstallDir 'assets\mermaid.min.js'
Add-Result 'Mermaid lokal' (Test-Path -LiteralPath $mermaid) $mermaid

$acl = Get-Acl -LiteralPath $DataDir
$svcRule = @($acl.Access | Where-Object {
        try { $_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value -eq $svc.Sid.Value } catch { $false }
    })
$modify = [System.Security.AccessControl.FileSystemRights]::Modify
Add-Result 'Datenordner: keine geerbten Rechte' $acl.AreAccessRulesProtected $DataDir
Add-Result 'Datenordner: Dienstkonto darf ändern' (@($svcRule | Where-Object { ($_.FileSystemRights -band $modify) -eq $modify }).Count -gt 0) ''

$configFile = Join-Path $DataDir 'config.yaml'
Add-Result 'config.yaml vorhanden' (Test-Path -LiteralPath $configFile) $configFile

Add-Result 'Ereignisquelle' ([System.Diagnostics.EventLog]::SourceExists($defaults.EventSource)) $defaults.EventSource

foreach ($name in $defaults.RunTaskName, $defaults.PlanTaskName) {
    $task = Get-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $name -ErrorAction SilentlyContinue
    if (-not $task) {
        Add-Result "Aufgabe $name" $false 'fehlt'
        continue
    }
    $userSid = try {
        (New-Object System.Security.Principal.NTAccount $task.Principal.UserId).Translate(
            [System.Security.Principal.SecurityIdentifier]).Value
    }
    catch { '' }
    Add-Result "Aufgabe $name" ($userSid -eq $svc.Sid.Value) "Konto $($task.Principal.UserId), Zustand $($task.State)"
}

function Invoke-Task([string] $Name, [string] $Command) {
    $code = Invoke-ZpTaskAndWait -TaskPath $defaults.TaskPath -TaskName $Name -TimeoutSeconds 1800
    $out = Join-Path $DataDir "logs\letzter-$Command.txt"
    if (Test-Path -LiteralPath $out) {
        Write-Host ''
        Write-Host "--- $out ---"
        Get-Content -LiteralPath $out -Encoding UTF8 | Write-Host
    }
    # 0 = in Ordnung, 1 = Warnungen (z. B. tote Links): beides gilt als bestanden.
    Add-Result "Aufgabe $Name ausgeführt" ($code -in 0, 1) "Exit-Code $code"
}

if ($RunPlan) {
    Invoke-Task $defaults.PlanTaskName 'plan'
}
if ($RunNow) {
    $task = Get-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $defaults.RunTaskName
    $wasDisabled = $task.State -eq 'Disabled'
    if ($wasDisabled) { Enable-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $defaults.RunTaskName | Out-Null }
    try {
        Invoke-Task $defaults.RunTaskName 'run'
    }
    finally {
        if ($wasDisabled) { Disable-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $defaults.RunTaskName | Out-Null }
    }
}

$results | Format-Table -AutoSize -Wrap | Out-String -Width 220 | Write-Host
$failed = @($results | Where-Object { $_.Ergebnis -ne 'OK' }).Count
if ($failed) {
    Write-Host "$failed Prüfung(en) fehlgeschlagen." -ForegroundColor Red
    exit 1
}
Write-Host 'Alle Prüfungen bestanden.' -ForegroundColor Green
exit 0
