#Requires -RunAsAdministrator
# Download the Classroom Edge extension and restart student Edge.
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\ClassroomLib.ps1"
$config = Get-ClassroomConfig
$desired = Get-DesiredState -Config $config
if (Sync-EdgeExtension -Config $config -Desired $desired) {
    Write-Host "Extension updated to v$($desired.edge_extension.version)"
} else {
    Write-Host "Extension already at v$($desired.edge_extension.version)"
}
if ($desired.kiosk) {
    Set-EdgeKioskPolicies -Config $config -Desired $desired
    Restart-StudentEdge -Config $config
    Write-Host "Restarted student Edge with --load-extension"
} else {
    Set-EdgeStudentUrlPolicies -Config $config -Desired $desired
    Restart-StudentEdge -Config $config
    Write-Host "Restarted student Edge"
}
Write-Host "Done."
