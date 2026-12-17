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
Add-Result -Check 'Dienstkonto' -Ok $true -Detail "$($svc.Account) ($($svc.Sid.Value))"
if ($svc.IsGmsa -and (Get-Command Test-ADServiceAccount -ErrorAction SilentlyContinue)) {
    $gmsaOk = Test-ADServiceAccount -Identity $svc.SamAccountName
    Add-Result -Check 'gMSA auf diesem Server nutzbar' -Ok $gmsaOk -Detail 'Test-ADServiceAccount'
}
Add-Result -Check 'Anmelden als Batchauftrag' -Ok (Test-ZpBatchLogonRight -Sid $svc.Sid) -Detail 'lokale Sicherheitsrichtlinie'

$toolExe = Join-Path $InstallDir 'venv\Scripts\zensical-publisher.exe'
if (Test-Path -LiteralPath $toolExe) {
    $env:PYTHONUTF8 = '1'
    Add-Result -Check 'Programm' -Ok $true -Detail ((& $toolExe info) -join ', ')
}
else {
    Add-Result -Check 'Programm' -Ok $false -Detail "$toolExe fehlt"
}
$mermaid = Join-Path $InstallDir 'assets\mermaid.min.js'
Add-Result -Check 'Mermaid lokal' -Ok (Test-Path -LiteralPath $mermaid) -Detail $mermaid

$acl = Get-Acl -LiteralPath $DataDir
$svcRule = @($acl.Access | Where-Object {
        try { $_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value -eq $svc.Sid.Value } catch { $false }
    })
$modify = [System.Security.AccessControl.FileSystemRights]::Modify
Add-Result -Check 'Datenordner: keine geerbten Rechte' -Ok $acl.AreAccessRulesProtected -Detail $DataDir
Add-Result -Check 'Datenordner: Dienstkonto darf ändern' -Ok (@($svcRule | Where-Object { ($_.FileSystemRights -band $modify) -eq $modify }).Count -gt 0) -Detail ''

$configFile = Join-Path $DataDir 'config.yaml'
Add-Result -Check 'config.yaml vorhanden' -Ok (Test-Path -LiteralPath $configFile) -Detail $configFile

Add-Result -Check 'Ereignisquelle' -Ok ([System.Diagnostics.EventLog]::SourceExists($defaults.EventSource)) -Detail $defaults.EventSource

foreach ($name in $defaults.RunTaskName, $defaults.PlanTaskName) {
    $task = Get-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $name -ErrorAction SilentlyContinue
    if (-not $task) {
        Add-Result -Check "Aufgabe $name" -Ok $false -Detail 'fehlt'
        continue
    }
    $userSid = try {
        (New-Object System.Security.Principal.NTAccount $task.Principal.UserId).Translate(
            [System.Security.Principal.SecurityIdentifier]).Value
    }
    catch { '' }
    Add-Result -Check "Aufgabe $name" -Ok ($userSid -eq $svc.Sid.Value) -Detail "Konto $($task.Principal.UserId), Zustand $($task.State)"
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
    Add-Result -Check "Aufgabe $Name ausgeführt" -Ok ($code -in 0, 1) -Detail "Exit-Code $code"
}

if ($RunPlan) {
    Invoke-Task -Name $defaults.PlanTaskName -Command 'plan'
}
if ($RunNow) {
    $task = Get-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $defaults.RunTaskName
    $wasDisabled = $task.State -eq 'Disabled'
    if ($wasDisabled) { Enable-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $defaults.RunTaskName | Out-Null }
    try {
        Invoke-Task -Name $defaults.RunTaskName -Command 'run'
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
