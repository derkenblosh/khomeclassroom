#Requires -RunAsAdministrator
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\ClassroomLib.ps1"

$config = Get-ClassroomConfig
if (-not $config.AdminToken) {
    throw "config.json has no AdminToken. Turn kiosk off from https://$($config.ClassroomHost)/gate/admin/ or add AdminToken."
}
$headers = @{
    Authorization = "Bearer $($config.AdminToken)"
    "Content-Type" = "application/json"
}
Invoke-RestMethod -Method POST -Uri "$($config.GateUrl.TrimEnd('/'))/api/v1/kiosk" -Headers $headers -Body (@{ kiosk = $false } | ConvertTo-Json) -TimeoutSec 20 | Out-Null
Sync-ClassroomOnce
Write-Host "Kiosk requested OFF for $($config.StudentAccount)."
