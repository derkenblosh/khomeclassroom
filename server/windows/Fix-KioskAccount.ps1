#Requires -RunAsAdministrator
# Point Assigned Access at kaleb.daniel.koenig@outlook.com, then re-sync kiosk.
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$p = "$env:ProgramFiles\Classroom\config.json"
if (-not (Test-Path $p)) { throw "Classroom is not installed at $p" }

$j = Get-Content $p -Raw | ConvertFrom-Json
$j.StudentAccount = "kaleb.daniel.koenig@outlook.com"
$j | ConvertTo-Json | Set-Content $p -Encoding UTF8
Remove-Item "$env:ProgramFiles\Classroom\state.json" -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName "Classroom Desk Sync"

Write-Host "StudentAccount is now kaleb.daniel.koenig@outlook.com"
Write-Host "Wait about a minute, then sign Kaleb OUT and back IN (not lock)."
