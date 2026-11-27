#Requires -RunAsAdministrator
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$dir = "$env:ProgramFiles\Classroom"
if (-not (Test-Path $dir)) { throw "Classroom is not installed at $dir" }
$base = "https://khomeclassroom.duckdns.org/gate/install"
$files = @(
    "ClassroomLib.ps1",
    "Sync-Classroom.ps1",
    "Enable-Kiosk.ps1",
    "Disable-Kiosk.ps1",
    "Fix-KioskAccount.ps1",
    "Get-ClassroomStatus.ps1",
    "Apply-KioskNow.ps1",
    "Install-ClassroomExtension.ps1",
    "Send-ClassroomScreenshot.ps1"
)
foreach ($f in $files) {
    Invoke-WebRequest -Uri "$base/$f" -OutFile (Join-Path $dir $f) -UseBasicParsing
    Write-Host "updated $f"
}
Write-Host "Scripts updated in $dir"
