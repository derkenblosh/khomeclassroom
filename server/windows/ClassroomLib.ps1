#Requires -RunAsAdministrator
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Root = $PSScriptRoot
$ConfigPath = Join-Path $Root "config.json"
$StatePath = Join-Path $Root "state.json"
$LogPath = Join-Path $Root "classroom.log"

function Write-ClassroomLog {
    param([string]$Message)
    $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -Path $LogPath -Value $line -Encoding UTF8
}

function Get-ClassroomConfig {
    if (-not (Test-Path $ConfigPath)) {
        throw "Missing $ConfigPath - run Install-Classroom.ps1 first."
    }
    $cfg = Get-Content -Raw -Path $ConfigPath | ConvertFrom-Json
    if ($cfg.StudentAccount) {
        $cfg.StudentAccount = $cfg.StudentAccount.ToString().ToLower()
    }
    $cfg
}

function Save-ClassroomState {
    param($State)
    ($State | ConvertTo-Json -Depth 6) | Set-Content -Path $StatePath -Encoding UTF8
}

function Get-ClassroomState {
    if (Test-Path $StatePath) {
        $s = Get-Content -Raw -Path $StatePath | ConvertFrom-Json
        if (-not $s.PSObject.Properties["etag"]) {
            $s | Add-Member -NotePropertyName etag -NotePropertyValue ""
        }
        if (-not $s.PSObject.Properties["kiosk"]) {
            $s | Add-Member -NotePropertyName kiosk -NotePropertyValue $false
        }
        if (-not $s.PSObject.Properties["kioskProfile"]) {
            $s | Add-Member -NotePropertyName kioskProfile -NotePropertyValue ""
        }
        return $s
    }
    return [pscustomobject]@{ etag = ""; kiosk = $false; kioskProfile = "" }
}

function Get-DesiredState {
    param($Config)
    $headers = @{ Authorization = "Bearer $($Config.DeviceToken)" }
    Invoke-RestMethod -Uri "$($Config.GateUrl.TrimEnd('/'))/api/v1/device" -Headers $headers -TimeoutSec 20
}

function Set-EdgePolicyList {
    param([string]$EdgeRoot, [string]$Name, [string[]]$Values)
    $path = Join-Path $EdgeRoot $Name
    if (Test-Path $path) {
        Remove-Item -Path $path -Recurse -Force
    }
    if (-not $Values -or $Values.Count -eq 0) { return }
    New-Item -Path $path -Force | Out-Null
    $i = 1
    foreach ($value in $Values) {
        New-ItemProperty -Path $path -Name "$i" -Value $value -PropertyType String -Force | Out-Null
        $i++
    }
}

$script:EdgeKioskDwordProps = @(
    "HomepageIsNewTabPage", "ShowHomeButton", "RestoreOnStartup", "HideFirstRunExperience",
    "InPrivateModeAvailability", "HubsSidebarEnabled", "DeveloperToolsAvailability",
    "BrowserGuestModeEnabled", "SmartScreenEnabled", "ForceGoogleSafeSearch",
    "PromotionalTabsEnabled", "StartupBoostEnabled", "BackgroundModeEnabled", "AutoImportAtFirstRun"
)
$script:EdgeKioskStringProps = @("HomepageLocation", "NewTabPageLocation")
$script:EdgeKioskListProps = @("URLAllowlist", "URLBlocklist", "RestoreOnStartupURLs", "ExtensionInstallForcelist", "ExtensionInstallAllowlist", "ExtensionInstallSources")

function Clear-EdgeKioskPoliciesAt {
    param([string]$EdgeRoot)
    foreach ($name in $script:EdgeKioskListProps) {
        $path = Join-Path $EdgeRoot $name
        if (Test-Path $path) { Remove-Item -Path $path -Recurse -Force }
    }
    if (Test-Path $EdgeRoot) {
        foreach ($prop in ($script:EdgeKioskDwordProps + $script:EdgeKioskStringProps)) {
            Remove-ItemProperty -Path $EdgeRoot -Name $prop -ErrorAction SilentlyContinue
        }
    }
}

