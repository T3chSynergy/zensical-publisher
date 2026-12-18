#Requires -Version 5.1
<#
.SYNOPSIS
    Gemeinsame Hilfsfunktionen für die Installationsskripte von zensical-publisher.

.DESCRIPTION
    Wird von allen Installationsskripten in deploy\windows geladen. Enthält keine eigenständigen Schritte.

    Alle Konten werden über SIDs angesprochen, damit die Skripte auch auf
    deutschsprachigen Servern funktionieren ("Administratoren" statt
    "Administrators").
#>

Set-StrictMode -Version Latest

# Standardorte laut docs/betrieb-windows.md
$script:DefaultInstallDir = Join-Path $env:ProgramFiles 'zensical-publisher'
$script:DefaultDataDir = Join-Path $env:ProgramData 'zensical-publisher'
$script:EventSource = 'zensical-publisher'
$script:TaskPath = '\zensical-publisher\'
$script:RunTaskName = 'Veroeffentlichen'
$script:PlanTaskName = 'Probelauf'
$script:SiteName = 'wissen'
$script:WatchTaskName = 'Ueberwachung'
$script:PortalAppPool = 'zensical-publisher-portal'

$script:SidSystem = New-Object System.Security.Principal.SecurityIdentifier 'S-1-5-18'
$script:SidAdministrators = New-Object System.Security.Principal.SecurityIdentifier 'S-1-5-32-544'

function Get-ZpDefault {
    <#
    .SYNOPSIS
        Liefert die Standardwerte (Pfade, Namen) als Objekt.
    #>
    [CmdletBinding()]
    [OutputType([pscustomobject])]
    param()
    [pscustomobject]@{
        InstallDir    = $script:DefaultInstallDir
        DataDir       = $script:DefaultDataDir
        EventSource   = $script:EventSource
        TaskPath      = $script:TaskPath
        RunTaskName   = $script:RunTaskName
        PlanTaskName  = $script:PlanTaskName
        SiteName      = $script:SiteName
        WatchTaskName = $script:WatchTaskName
        PortalAppPool = $script:PortalAppPool
    }
}

