#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Schritt 4 der Installation: geplante Aufgaben unter dem Dienstkonto.

.DESCRIPTION
    Voraussetzung: Schritte 1 bis 3.

    Legt im Ordner "\zensical-publisher\" der Aufgabenplanung an:

      Veroeffentlichen   nach Zeitplan, zensical-publisher run
      Probelauf          ohne Zeitplan, zensical-publisher plan (ändert nichts)

    Beide rufen Invoke-ZensicalPublisher.ps1 auf, das die Ausgabe nach
    <DataDir>\logs\letzter-<Befehl>.txt schreibt.

    Weil unveränderte Bereiche nicht neu gebaut werden (Fingerabdruck), sind
    häufige Läufe günstig: Mit -EveryMinutes 15 erscheinen Änderungen nach
    höchstens einer Viertelstunde.

    "Veroeffentlichen" wird beim ersten Anlegen AUSGESCHALTET angelegt und erst mit
    -EnableTask (nach der Abnahme) eingeschaltet. Bei einem erneuten Aufruf bleibt
    ihr Zustand erhalten.

    Normales Konto: Die Aufgabenplanung braucht das Kennwort und speichert es
    selbst. Es wird abgefragt, wenn -Credential fehlt. Ein gMSA braucht keins.

.PARAMETER InstallDir
    Programmordner. Vorgabe: "C:\Program Files\zensical-publisher".

.PARAMETER DataDir
    Datenordner. Vorgabe: "C:\ProgramData\zensical-publisher".

.PARAMETER ServiceAccount
    Dienstkonto: "FIRMA\svc-publisher" oder "FIRMA\gmsa-publisher$".

.PARAMETER Credential
    Nur für ein normales Konto: Benutzer und Kennwort. Ohne Angabe wird gefragt.

.PARAMETER DailyAt
    Uhrzeiten der täglichen Läufe (HH:mm), mehrere möglich. Vorgabe: 05:00

.PARAMETER EveryMinutes
    Statt fester Uhrzeiten alle N Minuten laufen (5 bis 720).

.PARAMETER EnableTask
    Aufgabe "Veroeffentlichen" einschalten (erst nach erfolgreicher Abnahme).

.EXAMPLE
    .\Register-ZpTasks.ps1 -ServiceAccount 'FIRMA\gmsa-publisher$' -EveryMinutes 15
#>
[CmdletBinding()]
param(
    [string] $InstallDir = (Join-Path $env:ProgramFiles 'zensical-publisher'),

    [string] $DataDir = (Join-Path $env:ProgramData 'zensical-publisher'),

    [Parameter(Mandatory)]
    [string] $ServiceAccount,

    [System.Management.Automation.PSCredential] $Credential,

    [ValidatePattern('^([01]\d|2[0-3]):[0-5]\d$')]
    [string[]] $DailyAt = @('05:00'),

    [ValidateRange(0, 720)]
    [int] $EveryMinutes = 0,

    [switch] $EnableTask
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'ZensicalPublisher.Deploy.psm1') -Force
$defaults = Get-ZpDefault

if ($EveryMinutes -gt 0 -and $EveryMinutes -lt 5) { throw '-EveryMinutes muss mindestens 5 sein.' }
$wrapper = Join-Path $InstallDir 'app\deploy\windows\Invoke-ZensicalPublisher.ps1'
if (-not (Test-Path -LiteralPath $wrapper)) {
    throw "$wrapper fehlt. Zuerst Schritt 2 ausführen: .\Install-ZpProgram.ps1 -InstallDir '$InstallDir'"
}
if (-not (Test-Path -LiteralPath (Join-Path $DataDir 'config.yaml'))) {
    throw "$DataDir\config.yaml fehlt. Zuerst Schritt 3 ausführen: .\Initialize-ZpDataDir.ps1"
}

Write-ZpStep 'Dienstkonto'
$svc = Resolve-ZpAccount -Name $ServiceAccount
if (-not $svc.IsGmsa) {
    if (-not $Credential) {
        $Credential = Get-Credential -UserName $svc.Account -Message "Kennwort von $($svc.Account) für die Aufgabenplanung"
    }
    $svc.Credential = $Credential
    Write-Warning 'Konto mit Kennwort: Nach einem Kennwortwechsel dieses Skript erneut ausführen. Besser ist ein gMSA.'
}
Write-ZpOk $svc.Account

$psExe = Get-ZpPowerShellExe
function New-WrapperAction([string] $Command) {
    $arguments = ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{0}" -Command {1} -InstallDir "{2}" -DataDir "{3}"' -f
        $wrapper, $Command, $InstallDir, $DataDir)
    New-ScheduledTaskAction -Execute $psExe -Argument $arguments -WorkingDirectory $DataDir
}

Write-ZpStep "Aufgaben in $($defaults.TaskPath)"
$runTask = Get-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $defaults.RunTaskName -ErrorAction SilentlyContinue
if ($runTask -and $runTask.State -eq 'Running') {
    throw 'Die Veröffentlichung läuft gerade. Bitte das Ende abwarten und das Skript dann erneut starten.'
}
$wasEnabled = $false
if ($runTask) { $wasEnabled = $runTask.State -ne 'Disabled' }

if ($EveryMinutes -gt 0) {
    $trigger = New-ScheduledTaskTrigger -Daily -At '00:00'
    $trigger.Repetition = (New-ScheduledTaskTrigger -Once -At '00:00' `
            -RepetitionInterval (New-TimeSpan -Minutes $EveryMinutes) -RepetitionDuration (New-TimeSpan -Days 1)).Repetition
    $triggers = @($trigger)
    $schedule = "alle $EveryMinutes Minuten"
}
else {
    $triggers = @($DailyAt | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ })
    $schedule = "täglich um $($DailyAt -join ', ')"
}
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 4) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ZpTask -TaskPath $defaults.TaskPath -TaskName $defaults.RunTaskName -Account $svc `
    -Action (New-WrapperAction 'run') -Trigger $triggers -Settings $settings `
    -Description 'zensical-publisher: Websites bauen und veröffentlichen (zensical-publisher run)'
if ($EnableTask -or $wasEnabled) {
    Enable-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $defaults.RunTaskName | Out-Null
    Write-ZpOk "$($defaults.RunTaskName): $schedule, EINGESCHALTET"
}
else {
    Disable-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $defaults.RunTaskName | Out-Null
    Write-ZpOk "$($defaults.RunTaskName): $schedule, noch AUSGESCHALTET (nach der Abnahme mit -EnableTask einschalten)"
}

$planSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ZpTask -TaskPath $defaults.TaskPath -TaskName $defaults.PlanTaskName -Account $svc `
    -Action (New-WrapperAction 'plan') -Settings $planSettings `
    -Description 'zensical-publisher: Probelauf (zensical-publisher plan), ändert nichts. Ausgabe in logs\letzter-plan.txt'
Write-ZpOk "$($defaults.PlanTaskName): nur von Hand"

Write-Host ''
Write-ZpInfo 'Nächster Schritt (Abnahme):'
Write-ZpInfo "  .\Test-ZensicalPublisher.ps1 -ServiceAccount '$($svc.Account)' -RunPlan"