function Convert-ToEdgeAllowList {
    param($Desired, $Config)
    $raw = New-Object System.Collections.Generic.List[string]
    if ($null -ne $Desired.allow) {
        foreach ($item in @($Desired.allow)) {
            if ($item) { [void]$raw.Add([string]$item) }
        }
    }
    $hostName = [string]$Config.ClassroomHost
    foreach ($extra in @(
            [string]$Config.PortalUrl
            "about:blank"
            "http://$hostName"
            "https://$hostName"
            "https://[*.]$hostName"
            "https://[*.]msn.com"
            "https://[*.]microsoft.com"
            "https://[*.]microsoftonline.com"
            "https://[*.]live.com"
            "https://[*.]msftauth.net"
            "https://[*.]msauth.net"
            "https://[*.]windows.net"
            "https://[*.]bing.com"
            "https://[*.]azureedge.net"
            "https://[*.]google.com"
            "https://google.com"
            "https://www.google.com"
        )) {
        if ($extra) { [void]$raw.Add($extra) }
    }
    $out = New-Object System.Collections.Generic.List[string]
    foreach ($p in $raw) {
        [void]$out.Add($p)
        if ($p -match '^https://\[\*\.\](.+)$') {
            $h = $Matches[1]
            [void]$out.Add("https://$h")
            [void]$out.Add("http://$h")
            if ($h -notlike "www.*") { [void]$out.Add("https://www.$h") }
        }
    }
    @($out | Select-Object -Unique)
}

function Convert-ToEdgePatternList {
    param([string[]]$Patterns)
    $raw = New-Object System.Collections.Generic.List[string]
    foreach ($item in @($Patterns)) {
        if ($item) { [void]$raw.Add([string]$item) }
    }
    $out = New-Object System.Collections.Generic.List[string]
    foreach ($p in $raw) {
        [void]$out.Add($p)
        if ($p -match '^https://\[\*\.\](.+)$') {
            $h = $Matches[1]
            [void]$out.Add("https://$h")
            [void]$out.Add("http://$h")
            if ($h -notlike "www.*") { [void]$out.Add("https://www.$h") }
        }
    }
    @($out | Select-Object -Unique)
}

function Set-EdgeKioskPoliciesAt {
    param([string]$EdgeRoot, $Config, $Desired)
    New-Item -Path $EdgeRoot -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "HomepageLocation" -Value $Config.PortalUrl -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "NewTabPageLocation" -Value $Config.PortalUrl -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "HomepageIsNewTabPage" -Value 0 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "ShowHomeButton" -Value 1 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "RestoreOnStartup" -Value 4 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "HideFirstRunExperience" -Value 1 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "InPrivateModeAvailability" -Value 0 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "HubsSidebarEnabled" -Value 0 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "DeveloperToolsAvailability" -Value 2 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "BrowserGuestModeEnabled" -Value 0 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "SmartScreenEnabled" -Value 1 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "ForceGoogleSafeSearch" -Value 1 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "PromotionalTabsEnabled" -Value 0 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "StartupBoostEnabled" -Value 0 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "BackgroundModeEnabled" -Value 0 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $EdgeRoot -Name "AutoImportAtFirstRun" -Value 4 -PropertyType DWord -Force | Out-Null
    Set-EdgePolicyList -EdgeRoot $EdgeRoot -Name "RestoreOnStartupURLs" -Values @($Config.PortalUrl)
}

