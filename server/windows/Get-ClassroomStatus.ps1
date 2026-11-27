#Requires -RunAsAdministrator
# Print kiosk diagnostics. Paste the output in chat (it does not print passwords or tokens).
Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"

$root = "$env:ProgramFiles\Classroom"
try { Start-Transcript -Path "$root\status-last.txt" -Force | Out-Null } catch { }
Write-Host "=== Windows ==="
Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion" | Select-Object ProductName, DisplayVersion, CurrentBuild | Format-List
Write-Host "=== Computer / users ==="
Write-Host "COMPUTERNAME=$env:COMPUTERNAME  USER=$env:USERNAME"
Write-Host "query user:"
query user 2>&1
Write-Host "profiles:"
Get-CimInstance Win32_UserProfile | Where-Object { -not $_.Special } | ForEach-Object { "$($_.LocalPath)  SID=$($_.SID) loaded=$($_.Loaded)" }

Write-Host "=== Classroom files ==="
Get-ChildItem $root -ErrorAction SilentlyContinue | Select-Object Name, Length, LastWriteTime | Format-Table -AutoSize
if (Test-Path "$root\config.json") {
    $j = Get-Content "$root\config.json" -Raw | ConvertFrom-Json
    Write-Host "StudentAccount=$($j.StudentAccount)"
    Write-Host "ClassroomHost=$($j.ClassroomHost)"
    Write-Host "DeviceName=$($j.DeviceName)"
    Write-Host "HasDeviceToken=$([bool]$j.DeviceToken) HasAdminToken=$([bool]$j.AdminToken)"
}
if (Test-Path "$root\state.json") { Write-Host "state.json=$(Get-Content "$root\state.json" -Raw)" }
if (Test-Path "$root\classroom.log") {
    Write-Host "=== classroom.log (last 40) ==="
    Get-Content "$root\classroom.log" -Tail 40
}

Write-Host "=== Scheduled task ==="
Get-ScheduledTask -TaskName "Classroom Desk Sync" -ErrorAction SilentlyContinue | Format-List TaskName, State
Get-ScheduledTaskInfo -TaskName "Classroom Desk Sync" -ErrorAction SilentlyContinue | Format-List LastRunTime, LastTaskResult, NextRunTime
Get-ScheduledTask -TaskName "Classroom Screen Snap" -ErrorAction SilentlyContinue | Format-List TaskName, State
Get-ScheduledTaskInfo -TaskName "Classroom Screen Snap" -ErrorAction SilentlyContinue | Format-List LastRunTime, LastTaskResult, NextRunTime
if (Test-Path "C:\ProgramData\Classroom\latest.jpg") {
    Write-Host "desk snap: $((Get-Item C:\ProgramData\Classroom\latest.jpg).LastWriteTime) size=$((Get-Item C:\ProgramData\Classroom\latest.jpg).Length)"
} else {
    Write-Host "desk snap: none yet"
}

Write-Host "=== Assigned Access CIM ==="
try {
    $aa = Get-CimInstance -Namespace "root\cimv2\mdm\dmmap" -ClassName MDM_AssignedAccess -ErrorAction Stop
    Write-Host "Instance exists. Configuration length=$(( [string]$aa.Configuration ).Length)"
    if ($aa.Configuration) { Write-Host $aa.Configuration }
} catch { Write-Host "Assigned Access CIM: $_" }

Write-Host "=== Edge policy keys ==="
"URLBlocklist", "URLAllowlist", "ExtensionInstallForcelist", "ExtensionInstallAllowlist", "ExtensionInstallSources" | ForEach-Object {
    $p = "HKLM:\SOFTWARE\Policies\Microsoft\Edge\$_"
    Write-Host "HKLM $_ exists=$(Test-Path $p)"
    if (Test-Path $p) {
        Get-ItemProperty $p -ErrorAction SilentlyContinue | Select-Object -Property * -ExcludeProperty PS* | Format-List
    }
}
$extDir = "C:\ProgramData\Classroom\edge-ext"
Write-Host "edge-ext dir exists=$(Test-Path $extDir) manifest=$(Test-Path (Join-Path $extDir 'manifest.json'))"
if (Test-Path (Join-Path $extDir "manifest.json")) {
    try {
        $m = Get-Content (Join-Path $extDir "manifest.json") -Raw | ConvertFrom-Json
        Write-Host "loaded extension version=$($m.version)"
    } catch { Write-Host "manifest read failed: $_" }
}
if (Test-Path "C:\ProgramData\Classroom\edge-ext-version.txt") {
    Write-Host "synced extension version=$(Get-Content C:\ProgramData\Classroom\edge-ext-version.txt -Raw)"
}
Write-Host "=== Extension download test ==="
try {
    $r = Invoke-WebRequest -Uri "https://khomeclassroom.duckdns.org/gate/ext/updates.xml" -UseBasicParsing -TimeoutSec 15
    Write-Host "updates.xml $($r.StatusCode) $($r.Content.Substring(0, [Math]::Min(120, $r.Content.Length)))"
} catch { Write-Host "updates.xml FAIL: $_" }
try {
    $r = Invoke-WebRequest -Uri "https://khomeclassroom.duckdns.org/gate/ext/classroom-nav.zip" -UseBasicParsing -TimeoutSec 30
    Write-Host "classroom-nav.zip $($r.StatusCode) bytes=$($r.RawContentLength)"
} catch { Write-Host "classroom-nav.zip FAIL: $_" }

Write-Host "=== Gate reachability ==="
try {
    $r = Invoke-WebRequest -Uri "https://khomeclassroom.duckdns.org/gate/health" -UseBasicParsing -TimeoutSec 15
    Write-Host "gate health $($r.StatusCode) $($r.Content)"
} catch { Write-Host "gate health FAIL: $_" }
if (Test-Path "$root\config.json") {
    try {
        $j = Get-Content "$root\config.json" -Raw | ConvertFrom-Json
        $h = @{ Authorization = "Bearer $($j.DeviceToken)" }
        $d = Invoke-RestMethod -Uri "$($j.GateUrl.TrimEnd('/'))/api/v1/device" -Headers $h -TimeoutSec 20
        Write-Host "desired kiosk=$($d.kiosk) etag=$($d.etag) portal=$($d.portal_url)"
        if ($d.edge_extension) {
            Write-Host "edge_extension id=$($d.edge_extension.id) version=$($d.edge_extension.version)"
            Write-Host "edge_extension update=$($d.edge_extension.update_url)"
        } else {
            Write-Host "edge_extension missing from device API"
        }
    } catch { Write-Host "device API FAIL: $_" }
}

Write-Host "=== Explorer / Edge ==="
Get-Process explorer, msedge -ErrorAction SilentlyContinue | Select-Object Name, Id | Format-Table -AutoSize
Write-Host "Done."

try {
    Stop-Transcript | Out-Null
} catch { }
try {
    $dump = if (Test-Path "$root\status-last.txt") { Get-Content "$root\status-last.txt" -Raw } else { "" }
    if ($dump) {
        Invoke-RestMethod -Method POST -Uri "https://khomeclassroom.duckdns.org/gate/api/v1/diagnostics" -ContentType "text/plain; charset=utf-8" -Body $dump -TimeoutSec 30 | Out-Null
        Write-Host "Uploaded status to https://khomeclassroom.duckdns.org/gate/install/"
    }
} catch {
    Write-Host "Auto-upload failed: $_"
    Write-Host "Paste the output at https://khomeclassroom.duckdns.org/gate/install/"
}