function Write-ZpStep {
    <#
    .SYNOPSIS
        Überschrift eines Installationsschritts auf der Konsole.
    #>
    [CmdletBinding()]
    param([Parameter(Mandatory)][string] $Message)
    Write-Host ''
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-ZpInfo {
    <#
    .SYNOPSIS
        Eingerückte Zeile auf der Konsole.
    #>
    [CmdletBinding()]
    param([Parameter(Mandatory)][string] $Message)
    Write-Host "    $Message"
}

function Write-ZpOk {
    <#
    .SYNOPSIS
        Erfolgsmeldung (grün) auf der Konsole.
    #>
    [CmdletBinding()]
    param([Parameter(Mandatory)][string] $Message)
    Write-Host "    OK: $Message" -ForegroundColor Green
}

function Assert-ZpAdministrator {
    <#
    .SYNOPSIS
        Bricht ab, wenn die Sitzung nicht als Administrator (erhöht) läuft.
    #>
    [CmdletBinding()]
    param()
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object System.Security.Principal.WindowsPrincipal $identity
    if (-not $principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Dieses Skript muss in einer PowerShell "Als Administrator ausführen" gestartet werden.'
    }
}

function Resolve-ZpGmsa {
    <#
    .SYNOPSIS
        Normalisiert den Namen des gMSA und prüft, dass es im AD existiert.
    .DESCRIPTION
        Akzeptiert "gmsa-publisher", "gmsa-publisher$" oder "DOMAIN\gmsa-publisher$".
        Ohne Domäne wird die Domäne des angemeldeten Administrators verwendet.
        Liefert Account ("DOMAIN\name$"), SamAccountName ("name$") und Sid.
    #>
    [CmdletBinding()]
    [OutputType([pscustomobject])]
    param([Parameter(Mandatory)][string] $Name)

    $domain = $env:USERDOMAIN
    $sam = $Name
    if ($Name.Contains('\')) {
        $domain, $sam = $Name.Split('\', 2)
    }
    if (-not $sam.EndsWith('$')) {
        $sam = "$sam`$"
    }
    $account = "$domain\$sam"
    try {
        $sid = (New-Object System.Security.Principal.NTAccount $account).Translate(
            [System.Security.Principal.SecurityIdentifier])
    }
    catch {
        throw "Das Konto '$account' wurde nicht gefunden. Ist das gMSA angelegt und der Server Mitglied der Domäne?"
    }
    [pscustomobject]@{
        Account        = $account
        SamAccountName = $sam
        Sid            = $sid
        IsGmsa         = $true
        Credential     = $null
    }
}

function Resolve-ZpPasswordAccount {
    <#
    .SYNOPSIS
        Löst ein normales Konto mit Kennwort auf (Alternative zum gMSA, für Test-Server und CI).
    .DESCRIPTION
        Akzeptiert "name", ".\name", "COMPUTER\name" oder "DOMAIN\name". Ohne
        Domäne bzw. mit ".\" ist ein lokales Konto dieses Servers gemeint. Das
        Kennwort wird nur gebraucht, um die geplanten Aufgaben zu registrieren
        (die Aufgabenplanung speichert es selbst); der Aufrufer setzt dafür
        Credential im Ergebnis.
        Liefert dieselben Felder wie Resolve-ZpGmsa.
    #>
    [CmdletBinding()]
    [OutputType([pscustomobject])]
    param([Parameter(Mandatory)][string] $Name)

    $domain = $env:COMPUTERNAME
    $sam = $name
    if ($name.Contains('\')) {
        $domain, $sam = $name.Split('\', 2)
        if ($domain -eq '.') { $domain = $env:COMPUTERNAME }
    }
    if ($sam.EndsWith('$')) {
        throw "'$name' sieht aus wie ein gMSA. Für ein gMSA bitte -GmsaAccount verwenden bzw. den Namen mit `$ angeben."
    }
    $account = "$domain\$sam"
    try {
        $sid = (New-Object System.Security.Principal.NTAccount $account).Translate(
            [System.Security.Principal.SecurityIdentifier])
    }
    catch {
        throw "Das Konto '$account' wurde nicht gefunden."
    }
    [pscustomobject]@{
        Account        = $account
        SamAccountName = $sam
        Sid            = $sid
        IsGmsa         = $false
        Credential     = $null
    }
}

function Resolve-ZpAccount {
    <#
    .SYNOPSIS
        Löst das Dienstkonto auf: gMSA (Name endet auf "$") oder normales Konto.
    .DESCRIPTION
        "FIRMA\gmsa-publisher$" wird als gMSA behandelt, alles andere als Konto mit
        Kennwort ("FIRMA\svc-publisher", ".\zp-svc" für ein lokales Konto).
        Das Kennwort wird hier nicht gebraucht; nur Register-ZpTasks.ps1 fragt es ab.
    #>
    [CmdletBinding()]
    [OutputType([pscustomobject])]
    param([Parameter(Mandatory)][string] $Name)

    if ($Name.TrimEnd().EndsWith('$')) {
        Resolve-ZpGmsa -Name $Name
    }
    else {
        Resolve-ZpPasswordAccount -Name $Name
    }
}

function Set-ZpAcl {
    <#
    .SYNOPSIS
        Setzt eine feste, nicht geerbte ACL: SYSTEM und Administratoren Vollzugriff,
        das Dienstkonto mit den angegebenen Rechten, optional weitere Konten mit Lesen.
    .DESCRIPTION
        Idempotent: Die ACL wird jedes Mal vollständig neu gesetzt. Andere
        Einträge (z. B. geerbte Rechte für "Benutzer") werden entfernt.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string] $Path,
        [Parameter(Mandatory)][System.Security.Principal.SecurityIdentifier] $AccountSid,
        [Parameter(Mandatory)][System.Security.AccessControl.FileSystemRights] $AccountRights,
        [System.Security.Principal.SecurityIdentifier[]] $ReadSid = @()
    )
    $item = Get-Item -LiteralPath $Path -Force
    $isDir = $item.PSIsContainer
    if ($isDir) {
        $acl = New-Object System.Security.AccessControl.DirectorySecurity
        $inherit = [System.Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit'
    }
    else {
        $acl = New-Object System.Security.AccessControl.FileSecurity
        $inherit = [System.Security.AccessControl.InheritanceFlags]::None
    }
    $propagation = [System.Security.AccessControl.PropagationFlags]::None
    $allow = [System.Security.AccessControl.AccessControlType]::Allow
    $full = [System.Security.AccessControl.FileSystemRights]::FullControl

    $acl.SetAccessRuleProtection($true, $false)  # Vererbung aus, geerbte Einträge nicht übernehmen
    $acl.SetOwner($script:SidAdministrators)
    foreach ($rule in @(
            (New-Object System.Security.AccessControl.FileSystemAccessRule $script:SidSystem, $full, $inherit, $propagation, $allow),
            (New-Object System.Security.AccessControl.FileSystemAccessRule $script:SidAdministrators, $full, $inherit, $propagation, $allow),
            (New-Object System.Security.AccessControl.FileSystemAccessRule $AccountSid, $AccountRights, $inherit, $propagation, $allow)
        )) {
        $acl.AddAccessRule($rule)
    }
    $read = [System.Security.AccessControl.FileSystemRights]::ReadAndExecute
    foreach ($sid in $ReadSid) {
        $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule $sid, $read, $inherit, $propagation, $allow))
    }
    Set-Acl -LiteralPath $Path -AclObject $acl
}

function ConvertTo-ZpSidValue {
    <#
    .SYNOPSIS
        Eintrag aus secedit (z. B. "*S-1-5-32-544" oder "FIRMA\konto$") als SID-Text.
    .DESCRIPTION
        secedit /export schreibt Konten, die sich auflösen lassen, mit Namen statt
        mit SID. Für den Vergleich wird deshalb jeder Eintrag in eine SID übersetzt.
    #>
    [CmdletBinding()]
    [OutputType([string])]
    param([Parameter(Mandatory)][string] $Entry)
    if ($Entry.StartsWith('*')) { return $Entry.Substring(1) }
    try {
        return (New-Object System.Security.Principal.NTAccount $Entry).Translate(
            [System.Security.Principal.SecurityIdentifier]).Value
    }
    catch {
        return $Entry
    }
}

function Grant-ZpBatchLogonRight {
    <#
    .SYNOPSIS
        Gibt dem Konto lokal das Recht "Anmelden als Batchauftrag" (SeBatchLogonRight).
    .DESCRIPTION
        Nutzt secedit (lokale Sicherheitsrichtlinie). Ist das Recht schon
        vorhanden, wird nichts geändert. Wird das Recht per Gruppenrichtlinie
        verwaltet, überschreibt die GPO die lokale Einstellung beim nächsten
        gpupdate; dann muss das gMSA in der GPO ergänzt werden.
    #>
    [CmdletBinding()]
    [OutputType([bool])]
    param([Parameter(Mandatory)][System.Security.Principal.SecurityIdentifier] $Sid)

    $entry = "*$($Sid.Value)"
    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("zp-secedit-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        $export = Join-Path $tmp 'export.inf'
        & secedit.exe /export /cfg $export /areas USER_RIGHTS /quiet | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "secedit /export ist fehlgeschlagen (Exit-Code $LASTEXITCODE)." }

        $current = @()
        foreach ($line in (Get-Content -LiteralPath $export -Encoding Unicode)) {
            if ($line -match '^\s*SeBatchLogonRight\s*=\s*(.*)$') {
                $current = @($Matches[1].Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ })
            }
        }
        if (@($current | ForEach-Object { ConvertTo-ZpSidValue -Entry $_ }) -contains $Sid.Value) {
            return $false
        }
        $new = @($current + $entry) -join ','
        $inf = Join-Path $tmp 'import.inf'
        $db = Join-Path $tmp 'import.sdb'
        @(
            '[Unicode]'
            'Unicode=yes'
            '[Version]'
            'signature="$CHICAGO$"'
            'Revision=1'
            '[Privilege Rights]'
            "SeBatchLogonRight = $new"
        ) | Set-Content -LiteralPath $inf -Encoding Unicode
        & secedit.exe /configure /db $db /cfg $inf /areas USER_RIGHTS /quiet | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "secedit /configure ist fehlgeschlagen (Exit-Code $LASTEXITCODE)." }
        return $true
    }
    finally {
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Test-ZpBatchLogonRight {
    <#
    .SYNOPSIS
        Prüft, ob die SID in der lokalen Richtlinie "Anmelden als Batchauftrag" steht.
    #>
    [CmdletBinding()]
    [OutputType([bool])]
    param([Parameter(Mandatory)][System.Security.Principal.SecurityIdentifier] $Sid)

    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("zp-secedit-" + [guid]::NewGuid().ToString('N') + '.inf')
    try {
        & secedit.exe /export /cfg $tmp /areas USER_RIGHTS /quiet | Out-Null
        foreach ($line in (Get-Content -LiteralPath $tmp -Encoding Unicode)) {
            if ($line -match '^\s*SeBatchLogonRight\s*=\s*(.*)$') {
                $entries = $Matches[1].Split(',') | ForEach-Object { $_.Trim() }
                return (@($entries | ForEach-Object { ConvertTo-ZpSidValue -Entry $_ }) -contains $Sid.Value)
            }
        }
        return $false
    }
    finally {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }
}

function Register-ZpTask {
    <#
    .SYNOPSIS
        Registriert (oder ersetzt) eine geplante Aufgabe unter dem Dienstkonto.
    .DESCRIPTION
        gMSA: Prinzipal mit LogonType Password ohne Kennwort; Windows holt das
        Kennwort selbst aus dem AD.
        Konto mit Kennwort (Test-Server, CI): Die Aufgabenplanung bekommt
        Benutzer und Kennwort und speichert sie selbst.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string] $TaskPath,
        [Parameter(Mandatory)][string] $TaskName,
        [Parameter(Mandatory)][pscustomobject] $Account,
        [Parameter(Mandatory)][ciminstance[]] $Action,
        [ciminstance[]] $Trigger,
        [Parameter(Mandatory)][ciminstance] $Settings,
        [string] $Description = ''
    )
    $taskArgs = @{
        TaskPath    = $TaskPath
        TaskName    = $TaskName
        Action      = $Action
        Settings    = $Settings
        Force       = $true
    }
    if ($Trigger) { $taskArgs.Trigger = $Trigger }
    if ($Description) { $taskArgs.Description = $Description }  # leer lehnt Register-ScheduledTask ab
    if ($Account.IsGmsa) {
        $taskArgs.Principal = New-ScheduledTaskPrincipal -UserId $Account.Account -LogonType Password -RunLevel Limited
    }
    else {
        $taskArgs.User = $Account.Account
        $taskArgs.Password = $Account.Credential.GetNetworkCredential().Password
        $taskArgs.RunLevel = 'Limited'
    }
    Register-ScheduledTask @taskArgs | Out-Null
}

