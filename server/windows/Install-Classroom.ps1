#Requires -RunAsAdministrator
<#
.SYNOPSIS
  One-time install on the student Windows PC (run while signed in as the admin Microsoft account).

.EXAMPLE
  .\Install-Classroom.ps1 -ClassroomHost "deskview.duckdns.org" -DeviceToken "..." -AdminToken "..."
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$ClassroomHost,

    [Parameter(Mandatory = $true)]
    [string]$DeviceToken,

    [string]$AdminToken = "",

    [string]$StudentAccount = "kaleb.daniel.koenig@outlook.com",

    [string]$MeshAgentPath = "",

    [string]$InstallDir = "$env:ProgramFiles\Classroom"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$here = $PSScriptRoot
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null

Copy-Item -Force -Path (Join-Path $here "ClassroomLib.ps1") -Destination $InstallDir
Copy-Item -Force -Path (Join-Path $here "Sync-Classroom.ps1") -Destination $InstallDir
Copy-Item -Force -Path (Join-Path $here "Enable-Kiosk.ps1") -Destination $InstallDir
Copy-Item -Force -Path (Join-Path $here "Disable-Kiosk.ps1") -Destination $InstallDir
Copy-Item -Force -Path (Join-Path $here "Fix-KioskAccount.ps1") -Destination $InstallDir -ErrorAction SilentlyContinue
Copy-Item -Force -Path (Join-Path $here "Get-ClassroomStatus.ps1") -Destination $InstallDir -ErrorAction SilentlyContinue
Copy-Item -Force -Path (Join-Path $here "Apply-KioskNow.ps1") -Destination $InstallDir -ErrorAction SilentlyContinue
Copy-Item -Force -Path (Join-Path $here "Send-ClassroomScreenshot.ps1") -Destination $InstallDir -ErrorAction SilentlyContinue

$hostName = $ClassroomHost.Trim() -replace "^https?://"
$portal = "https://$hostName/gate/"
$config = [ordered]@{
    ClassroomHost  = $hostName
    GateUrl        = "https://$hostName/gate"
    PortalUrl      = $portal
    DeviceToken    = $DeviceToken
    AdminToken     = $AdminToken
    StudentAccount = $StudentAccount.ToLower()
    DeviceName     = $env:COMPUTERNAME
}
($config | ConvertTo-Json) | Set-Content -Path (Join-Path $InstallDir "config.json") -Encoding UTF8

$acl = Get-Acl (Join-Path $InstallDir "config.json")
$acl.SetAccessRuleProtection($true, $false)
$adminRule = New-Object System.Security.AccessControl.FileSystemAccessRule("BUILTIN\Administrators", "FullControl", "Allow")
$systemRule = New-Object System.Security.AccessControl.FileSystemAccessRule("NT AUTHORITY\SYSTEM", "FullControl", "Allow")
$acl.SetAccessRule($adminRule)
$acl.SetAccessRule($systemRule)
Set-Acl -Path (Join-Path $InstallDir "config.json") -AclObject $acl

$taskName = "Classroom Desk Sync"
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$InstallDir\Sync-Classroom.ps1`""
$tStart = New-ScheduledTaskTrigger -AtStartup
$tRepeat = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($tStart, $tRepeat) -Principal $principal -Settings $settings | Out-Null

Start-ScheduledTask -TaskName $taskName

if ($MeshAgentPath) {
    if (-not (Test-Path $MeshAgentPath)) { throw "Mesh agent not found: $MeshAgentPath" }
    Write-Host "Installing MeshCentral agent (visible Classroom Desk Agent)..."
    Start-Process -FilePath $MeshAgentPath -ArgumentList "-fullinstall" -Wait -Verb RunAs
}

Write-Host ""
Write-Host "Installed to $InstallDir"
Write-Host "Sync task: $taskName (every 1 minute as SYSTEM)"
Write-Host "Portal: $portal"
Write-Host "Admin:  https://$hostName/gate/admin/"
Write-Host ""
Write-Host "Next: in MeshCentral, create a device group, download the Windows agent, then re-run with -MeshAgentPath if you did not pass it this time."
Write-Host "Turn kiosk on from the admin page (phone or PC). Do not paste Microsoft passwords into chat."
