#Requires -RunAsAdministrator
# Copy latest scripts from Program Files if present, then sync kiosk immediately.
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$here = if (Test-Path "$env:ProgramFiles\Classroom\ClassroomLib.ps1") { "$env:ProgramFiles\Classroom" } else { $PSScriptRoot }
. "$here\ClassroomLib.ps1"
Sync-ClassroomOnce
Write-Host "Sync finished. If Kaleb is on a black screen, this starts Edge there. Sign out/in only if it is still black. See $here\classroom.log"