function Invoke-ZpTaskAndWait {
    <#
    .SYNOPSIS
        Startet eine vorhandene geplante Aufgabe und wartet auf ihr Ende.
    .OUTPUTS
        Der Exit-Code der Aufgabe (LastTaskResult).
    #>
    [CmdletBinding()]
    [OutputType([int])]
    param(
        [Parameter(Mandatory)][string] $TaskPath,
        [Parameter(Mandatory)][string] $TaskName,
        [int] $TimeoutSeconds = 600
    )
    $before = (Get-ScheduledTaskInfo -TaskPath $TaskPath -TaskName $TaskName).LastRunTime
    Start-ScheduledTask -TaskPath $TaskPath -TaskName $TaskName
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ($true) {
        Start-Sleep -Seconds 2
        $task = Get-ScheduledTask -TaskPath $TaskPath -TaskName $TaskName
        $info = Get-ScheduledTaskInfo -TaskPath $TaskPath -TaskName $TaskName
        $started = $info.LastRunTime -ne $before
        if ($started -and $task.State -ne 'Running') {
            # 267009 = läuft noch, 267011 = noch nie gelaufen
            if ($info.LastTaskResult -notin 267009, 267011) {
                return [int]$info.LastTaskResult
            }
        }
        if ((Get-Date) -gt $deadline) {
            throw "Die Aufgabe '$TaskPath$TaskName' ist nach $TimeoutSeconds Sekunden nicht fertig (Status: $($task.State))."
        }
    }
}