function Set-EdgeUrlPoliciesAt {
    param([string]$EdgeRoot, $Config, $Desired)
    New-Item -Path $EdgeRoot -Force | Out-Null
    $mode = "allowlist"
    if ($Desired.PSObject.Properties["filter_mode"] -and $Desired.filter_mode) {
        $mode = [string]$Desired.filter_mode
    }
    if ($mode -eq "allowlist") {
        Set-EdgePolicyList -EdgeRoot $EdgeRoot -Name "URLAllowlist" -Values (Convert-ToEdgeAllowList -Desired $Desired -Config $Config)
        Set-EdgePolicyList -EdgeRoot $EdgeRoot -Name "URLBlocklist" -Values @("*")
    } else {
        $blocks = @()
        if ($null -ne $Desired.block) { $blocks = @($Desired.block) }
        Set-EdgePolicyList -EdgeRoot $EdgeRoot -Name "URLBlocklist" -Values (Convert-ToEdgePatternList -Patterns $blocks)
        $allowPath = Join-Path $EdgeRoot "URLAllowlist"
        if (Test-Path $allowPath) { Remove-Item -Path $allowPath -Recurse -Force }
    }
}

function Set-EdgeClassroomExtensionAt {
    param([string]$EdgeRoot, $Desired)
    if (-not $Desired.PSObject.Properties["edge_extension"] -or -not $Desired.edge_extension) { return }
    $id = [string]$Desired.edge_extension.id
    $update = [string]$Desired.edge_extension.update_url
    if (-not $id -or -not $update) { return }
    New-Item -Path $EdgeRoot -Force | Out-Null
    Set-EdgePolicyList -EdgeRoot $EdgeRoot -Name "ExtensionInstallForcelist" -Values @("$id;$update")
    Set-EdgePolicyList -EdgeRoot $EdgeRoot -Name "ExtensionInstallAllowlist" -Values @($id)
    $origin = ($update -replace '/gate/ext/updates\.xml$','')
    if ($origin) {
        Set-EdgePolicyList -EdgeRoot $EdgeRoot -Name "ExtensionInstallSources" -Values @("$origin/*")
    }
}

function Get-EdgeExtensionDir {
    "C:\ProgramData\Classroom\edge-ext"
}

