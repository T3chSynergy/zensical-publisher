#Requires -Version 5.1
<#
.SYNOPSIS
    Schlägt Lese- und Bearbeitungsgruppen für den Import aus den NTFS-Rechten vor.

.DESCRIPTION
    Teil des Umstiegs (docs/umstieg.md). Liest den Plan von
    "zensical-publisher import PROJEKTE --plan bereiche.json" und ergänzt je Bereich:

    - read_groups aus den Leserechten auf dem bisherigen Zielordner im Webserver
      (old_target). Wer dort heute lesen darf, sieht heute die Website.
    - edit_groups aus den Schreibrechten auf dem Quellordner (path). Wer dort
      schreiben darf, ist Autor und darf im Portal Läufe und Vorschau anstoßen.

    Nicht übernommen werden Systemkonten (SYSTEM, Administratoren, Ersteller-Besitzer,
    TrustedInstaller, IIS-Konten, Sicherungs-Operatoren), die mit -ExcludeAccount
    genannten Konten (z. B. das Dienstkonto der alten Lösung) und Verweigern-Einträge
    (die werden als Hinweis gemeldet). Dürfen "Jeder", "Authentifizierte Benutzer",
    "Benutzer" oder "Domänen-Benutzer" lesen, bleiben die read_groups leer (alle
    angemeldeten Benutzer). Einzelne Benutzer statt Gruppen werden gemeldet, aber
    nicht übernommen.

    Vorhandene Einträge im Plan bleiben, außer mit -Force. Das Skript ändert nur die
    Plan-Datei, nie Rechte. Danach den Plan prüfen und mit
    "zensical-publisher import --apply bereiche.json" übernehmen.

.PARAMETER Plan
    Plan-Datei (JSON) von "zensical-publisher import".

.PARAMETER ExcludeAccount
    Weitere Konten oder Gruppen, die nicht übernommen werden, z. B. 'FIRMA\svc-alt'.

.PARAMETER Force
    Vorhandene read_groups und edit_groups im Plan überschreiben.

.EXAMPLE
    .\Get-ZpLegacyGroups.ps1 -Plan .\bereiche.json -ExcludeAccount 'FIRMA\svc-alt'
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string] $Plan,

    [string[]] $ExcludeAccount = @(),

    [switch] $Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'ZensicalPublisher.Deploy.psm1') -Force

$Plan = (Resolve-Path -LiteralPath $Plan).Path
$data = Get-Content -LiteralPath $Plan -Raw -Encoding UTF8 | ConvertFrom-Json
if ($data.version -ne 1) { throw "$Plan ist kein Plan von 'zensical-publisher import' (Version 1)." }

$excluded = @{}
foreach ($name in $ExcludeAccount) {
    try {
        $sid = (New-Object System.Security.Principal.NTAccount $name).Translate(
            [System.Security.Principal.SecurityIdentifier]).Value
        $excluded[$sid] = $true
    }
    catch {
        Write-Warning "-ExcludeAccount '$name' ist unbekannt und wird ignoriert."
    }
}

function Get-Group([string] $Path, [string] $Kind, [System.Collections.Generic.List[string]] $Notes) {
    $found = Get-ZpAclGroup -Path $Path -Kind $Kind -ExcludeSid @($excluded.Keys)
    foreach ($n in $found.Notes) { $Notes.Add($n) }
    return $found
}

Write-ZpStep "Rechte für $(@($data.areas).Count) Bereich(e)"
foreach ($area in @($data.areas)) {
    $notes = New-Object System.Collections.Generic.List[string]
    foreach ($n in @($area.notes)) { if ($n) { $notes.Add([string]$n) } }

    if ($Force -or -not @($area.read_groups).Count) {
        $read = Get-Group -Path $area.old_target -Kind 'read' -Notes $notes
        if ($read.Everyone) {
            $area.read_groups = @()
            $notes.Add('Website bisher für alle angemeldeten Benutzer lesbar (read_groups leer)')
        }
        else {
            $area.read_groups = @($read.Groups)
            if (-not $read.Groups.Count) { $notes.Add('keine Lesegruppe gefunden: read_groups prüfen') }
        }
    }
    if ($Force -or -not @($area.edit_groups).Count) {
        $edit = Get-Group -Path $area.path -Kind 'write' -Notes $notes
        $area.edit_groups = @($edit.Groups)
    }
    $area.notes = @($notes | Select-Object -Unique)
    Write-ZpInfo ('{0}: lesen {1}; bearbeiten {2}' -f $area.name,
        $(if (@($area.read_groups).Count) { @($area.read_groups) -join ', ' } else { '(alle angemeldeten)' }),
        $(if (@($area.edit_groups).Count) { @($area.edit_groups) -join ', ' } else { '-' }))
}

$json = $data | ConvertTo-Json -Depth 6
[IO.File]::WriteAllText($Plan, $json, (New-Object Text.UTF8Encoding $false))
Write-ZpOk "$Plan aktualisiert. Prüfen, dann: zensical-publisher import --apply `"$Plan`""
