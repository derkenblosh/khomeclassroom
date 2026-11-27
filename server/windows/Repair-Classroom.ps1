#Requires -RunAsAdministrator
# Refresh device and admin tokens from the classroom server using config.json.
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$p = "$env:ProgramFiles\Classroom\config.json"
if (-not (Test-Path $p)) { throw "Classroom is not installed at $p" }
$j = Get-Content $p -Raw | ConvertFrom-Json
if (-not $j.AdminToken) { throw "config.json has no AdminToken" }
$token = ([string]$j.AdminToken).Trim()
$headers = @{ Authorization = ("Bearer " + $token) }
try {
    $fix = Invoke-RestMethod -Uri "https://khomeclassroom.duckdns.org/gate/api/v1/repair" -Headers $headers -TimeoutSec 20
} catch {
    Write-Host "The AdminToken saved on this PC was rejected."
    Write-Host "On THIS PC open https://khomeclassroom.duckdns.org/gate/admin/"
    Write-Host "Paste the admin token from docker-svr file admin_token, click Use token,"
    Write-Host "then click Download PC repair script and run that file elevated."
    throw
}
$j.DeviceToken = $fix.device_token
if ($fix.admin_token) { $j.AdminToken = $fix.admin_token }
$j.StudentAccount = $fix.student_account
$j.ClassroomHost = $fix.classroom_host
$j.PortalUrl = $fix.portal_url
$j.GateUrl = ("https://{0}/gate" -f $fix.classroom_host)
$j | ConvertTo-Json | Set-Content $p -Encoding UTF8
Remove-Item "$env:ProgramFiles\Classroom\state.json" -ErrorAction SilentlyContinue
Write-Host "Updated device token and student account to $($j.StudentAccount)"
