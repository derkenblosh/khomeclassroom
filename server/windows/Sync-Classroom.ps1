#Requires -RunAsAdministrator
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\ClassroomLib.ps1"
try {
    Sync-ClassroomOnce
} catch {
    Write-ClassroomLog "SYNC ERROR: $_"
    throw
}
