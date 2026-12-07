<#
  Runs Bumperline automatically when Windows starts (no console window) and opens
  Windows Firewall so your other devices can reach it. Run from an *administrator* PowerShell in the folder:
      powershell -ExecutionPolicy Bypass -File scripts\install-windows-startup.ps1
  Options:
      -Check        show what's running and how the firewall is set up, change nothing
      -Uninstall    remove the startup task and the firewall rules
      -AnyAddress   also accept connections from outside your local network (e.g. a VPN like Tailscale)
      -Port 8420    a different port
      -Pause        wait for Enter at the end (used when Bumperline's control panel runs it in its own window)
#>
param([int]$Port = 8420, [switch]$Uninstall, [switch]$Check, [switch]$AnyAddress, [switch]$Pause)
$ErrorActionPreference = "Stop"
function Done([int]$Code = 0) { if ($Pause) { Write-Host ""; Read-Host "Press Enter to close this window" | Out-Null }; exit $Code }
trap { Write-Host ""; Write-Host "Something went wrong: $_" -ForegroundColor Red; Done 1 }

$Name = "Bumperline"
$OldNames = @("Barnes TV Broadcast", "Jellyfin Broadcast")   # the startup task's name in earlier versions
$Root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "firewall-common.ps1")

if ($Check) { Show-BumperlineStatus $Root $Port $Name; Done }

if ($Uninstall) {
    foreach ($t in @($Name) + $OldNames) { Unregister-ScheduledTask -TaskName $t -Confirm:$false -ErrorAction SilentlyContinue }
    foreach ($n in @($Name) + $OldNames) {
        foreach ($r in @($n, "$n (Chromecast discovery)", "$n (Python)")) { Remove-NetFirewallRule -DisplayName $r -ErrorAction SilentlyContinue }
    }
    Write-Host "Removed the startup task and firewall rules."
    Done
}

$Py = Join-Path $Root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $Py)) {
    Write-Host "Setting up Python environment first..."
    $launcher = if (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { "python" }
    & $launcher -m venv (Join-Path $Root ".venv")
    & (Join-Path $Root ".venv\Scripts\python.exe") -m pip install -q -r (Join-Path $Root "requirements.txt")
}

# stop a running copy, then bring the Python packages up to date (the startup task doesn't do this itself)
foreach ($t in @($Name) + $OldNames) { Stop-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2
Write-Host "Installing / updating Python packages..."
& (Join-Path $Root ".venv\Scripts\python.exe") -m pip install --disable-pip-version-check -q -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) {
    Write-Host "Some packages couldn't be installed together; trying them one at a time..." -ForegroundColor Yellow
    foreach ($pkg in (Get-Content (Join-Path $Root "requirements.txt") | Where-Object { $_.Trim() -and -not $_.Trim().StartsWith("#") })) {
        & (Join-Path $Root ".venv\Scripts\python.exe") -m pip install --disable-pip-version-check -q $pkg.Trim()
        if ($LASTEXITCODE -ne 0) { Write-Host "  couldn't install $pkg (the app runs without it)" -ForegroundColor Yellow }
    }
}

foreach ($o in $OldNames) { Unregister-ScheduledTask -TaskName $o -Confirm:$false -ErrorAction SilentlyContinue }
$action = New-ScheduledTaskAction -Execute $Py -Argument "`"$Root\broadcast.py`" --port $Port" -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null

Set-BumperlineFirewall $Root $Port ([bool]$AnyAddress)

Start-ScheduledTask -TaskName $Name
Start-Sleep -Seconds 4
Write-Host ""
Show-BumperlineStatus $Root $Port $Name
Write-Host ""
Write-Host "Installed. Bumperline starts with Windows (before anyone signs in)."
Write-Host "Only one copy can use port ${Port}: an open Bumperline control panel hands over to this one by itself."
Write-Host "Note: it runs as the SYSTEM account. For network shares use \\server\share paths (with the share's user name and"
Write-Host "password in Settings -> Folders), not mapped drive letters."
Done