function Sync-EdgeExtension {
    param($Config, $Desired)
    if (-not $Desired.PSObject.Properties["edge_extension"] -or -not $Desired.edge_extension) { return $false }
    $ext = $Desired.edge_extension
    $wantVer = [string]$ext.version
    if (-not $wantVer) { $wantVer = "1.0.0" }
    $extDir = Get-EdgeExtensionDir
    $verFile = "C:\ProgramData\Classroom\edge-ext-version.txt"
    $haveVer = if (Test-Path $verFile) { (Get-Content $verFile -Raw).Trim() } else { "" }
    if (($haveVer -eq $wantVer) -and (Test-Path (Join-Path $extDir "manifest.json"))) { return $false }
    Ensure-SnapDropFolder
    $zipUrl = [string]$ext.zip_url
    if (-not $zipUrl) {
        $zipUrl = "https://$($Config.ClassroomHost)/gate/ext/classroom-nav.zip"
    }
    $zip = Join-Path $env:TEMP "classroom-nav.zip"
    Invoke-WebRequest -Uri $zipUrl -OutFile $zip -UseBasicParsing -TimeoutSec 60
    if (Test-Path $extDir) { Remove-Item -Path $extDir -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $extDir | Out-Null
    Expand-Archive -Path $zip -DestinationPath $extDir -Force
    Remove-Item -Path $zip -Force -ErrorAction SilentlyContinue
    Set-Content -Path $verFile -Value $wantVer -Encoding ASCII
    Write-ClassroomLog "Synced Edge extension v$wantVer to $extDir"
    return $true
}

function Invoke-OnStudentHives {
    param($Config, [scriptblock]$Action)
    foreach ($p in @(Get-StudentProfiles -Config $Config)) {
        $sid = [string]$p.SID
        $sidRoot = "Registry::HKEY_USERS\$sid"
        $unload = $false
        $root = $sidRoot
        $already = [bool]$p.Loaded -or (Test-Path $sidRoot)
        if (-not $already) {
            $ntuser = Join-Path $p.LocalPath "NTUSER.DAT"
            if (-not (Test-Path $ntuser)) {
                Write-ClassroomLog "No NTUSER.DAT at $($p.LocalPath)"
                continue
            }
            $prev = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            $out = & cmd.exe /c "reg.exe load HKU\ClassroomTmp `"$ntuser`"" 2>&1
            $code = $LASTEXITCODE
            $ErrorActionPreference = $prev
            if ($code -ne 0) {
                Write-ClassroomLog "Skip hive load for $($p.LocalPath) (reg.exe $code $out)"
                continue
            }
            $root = "Registry::HKEY_USERS\ClassroomTmp"
            $unload = $true
        }
        try {
            & $Action $root $p
        } catch {
            Write-ClassroomLog "Student hive action failed on $($p.LocalPath): $_"
        } finally {
            if ($unload) {
                [gc]::Collect()
                [gc]::WaitForPendingFinalizers()
                $prev = $ErrorActionPreference
                $ErrorActionPreference = "Continue"
                $i = 0
                do {
                    Start-Sleep -Milliseconds 200
                    $null = & cmd.exe /c "reg.exe unload HKU\ClassroomTmp" 2>&1
                    $i++
                } while (($LASTEXITCODE -ne 0) -and ($i -lt 5))
                $ErrorActionPreference = $prev
            }
        }
    }
}

function Set-EdgeKioskPolicies {
    param($Config, $Desired)
    Set-EdgeKioskPoliciesAt -EdgeRoot "HKLM:\SOFTWARE\Policies\Microsoft\Edge" -Config $Config -Desired $Desired
    Set-EdgeUrlPoliciesAt -EdgeRoot "HKLM:\SOFTWARE\Policies\Microsoft\Edge" -Config $Config -Desired $Desired
    Invoke-OnStudentHives -Config $Config -Action {
        param($hive, $profile)
        $edge = Join-Path $hive "SOFTWARE\Policies\Microsoft\Edge"
        Set-EdgeKioskPoliciesAt -EdgeRoot $edge -Config $Config -Desired $Desired
        Set-EdgeUrlPoliciesAt -EdgeRoot $edge -Config $Config -Desired $Desired
        Set-EdgeClassroomExtensionAt -EdgeRoot $edge -Desired $Desired
        Write-ClassroomLog "Set Edge kiosk policies on $($profile.LocalPath)"
    }
}

function Set-EdgeStudentUrlPolicies {
    param($Config, $Desired)
    Invoke-OnStudentHives -Config $Config -Action {
        param($hive, $profile)
        $edge = Join-Path $hive "SOFTWARE\Policies\Microsoft\Edge"
        Set-EdgeUrlPoliciesAt -EdgeRoot $edge -Config $Config -Desired $Desired
        Set-EdgeClassroomExtensionAt -EdgeRoot $edge -Desired $Desired
        Write-ClassroomLog "Set Edge URL policies on $($profile.LocalPath)"
    }
}

function Clear-EdgeKioskPolicies {
    param($Config)
    Clear-EdgeKioskPoliciesAt -EdgeRoot "HKLM:\SOFTWARE\Policies\Microsoft\Edge"
    if ($Config) {
        Invoke-OnStudentHives -Config $Config -Action {
            param($hive, $profile)
            Clear-EdgeKioskPoliciesAt -EdgeRoot (Join-Path $hive "SOFTWARE\Policies\Microsoft\Edge")
            Write-ClassroomLog "Cleared Edge kiosk policies on $($profile.LocalPath)"
        }
    }
}

function Get-EdgePath {
    $candidates = @(
        "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
        "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
    )
    foreach ($p in $candidates) {
        if (Test-Path $p) { return $p }
    }
    throw "Microsoft Edge was not found."
}

function Get-KioskEdgeArgs {
    param($Config)
    $args = @(
        "--start-maximized"
        "--no-first-run"
        "--no-default-browser-check"
        "--disable-features=Translate"
    )
    $extDir = Get-EdgeExtensionDir
    if (Test-Path (Join-Path $extDir "manifest.json")) {
        $args += "--load-extension=`"$extDir`""
    }
    ($args -join " ") + " $($Config.PortalUrl)"
}

function Test-Windows11 {
    try {
        return ([Environment]::OSVersion.Version.Build -ge 22000)
    } catch {
        return $false
    }
}

function Write-KioskLauncher {
    param($Config)
    $edge = Get-EdgePath
    $url = [string]$Config.PortalUrl
    $edgeLit = $edge.Replace("'", "''")
    $urlLit = $url.Replace("'", "''")
    $ps = @(
        "Set-StrictMode -Version Latest"
        "`$edge = '$edgeLit'"
        "`$url = '$urlLit'"
        "while (`$true) {"
        "  try {"
        "    Start-Process -FilePath `$edge -ArgumentList @('--start-maximized','--no-first-run','--no-default-browser-check','--disable-features=Translate',`$url) -Wait"
        "  } catch {}"
        "  Start-Sleep -Seconds 2"
        "}"
    ) -join "`r`n"
    $path = Join-Path $Root "Start-KioskEdge.ps1"
    Set-Content -Path $path -Value $ps -Encoding ASCII
    return $path
}

function Get-KioskXml {
    param($Config)
    $edge = Get-EdgePath
    $profileId = "9A2A490F-10F6-4764-974A-43B19E722C23"
    $args = Get-KioskEdgeArgs -Config $Config
    @"
<?xml version="1.0" encoding="utf-8"?>
<AssignedAccessConfiguration xmlns="http://schemas.microsoft.com/AssignedAccess/2017/config" xmlns:v3="http://schemas.microsoft.com/AssignedAccess/2020/config">
  <Profiles>
    <Profile Id="{$profileId}">
      <KioskModeApp>
        <v3:ClassicApp Path="$edge" Arguments="$args" />
      </KioskModeApp>
    </Profile>
  </Profiles>
  <Configs>
    <Config>
      <Account>$(($Config.StudentAccount.ToString().ToLower()))</Account>
      <DefaultProfile Id="{$profileId}"/>
    </Config>
  </Configs>
</AssignedAccessConfiguration>
"@
}

function Set-AssignedAccessXml {
    param([string]$Xml)
    $ns = "root\cimv2\mdm\dmmap"
    $cls = "MDM_AssignedAccess"
    Get-CimInstance -Namespace $ns -ClassName $cls -ErrorAction SilentlyContinue | ForEach-Object {
        Remove-CimInstance -InputObject $_ -ErrorAction SilentlyContinue
    }
    New-CimInstance -Namespace $ns -ClassName $cls -Property @{
        ParentID      = "./Vendor/MSFT/AssignedAccess"
        InstanceID    = "AssignedAccess"
        Configuration = $Xml
    } | Out-Null
}

function Clear-AssignedAccessXml {
    $ns = "root\cimv2\mdm\dmmap"
    $cls = "MDM_AssignedAccess"
    Get-CimInstance -Namespace $ns -ClassName $cls -ErrorAction SilentlyContinue | ForEach-Object {
        try {
            if ($_.PSObject.Properties["Configuration"]) {
                $_.Configuration = $null
                Set-CimInstance -CimInstance $_ -ErrorAction SilentlyContinue
            }
        } catch { }
        try { Remove-CimInstance -InputObject $_ -ErrorAction SilentlyContinue } catch { }
    }
}

function Disconnect-StudentSessions {
    param($Config)
    $local = (($Config.StudentAccount -split '@')[0])
    $first = ($local -split "[.\-_]")[0]
    $needles = @($local, $first | Where-Object { $_ })
    $lines = @()
    try { $lines = @(query user 2>$null) } catch { return }
    foreach ($line in $lines) {
        $hit = $false
        foreach ($n in $needles) {
            if ($n -and ($line -imatch [regex]::Escape($n))) { $hit = $true }
        }
        if (-not $hit) { continue }
        if ($line -match "\s(\d+)\s+(Active|Disc|Disconnected)") {
            $id = $Matches[1]
            Write-ClassroomLog "Logging off session $id ($line)"
            logoff $id
        }
    }
}

function Get-StudentProfiles {
    param($Config)
    $needles = @(
        (($Config.StudentAccount -split '@')[0])
        ((($Config.StudentAccount -split '@')[0]) -split "[.\-_]")[0]
        "koenig"
    ) | Where-Object { $_ }
    $out = @()
    foreach ($p in Get-CimInstance Win32_UserProfile) {
        if ($p.Special -or -not $p.LocalPath) { continue }
        foreach ($n in $needles) {
            if ($p.LocalPath -imatch [regex]::Escape($n)) {
                $out += $p
                break
            }
        }
    }
    $out
}

function Set-StudentKioskShell {
    param($Config)
    $launcher = Write-KioskLauncher -Config $Config
    $shell = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$launcher`""
    $n = @(Get-StudentProfiles -Config $Config).Count
    if ($n -eq 0) {
        Write-ClassroomLog "No student profile matched $($Config.StudentAccount); cannot set Shell"
        return
    }
    Invoke-OnStudentHives -Config $Config -Action {
        param($hive, $profile)
        $winlogon = Join-Path $hive "Software\Microsoft\Windows NT\CurrentVersion\Winlogon"
        New-Item -Path $winlogon -Force | Out-Null
        Set-ItemProperty -Path $winlogon -Name "Shell" -Value $shell -Type String
        Write-ClassroomLog "Set kiosk Shell on $($profile.LocalPath)"
    }
}

function Clear-StudentKioskShell {
    param($Config)
    Invoke-OnStudentHives -Config $Config -Action {
        param($hive, $profile)
        $winlogon = Join-Path $hive "Software\Microsoft\Windows NT\CurrentVersion\Winlogon"
        if (Test-Path $winlogon) {
            Remove-ItemProperty -Path $winlogon -Name "Shell" -ErrorAction SilentlyContinue
            Write-ClassroomLog "Cleared kiosk Shell on $($profile.LocalPath)"
        }
    }
}

function Get-StudentSessionId {
    param($Config)
    $needles = @(
        (($Config.StudentAccount -split '@')[0])
        ((($Config.StudentAccount -split '@')[0]) -split "[.\-_]")[0]
        "kaleb"
    ) | Where-Object { $_ }
    $lines = @()
    try { $lines = @(query user 2>$null) } catch { return $null }
    foreach ($line in $lines) {
        $hit = $false
        foreach ($n in $needles) {
            if ($n -and ($line -imatch [regex]::Escape($n))) { $hit = $true }
        }
        if (-not $hit) { continue }
        if ($line -match "\s(\d+)\s+(Active|Disc|Disconnected)") {
            return [int]$Matches[1]
        }
    }
    return $null
}

function Restart-StudentEdge {
    param($Config)
    $sessionId = Get-StudentSessionId -Config $Config
    if ($null -eq $sessionId) { return }
    Get-Process msedge -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $sessionId } | Stop-Process -Force
    Start-Sleep -Seconds 2
    Start-KioskEdgeInStudentSession -Config $Config
}

function Start-KioskEdgeInStudentSession {
    param($Config)
    $user = Get-StudentSessionUser -Config $Config
    if (-not $user) { return }
    $sessionId = Get-StudentSessionId -Config $Config
    if ($null -ne $sessionId) {
        $running = @(Get-Process msedge -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $sessionId })
        if ($running.Count -gt 0) { return }
    }
    $edge = Get-EdgePath
    $arg = Get-KioskEdgeArgs -Config $Config
    $taskName = "Classroom Launch Edge"
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    $action = New-ScheduledTaskAction -Execute $edge -Argument $arg
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
    $once = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddYears(10))
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $once -Principal $principal -Settings $settings | Out-Null
    Start-ScheduledTask -TaskName $taskName
    Write-ClassroomLog "Started Edge for $user session=$sessionId"
}

function Get-StudentSessionUser {
    param($Config)
    $needles = @(
        (($Config.StudentAccount -split '@')[0])
        ((($Config.StudentAccount -split '@')[0]) -split "[.\-_]")[0]
        "kaleb"
    ) | Where-Object { $_ }
    $lines = @()
    try { $lines = @(query user 2>$null) } catch { $lines = @() }
    foreach ($line in $lines) {
        $hit = $false
        foreach ($n in $needles) {
            if ($n -and ($line -imatch [regex]::Escape($n))) { $hit = $true }
        }
        if (-not $hit) { continue }
        $trimmed = $line.Trim()
        if ($trimmed.StartsWith(">")) { $trimmed = $trimmed.Substring(1).Trim() }
        $user = ($trimmed -split "\s+")[0]
        if ($user) { return $user }
    }
    $logged = [string](Get-CimInstance Win32_ComputerSystem).UserName
    if ($logged) {
        foreach ($n in $needles) {
            if ($n -and ($logged -imatch [regex]::Escape($n))) { return $logged }
        }
    }
    return $null
}

function Ensure-SnapDropFolder {
    $dir = "C:\ProgramData\Classroom"
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    try {
        $acl = Get-Acl $dir
        $rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
            "BUILTIN\Users", "Modify", "ContainerInherit,ObjectInherit", "None", "Allow"
        )
        $acl.SetAccessRule($rule)
        Set-Acl -Path $dir -AclObject $acl
    } catch { }
}

function Ensure-ScreenshotTask {
    param($Config)
    Ensure-SnapDropFolder
    $user = Get-StudentSessionUser -Config $Config
    if (-not $user) { return }
    $script = Join-Path $Root "Send-ClassroomScreenshot.ps1"
    if (-not (Test-Path $script)) { return }
    $taskName = "Classroom Screen Snap"
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew
    $existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    $needsCreate = $true
    if ($existing) {
        $arg = ""
        $hasLogon = $false
        try { $arg = [string]$existing.Actions[0].Arguments } catch { }
        try {
            foreach ($t in @($existing.Triggers)) {
                if ($t.CimClass.CimClassName -match "Logon") { $hasLogon = $true }
            }
        } catch { }
        if (($arg -like "*Send-ClassroomScreenshot*") -and (-not $hasLogon)) { $needsCreate = $false }
        elseif ($needsCreate) {
            Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
        }
    }
    if (-not $needsCreate) { return }
    $tRepeat = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 3650)
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $tRepeat -Principal $principal -Settings $settings | Out-Null
}

function Send-DeskSnapshotFile {
    param($Config)
    $path = "C:\ProgramData\Classroom\latest.jpg"
    if (-not (Test-Path $path)) { return }
    $bytes = [System.IO.File]::ReadAllBytes($path)
    if ($bytes.Length -lt 800) { return }
    $name = [string]$Config.DeviceName
    if (-not $name) { $name = $env:COMPUTERNAME }
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $url = "$($Config.GateUrl.TrimEnd('/'))/api/v1/desk/screenshot"
    $req = [System.Net.HttpWebRequest]::Create($url)
    $req.Method = "POST"
    $req.ContentType = "image/jpeg"
    $req.Timeout = 30000
    $req.Headers.Add("Authorization", "Bearer $($Config.DeviceToken)")
    $req.Headers.Add("X-Device-Name", $name)
    $req.ContentLength = $bytes.Length
    $stream = $req.GetRequestStream()
    try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Close() }
    $resp = $req.GetResponse()
    $resp.Close()
}

function Sync-ClassroomScreenshot {
    param($Config)
    try { Ensure-ScreenshotTask -Config $Config } catch { Write-ClassroomLog "Screenshot task: $_" }
    try { Start-ScheduledTask -TaskName "Classroom Screen Snap" -ErrorAction SilentlyContinue } catch { }
    try { Send-DeskSnapshotFile -Config $Config } catch { Write-ClassroomLog "Screenshot upload: $_" }
}

function Test-KioskConfigured {
    try {
        $obj = Get-CimInstance -Namespace "root\cimv2\mdm\dmmap" -ClassName MDM_AssignedAccess -ErrorAction Stop
        $prop = $obj.PSObject.Properties["Configuration"]
        return [bool]($prop -and $prop.Value)
    } catch {
        return $false
    }
}

function Sync-ClassroomOnce {
    $config = Get-ClassroomConfig
    $desired = Get-DesiredState -Config $config
    $state = Get-ClassroomState
    $kioskNow = Test-KioskConfigured
    $want = [bool]$desired.kiosk
    $was = [bool]$state.kiosk
    $etagChanged = ($state.etag -ne $desired.etag)
    $kioskProfile = "shell-watchdog-1"
    $turningOn = $want -and -not $was
    $profileChanged = $want -and ([string]$state.kioskProfile -ne $kioskProfile)
    $turningOff = (-not $want) -and ($was -or $kioskNow)

    $extChanged = $false
    try {
        $extChanged = [bool](Sync-EdgeExtension -Config $config -Desired $desired)
    } catch {
        Write-ClassroomLog "Edge extension sync: $_"
    }

    if ($want) {
        try {
            Set-EdgeKioskPolicies -Config $config -Desired $desired
        } catch {
            Write-ClassroomLog "Edge policies: $_"
        }
        if ($turningOn -or $profileChanged) {
            try { Clear-AssignedAccessXml } catch { Write-ClassroomLog "Clear Assigned Access: $_" }
            if (Test-Windows11) {
                try {
                    Set-AssignedAccessXml -Xml (Get-KioskXml -Config $config)
                    Write-ClassroomLog "Assigned Access XML applied"
                } catch {
                    Write-ClassroomLog "Assigned Access error: $_"
                }
            } else {
                Write-ClassroomLog "Windows 10: skip Assigned Access; using Edge watchdog shell"
            }
            try {
                Set-StudentKioskShell -Config $config
            } catch {
                Write-ClassroomLog "Kiosk Shell error: $_"
            }
            try { Start-Process gpupdate.exe -ArgumentList "/target:computer /force" -Wait -WindowStyle Hidden } catch { }
            if ($turningOn -and (Get-Process explorer -ErrorAction SilentlyContinue)) {
                Write-ClassroomLog "Explorer still running; signing off student so kiosk can start"
                Disconnect-StudentSessions -Config $config
            }
        } elseif ($etagChanged) {
            try { Start-Process gpupdate.exe -ArgumentList "/target:computer /force" -Wait -WindowStyle Hidden } catch { }
            Write-ClassroomLog "Updated Edge allow list without restarting kiosk"
        }
        try { Start-KioskEdgeInStudentSession -Config $config } catch { Write-ClassroomLog "Launch Edge: $_" }
        if ($extChanged) {
            try { Restart-StudentEdge -Config $config } catch { Write-ClassroomLog "Restart Edge after extension: $_" }
        }
    } else {
        if ($turningOff) {
            Write-ClassroomLog "Disabling kiosk"
            try { Clear-AssignedAccessXml } catch { Write-ClassroomLog "Clear Assigned Access: $_" }
            try { Clear-StudentKioskShell -Config $config } catch { Write-ClassroomLog "Clear Shell: $_" }
            Clear-EdgeKioskPolicies -Config $config
            Disconnect-StudentSessions -Config $config
        } else {
            Clear-EdgeKioskPoliciesAt -EdgeRoot "HKLM:\SOFTWARE\Policies\Microsoft\Edge"
        }
        try {
            Set-EdgeStudentUrlPolicies -Config $config -Desired $desired
        } catch {
            Write-ClassroomLog "Edge URL policies: $_"
        }
        if ($extChanged) {
            try { Restart-StudentEdge -Config $config } catch { Write-ClassroomLog "Restart Edge after extension: $_" }
        }
    }

    Save-ClassroomState -State @{ etag = $desired.etag; kiosk = $want; kioskProfile = $(if ($want) { $kioskProfile } else { "" }) }
    if ($etagChanged -or $turningOn -or $turningOff -or $profileChanged) {
        Write-ClassroomLog "Synced etag=$($desired.etag) kiosk=$want profile=$kioskProfile"
    }
    try { Sync-ClassroomScreenshot -Config $config } catch { Write-ClassroomLog "Screenshot: $_" }
}
