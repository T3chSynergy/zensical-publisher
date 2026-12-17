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

# Konten, die nie übernommen werden (SIDs, damit es auch auf deutschen Servern passt)
$systemSids = @(
    'S-1-5-18',      # SYSTEM
    'S-1-5-19',      # Lokaler Dienst
    'S-1-5-20',      # Netzwerkdienst
    'S-1-3-0',       # Ersteller-Besitzer
    'S-1-3-1',       # Erstellergruppe
    'S-1-5-32-544',  # Administratoren
    'S-1-5-32-551',  # Sicherungs-Operatoren
    'S-1-5-32-568',  # IIS_IUSRS
    'S-1-5-17'       # IUSR
)
# Wer hier lesen darf, macht die Website für alle Angemeldeten sichtbar
$everyoneSids = @('S-1-1-0', 'S-1-5-11', 'S-1-5-32-545')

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

function Test-Right([System.Security.AccessControl.FileSystemAccessRule] $Rule, [string] $Kind) {
    $value = [long]$Rule.FileSystemRights
    # Generische Rechte stehen auf "nur Unterordner"-Einträgen: GENERIC_ALL, _READ, _WRITE
    $genericAll = 0x10000000L; $genericRead = 0x80000000L; $genericWrite = 0x40000000L
    if ($Kind -eq 'read') {
        return ($value -band 1) -ne 0 -or ($value -band ($genericAll -bor $genericRead)) -ne 0
    }
    return ($value -band 2) -ne 0 -or ($value -band ($genericAll -bor $genericWrite)) -ne 0
}

function Get-AccountKind([System.Security.Principal.SecurityIdentifier] $Sid) {
    # group, user oder unknown
    if ($Sid.Value -match '^S-1-5-21-.+-513$') { return 'everyone' }  # Domänen-Benutzer
    try {
        $entry = [adsi]"LDAP://<SID=$($Sid.Value)>"
        if ($entry.Path -and $entry.Properties['objectClass']) {
            if (@($entry.Properties['objectClass']) -contains 'group') { return 'group' }
            return 'user'
        }
    }
    catch {
        Write-Verbose "Kein AD-Eintrag für $($Sid.Value): $($_.Exception.Message)"
    }
    if (Get-Command Get-LocalGroup -ErrorAction SilentlyContinue) {
        if (Get-LocalGroup -SID $Sid -ErrorAction SilentlyContinue) { return 'group' }
        if (Get-LocalUser -SID $Sid -ErrorAction SilentlyContinue) { return 'user' }
    }
    return 'unknown'
}

function Get-Group([string] $Path, [string] $Kind, [System.Collections.Generic.List[string]] $Notes) {
    # Gibt @{ Groups = [string[]]; Everyone = [bool] } zurück
    $result = @{ Groups = New-Object System.Collections.Generic.List[string]; Everyone = $false }
    if (-not $Path -or -not (Test-Path -LiteralPath $Path)) {
        $Notes.Add("Rechte nicht lesbar, Ordner fehlt: $Path")
        return $result
    }
    $acl = Get-Acl -LiteralPath $Path
    foreach ($rule in $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])) {
        $sid = [System.Security.Principal.SecurityIdentifier] $rule.IdentityReference
        if ($systemSids -contains $sid.Value -or $excluded.ContainsKey($sid.Value)) { continue }
        if (-not (Test-Right -Rule $rule -Kind $Kind)) { continue }
        try { $name = $sid.Translate([System.Security.Principal.NTAccount]).Value } catch { $name = $sid.Value }
        if ($name -like 'IIS APPPOOL\*' -or $name -like 'NT SERVICE\*') { continue }
        if ($rule.AccessControlType -eq 'Deny') {
            $Notes.Add("Verweigern-Eintrag für $name auf $Path (nicht übernommen, bitte prüfen)")
            continue
        }
        $type = if ($everyoneSids -contains $sid.Value) { 'everyone' } else { Get-AccountKind -Sid $sid }
        switch ($type) {
            'everyone' { $result.Everyone = $true }
            'user' { $Notes.Add("Benutzer $name hat Rechte auf $Path (nur Gruppen werden übernommen)") }
            default {
                if ($type -eq 'unknown') { $Notes.Add("Typ von $name unbekannt, als Gruppe übernommen") }
                if (-not $result.Groups.Contains($name)) { $result.Groups.Add($name) }
            }
        }
    }
    return $result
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
