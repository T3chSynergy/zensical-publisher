#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Schritt 2 der Installation: installiert zensical-publisher mit Python, Paketen und Mermaid.

.DESCRIPTION
    Voraussetzung: uv aus Schritt 1 (Install-ZpUv.ps1) liegt in <InstallDir>\bin.

    Das Skript
    1. kopiert den Quellstand (dieses Repository) nach <InstallDir>\app,
    2. lässt uv Python in der Version aus .python-version nach <InstallDir>\python
       installieren (eigenes Python, ein vorhandenes Python bleibt unberührt,
       kein Eintrag in PATH oder Registry),
    3. lässt uv die Pakete exakt in den Versionen aus uv.lock (darunter Zensical)
       in die virtuelle Umgebung <InstallDir>\venv installieren. Danach gibt es
       <InstallDir>\venv\Scripts\zensical-publisher.exe.
    4. legt die Mermaid-Bibliothek nach <InstallDir>\assets\mermaid.min.js, damit
       Diagramme nichts aus dem Internet laden (zensical.mermaid_js in config.yaml).
       Quelle ist das npm-Paket "mermaid" (MIT-Lizenz); die Datei wird gegen die
       Prüfsumme (SHA-512) aus der npm-Registry geprüft.

    Download-Quellen: Python von github.com (python-build-standalone), Pakete von
    pypi.org, Mermaid von registry.npmjs.org. Über einen Proxy vorher
    $env:HTTPS_PROXY setzen. Den Zwischenspeicher legt uv in <InstallDir>\uv-cache ab.

    Konten, Rechte, Konfiguration und Aufgaben richtet dieses Skript nicht ein
    (Schritte 3 und 4). Erneut ausgeführt aktualisiert es auf den neuen Quellstand.

.PARAMETER InstallDir
    Programmordner. Vorgabe: "C:\Program Files\zensical-publisher".

.PARAMETER SourcePath
    Ordner mit dem Quellstand (enthält pyproject.toml und uv.lock).
    Vorgabe: zwei Ebenen über diesem Skript, also die Wurzel des Repositorys.

.PARAMETER MermaidVersion
    Version des npm-Pakets mermaid. Vorgabe: die getestete Version.

.PARAMETER MermaidJs
    Optional: vorab geladene mermaid.min.js (für Server ohne Zugriff auf
    registry.npmjs.org). Die Herkunft muss man dann selbst prüfen.

.PARAMETER SkipMermaid
    Mermaid nicht installieren (Diagramme laden die Bibliothek dann aus dem Internet).

.EXAMPLE
    .\Install-ZpProgram.ps1 -InstallDir 'C:\Program Files\zensical-publisher'
#>
[CmdletBinding()]
param(
    [string] $InstallDir = (Join-Path $env:ProgramFiles 'zensical-publisher'),

    [string] $SourcePath = (Join-Path $PSScriptRoot '..\..'),

    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string] $MermaidVersion = '12.4.1',

    [string] $MermaidJs,

    [switch] $SkipMermaid
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # Invoke-WebRequest ist mit Fortschrittsbalken sehr langsam

Import-Module (Join-Path $PSScriptRoot 'ZensicalPublisher.Deploy.psm1') -Force
$defaults = Get-ZpDefault

$SourcePath = (Resolve-Path -LiteralPath $SourcePath).Path
foreach ($required in 'pyproject.toml', 'uv.lock', '.python-version', 'src', 'deploy\windows\Invoke-ZensicalPublisher.ps1') {
    if (-not (Test-Path -LiteralPath (Join-Path $SourcePath $required))) {
        throw "Im Quellordner '$SourcePath' fehlt '$required'. Bitte -SourcePath auf die Wurzel des Repositorys setzen."
    }
}
$uvExe = Join-Path $InstallDir 'bin\uv.exe'
if (-not (Test-Path -LiteralPath $uvExe)) {
    throw "uv fehlt ($uvExe). Zuerst Schritt 1 ausführen: .\Install-ZpUv.ps1 -InstallDir '$InstallDir'"
}
$appDir = Join-Path $InstallDir 'app'
$pythonDir = Join-Path $InstallDir 'python'
$venvDir = Join-Path $InstallDir 'venv'
$cacheDir = Join-Path $InstallDir 'uv-cache'
$assetsDir = Join-Path $InstallDir 'assets'
$toolExe = Join-Path $venvDir 'Scripts\zensical-publisher.exe'

# Ein laufender Lauf benutzt die Programmdateien.
$runTask = Get-ScheduledTask -TaskPath $defaults.TaskPath -TaskName $defaults.RunTaskName -ErrorAction SilentlyContinue
if ($runTask -and $runTask.State -eq 'Running') {
    throw 'Die Veröffentlichung läuft gerade. Bitte das Ende abwarten und das Skript dann erneut starten.'
}
if (Test-Path -LiteralPath $toolExe) {
    $running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
            try { $_.Path -and $_.Path.StartsWith($InstallDir, [StringComparison]::OrdinalIgnoreCase) } catch { $false }
        })
    if ($running) {
        throw "Programme aus $InstallDir laufen gerade ($($running[0].Name), Prozess $($running[0].Id)). Bitte das Ende abwarten."
    }
}

Write-ZpStep "Quellstand nach $appDir"
# robocopy /MIR spiegelt den Quellstand; Exit-Codes unter 8 bedeuten Erfolg.
& robocopy.exe $SourcePath $appDir /MIR /NFL /NDL /NJH /NJS /NP `
    /XD .git .venv venv __pycache__ .pytest_cache .mypy_cache .ruff_cache logs state work site `
    /XF config.yaml zensical.defaults.toml .neutral-terms.txt | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy ist fehlgeschlagen (Exit-Code $LASTEXITCODE)." }
