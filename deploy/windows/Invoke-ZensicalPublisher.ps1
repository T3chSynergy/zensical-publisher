#Requires -Version 5.1
<#
.SYNOPSIS
    Startet zensical-publisher aus einer geplanten Aufgabe und behält die Ausgabe.

.DESCRIPTION
    Wird von den geplanten Aufgaben "\zensical-publisher\Veroeffentlichen",
    "\zensical-publisher\Probelauf" und "\zensical-publisher\Ueberwachung" aufgerufen
    (unter dem Dienstkonto). Der Wrapper

    - setzt Python auf UTF-8 (sonst scheitern Umlaute in der umgeleiteten Ausgabe),
    - setzt den Pfad zur Konfiguration,
    - schreibt die Konsolenausgabe nach <DataDir>\logs\letzter-<Befehl>.txt
      (die ausführliche JSON-Logdatei schreibt zensical-publisher selbst),
    - beendet sich mit dem Exit-Code von zensical-publisher (0-3), damit er in der
      Aufgabenplanung als "Letztes Ergebnis" erscheint.

    Kann zur Fehlersuche auch von Hand gestartet werden; dann läuft es unter dem
    eigenen Konto (mit dessen Rechten auf Quellen und Webserver).

.PARAMETER Command
    validate, plan, run oder check (= portal check-scheduler: Wächter für die
    Zeitsteuerung des Portals, Ereignis 2010).

.PARAMETER Arguments
    Weitere Argumente, z. B. @('--site', 'vertrieb') oder @('--force').
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('validate', 'plan', 'run', 'check')]
    [string] $Command,

    [string[]] $Arguments = @(),

    [string] $InstallDir = (Join-Path $env:ProgramFiles 'zensical-publisher'),

    [string] $DataDir = (Join-Path $env:ProgramData 'zensical-publisher')
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$exe = Join-Path $InstallDir 'venv\Scripts\zensical-publisher.exe'
$logDir = Join-Path $DataDir 'logs'
$outFile = Join-Path $logDir "letzter-$Command.txt"
$errFile = Join-Path $logDir "letzter-$Command.stderr.txt"

$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:ZENSICAL_PUBLISHER_CONFIG = Join-Path $DataDir 'config.yaml'

function Write-FallbackEvent([string] $Message) {
    # Nur falls zensical-publisher gar nicht starten konnte; sonst schreibt das Tool selbst.
    try {
        Write-EventLog -LogName Application -Source 'zensical-publisher' -EventId 1003 -EntryType Error -Message $Message
    }
    catch {
        Write-Error $Message -ErrorAction Continue
    }
}

try {
    if (-not (Test-Path -LiteralPath $logDir)) {
        New-Item -ItemType Directory -Path $logDir | Out-Null
    }
    if (-not (Test-Path -LiteralPath $exe)) {
        throw "zensical-publisher ist nicht installiert: $exe fehlt."
    }
    # Argumente für Start-Process quoten (Namen mit Leerzeichen bei --site).
    $all = if ($Command -eq 'check') { @('portal', 'check-scheduler') + $Arguments } else { @($Command) + $Arguments }
    $quoted = foreach ($a in $all) {
        if ($a -match '[\s"]') { '"' + ($a -replace '"', '\"') + '"' } else { $a }
    }
    $started = Get-Date
    $proc = Start-Process -FilePath $exe -ArgumentList $quoted -NoNewWindow -PassThru `
        -WorkingDirectory $DataDir -RedirectStandardOutput $outFile -RedirectStandardError $errFile
    $null = $proc.Handle  # nötig, damit ExitCode nach dem Ende verfügbar ist
    $proc.WaitForExit()
    $code = $proc.ExitCode

    # Fehlerausgabe an die Ausgabedatei anhängen, damit alles in einer Datei steht.
    $stderr = Get-Content -LiteralPath $errFile -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
    if ($stderr) {
        Add-Content -LiteralPath $outFile -Encoding UTF8 -Value "`r`n--- Fehlerausgabe ---`r`n$stderr"
    }
    Remove-Item -LiteralPath $errFile -ErrorAction SilentlyContinue
    Add-Content -LiteralPath $outFile -Encoding UTF8 -Value (
        "`r`n--- zensical-publisher $Command, gestartet {0:yyyy-MM-dd HH:mm:ss}, Konto {1}, Exit-Code {2} ---" -f
        $started, [System.Security.Principal.WindowsIdentity]::GetCurrent().Name, $code)
    exit $code
}
catch {
    Write-FallbackEvent "zensical-publisher $Command konnte nicht gestartet werden: $($_.Exception.Message)"
    exit 3
}
