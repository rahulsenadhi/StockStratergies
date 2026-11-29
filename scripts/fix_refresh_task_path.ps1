# Repairs the action of the "NSE Strategy Hub Daily Refresh" task.
# The folder name contains spaces; an unquoted path made Windows run
# "C:\...\Stocks\Nifty" with the rest as arguments (0x80070002, file not found).
# Settings and triggers are left as they are.

$ErrorActionPreference = 'Stop'
$taskName = 'NSE Strategy Hub Daily Refresh'
$projectDir = Split-Path -Parent $PSScriptRoot
$batPath = Join-Path $projectDir 'refresh_data.bat'

if (-not (Test-Path -LiteralPath $batPath)) {
    throw "refresh_data.bat not found at $batPath"
}

$action = New-ScheduledTaskAction -Execute ('"' + $batPath + '"') -WorkingDirectory $projectDir
Set-ScheduledTask -TaskName $taskName -Action $action | Out-Null

$task = Get-ScheduledTask -TaskName $taskName
$task.Actions | Format-List Execute, Arguments, WorkingDirectory