Get-ChildItem -LiteralPath $appDir -Recurse -File -Include '*.ps1', '*.psm1' | Unblock-File
Write-ZpOk 'kopiert.'

# uv nur mit eigenen Ordnern unter $InstallDir betreiben, unabhängig vom Profil des Admins.
$uvEnv = [ordered]@{
    UV_PYTHON_INSTALL_DIR  = $pythonDir
    UV_PYTHON_PREFERENCE   = 'only-managed'
    UV_PROJECT_ENVIRONMENT = $venvDir
    UV_CACHE_DIR           = $cacheDir
    UV_LINK_MODE           = 'copy'
    UV_NO_CONFIG           = '1'
}
$savedEnv = @{}
foreach ($k in $uvEnv.Keys) {
    $savedEnv[$k] = [Environment]::GetEnvironmentVariable($k, 'Process')
    [Environment]::SetEnvironmentVariable($k, $uvEnv[$k], 'Process')
}
try {
    $pyVersion = (Get-Content -LiteralPath (Join-Path $appDir '.python-version') -TotalCount 1).Trim()
    Write-ZpStep "Python $pyVersion nach $pythonDir"
    Invoke-ZpNative -FilePath $uvExe -Description 'uv python install' `
        -ArgumentList @('python', 'install', $pyVersion, '--no-bin', '--no-registry')

    Write-ZpStep "Pakete laut uv.lock nach $venvDir"
    # --reinstall-package: Bei einem Update ändert sich meist nur der Quellcode, nicht die
    # Versionsnummer; ohne den Schalter hielte uv das Paket für aktuell.
    Invoke-ZpNative -FilePath $uvExe -Description 'uv sync' `
        -ArgumentList @('sync', '--project', $appDir, '--locked', '--no-dev', '--no-editable',
            '--reinstall-package', 'zensical-publisher', '--python', $pyVersion)
}
finally {
    foreach ($k in $savedEnv.Keys) {
        [Environment]::SetEnvironmentVariable($k, $savedEnv[$k], 'Process')
    }
}
if (-not (Test-Path -LiteralPath $toolExe)) { throw "$toolExe fehlt nach der Installation." }
Write-ZpOk ((& $toolExe info) -join ', ')

if (-not $SkipMermaid) {
    $mermaidFile = Join-Path $assetsDir 'mermaid.min.js'
    $versionFile = Join-Path $assetsDir 'mermaid.version.txt'
    Write-ZpStep "Mermaid $MermaidVersion nach $mermaidFile"
    if (-not (Test-Path -LiteralPath $assetsDir)) { New-Item -ItemType Directory -Path $assetsDir | Out-Null }
    $current = if (Test-Path -LiteralPath $versionFile) { (Get-Content -LiteralPath $versionFile -TotalCount 1).Trim() } else { '' }
    if ($MermaidJs) {
        Copy-Item -LiteralPath $MermaidJs -Destination $mermaidFile -Force
        Set-Content -LiteralPath $versionFile -Value 'eigene Datei' -Encoding ASCII
        Write-ZpInfo "Verwende $MermaidJs (ohne Prüfsummenvergleich, bitte Herkunft selbst prüfen)."
    }
    elseif ($current -eq $MermaidVersion -and (Test-Path -LiteralPath $mermaidFile)) {
        Write-ZpOk "Mermaid $MermaidVersion ist bereits installiert."
    }
    else {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $meta = Invoke-RestMethod -Uri "https://registry.npmjs.org/mermaid/$MermaidVersion" -UseBasicParsing
        $integrity = [string]$meta.dist.integrity
        if ($integrity -notmatch '^sha512-(.+)$') { throw "Unbekannte Prüfsumme in der npm-Registry: '$integrity'" }
        $expected = $Matches[1]
        $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ('zp-mermaid-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $tmp | Out-Null
        try {
            $tgz = Join-Path $tmp 'mermaid.tgz'
            Write-ZpInfo "Lade $($meta.dist.tarball)"
            Invoke-WebRequest -Uri $meta.dist.tarball -OutFile $tgz -UseBasicParsing
            $sha = [System.Security.Cryptography.SHA512]::Create()
            $stream = [System.IO.File]::OpenRead($tgz)
            try { $actual = [Convert]::ToBase64String($sha.ComputeHash($stream)) } finally { $stream.Dispose(); $sha.Dispose() }
            if ($actual -ne $expected) { throw "SHA-512 von mermaid stimmt nicht (erwartet $expected, erhalten $actual)." }
            Write-ZpOk 'Prüfsumme stimmt.'
            # tar.exe gehört seit Windows 10 1803 / Server 2019 zu Windows.
            Invoke-ZpNative -FilePath 'tar.exe' -Description 'tar' `
                -ArgumentList @('-xzf', $tgz, '-C', $tmp, 'package/dist/mermaid.min.js', 'package/LICENSE')
            Copy-Item -LiteralPath (Join-Path $tmp 'package\dist\mermaid.min.js') -Destination $mermaidFile -Force
            Copy-Item -LiteralPath (Join-Path $tmp 'package\LICENSE') -Destination (Join-Path $assetsDir 'mermaid.LICENSE.txt') -Force
            Set-Content -LiteralPath $versionFile -Value $MermaidVersion -Encoding ASCII
        }
        finally {
            Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
        }
        Write-ZpOk "Mermaid $MermaidVersion installiert."
    }
}

Write-ZpInfo "Programm:  $toolExe"
Write-ZpInfo "Nächster Schritt: .\Initialize-ZpDataDir.ps1 -InstallDir '$InstallDir' -DataDir <Datenordner> -ServiceAccount <Konto>"