function Invoke-ZpNative {
    <#
    .SYNOPSIS
        Startet ein externes Programm und bricht nur bei Exit-Code ungleich 0 ab.
    .DESCRIPTION
        Programme wie uv schreiben Fortschritt nach stderr. Je nach Host (ISE,
        VS Code, Remoting) macht PowerShell 5.1 daraus unter
        ErrorActionPreference=Stop einen Abbruch (NativeCommandError), obwohl
        alles klappt. Hier wird stderr als normale Ausgabe angezeigt und
        ausschließlich der Exit-Code geprüft.
    #>
    param(
        [Parameter(Mandatory)][string]$FilePath,
        [string[]]$ArgumentList = @(),
        [Parameter(Mandatory)][string]$Description
    )
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    # uv und zensical-publisher (PYTHONUTF8=1) schreiben UTF-8; ohne das liest PowerShell
    # die Ausgabe in der OEM-Codepage und macht aus "ü" ein "Ã¼".
    $savedEncoding = [Console]::OutputEncoding
    try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false } catch { $savedEncoding = $null }
    try {
        & $FilePath @ArgumentList 2>&1 | ForEach-Object { Write-Host "    $_" }
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $saved
        if ($savedEncoding) { [Console]::OutputEncoding = $savedEncoding }
    }
    if ($code -ne 0) { throw "$Description ist fehlgeschlagen (Exit-Code $code)." }
}

function Get-ZpPowerShellExe {
    <#
    .SYNOPSIS
        Pfad zu Windows PowerShell 5.1 (für Aufgaben-Aktionen).
    #>
    [CmdletBinding()]
    [OutputType([string])]
    param()
    Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
}

# Konten, die bei Rechte-Vorschlägen nie übernommen werden (SIDs, damit es auch auf
# deutschen Servern passt)
$script:AclSystemSids = @(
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
# Wer hier lesen darf, macht einen Ordner für alle Angemeldeten sichtbar
$script:AclEveryoneSids = @('S-1-1-0', 'S-1-5-11', 'S-1-5-32-545')

function Test-ZpAclRight {
    <#
    .SYNOPSIS
        Gewährt die Regel Lesen ("read") bzw. Schreiben ("write")?
    #>
    [CmdletBinding()]
    [OutputType([bool])]
    param(
        [Parameter(Mandatory)][System.Security.AccessControl.FileSystemAccessRule] $Rule,
        [Parameter(Mandatory)][ValidateSet('read', 'write')][string] $Kind
    )
    $value = [long]$Rule.FileSystemRights
    # Generische Rechte stehen auf "nur Unterordner"-Einträgen: GENERIC_ALL, _READ, _WRITE
    $genericAll = 0x10000000L; $genericRead = 0x80000000L; $genericWrite = 0x40000000L
    if ($Kind -eq 'read') {
        return ($value -band 1) -ne 0 -or ($value -band ($genericAll -bor $genericRead)) -ne 0
    }
    return ($value -band 2) -ne 0 -or ($value -band ($genericAll -bor $genericWrite)) -ne 0
}

function Get-ZpAccountKind {
    <#
    .SYNOPSIS
        "group", "user", "everyone" (Domänen-Benutzer) oder "unknown".
    #>
    [CmdletBinding()]
    [OutputType([string])]
    param([Parameter(Mandatory)][System.Security.Principal.SecurityIdentifier] $Sid)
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

function Get-ZpAclGroup {
    <#
    .SYNOPSIS
        Gruppen mit Lese- bzw. Schreibrecht auf einem Ordner (für Vorschläge und den Bestandsschutz).
    .DESCRIPTION
        Übergeht Systemkonten, IIS-Konten und -ExcludeSid. Lesen "Jeder",
        "Authentifizierte Benutzer", "Benutzer" oder "Domänen-Benutzer", ist Everyone
        gesetzt. Einzelne Benutzer und Verweigern-Einträge erscheinen nur in Notes.
    .OUTPUTS
        Objekt mit Groups (string[]), Everyone (bool), Notes (string[]).
    #>
    [CmdletBinding()]
    [OutputType([pscustomobject])]
    param(
        [Parameter(Mandatory)][string] $Path,
        [Parameter(Mandatory)][ValidateSet('read', 'write')][string] $Kind,
        [string[]] $ExcludeSid = @()
    )
    $groups = New-Object System.Collections.Generic.List[string]
    $notes = New-Object System.Collections.Generic.List[string]
    $everyone = $false
    if (-not $Path -or -not (Test-Path -LiteralPath $Path)) {
        $notes.Add("Rechte nicht lesbar, Ordner fehlt: $Path")
        return [pscustomobject]@{ Groups = @(); Everyone = $false; Notes = @($notes) }
    }
    $acl = Get-Acl -LiteralPath $Path
    foreach ($rule in $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])) {
        $sid = [System.Security.Principal.SecurityIdentifier] $rule.IdentityReference
        if ($script:AclSystemSids -contains $sid.Value -or $ExcludeSid -contains $sid.Value) { continue }
        if (-not (Test-ZpAclRight -Rule $rule -Kind $Kind)) { continue }
        try { $name = $sid.Translate([System.Security.Principal.NTAccount]).Value } catch { $name = $sid.Value }
        if ($name -like 'IIS APPPOOL\*' -or $name -like 'NT SERVICE\*') { continue }
        if ($rule.AccessControlType -eq 'Deny') {
            $notes.Add("Verweigern-Eintrag für $name auf $Path (nicht übernommen, bitte prüfen)")
            continue
        }
        $type = if ($script:AclEveryoneSids -contains $sid.Value) { 'everyone' } else { Get-ZpAccountKind -Sid $sid }
        switch ($type) {
            'everyone' { $everyone = $true }
            'user' { $notes.Add("Benutzer $name hat Rechte auf $Path (nur Gruppen werden übernommen)") }
            default {
                if ($type -eq 'unknown') { $notes.Add("Typ von $name unbekannt, als Gruppe übernommen") }
                if (-not $groups.Contains($name)) { $groups.Add($name) }
            }
        }
    }
    [pscustomobject]@{ Groups = @($groups); Everyone = $everyone; Notes = @($notes) }
}
Export-ModuleMember -Function Get-ZpDefault, Write-ZpStep, Write-ZpInfo, Write-ZpOk,
    Assert-ZpAdministrator, Resolve-ZpGmsa, Resolve-ZpPasswordAccount, Resolve-ZpAccount, Set-ZpAcl,
    Grant-ZpBatchLogonRight, Test-ZpBatchLogonRight, Register-ZpTask, Invoke-ZpTaskAndWait,
    Invoke-ZpNative, Get-ZpPowerShellExe, Test-ZpAclRight, Get-ZpAccountKind, Get-ZpAclGroup
