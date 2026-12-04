# Installs the "OnlyFlow keep-alive" task: every 3 minutes (and 1 minute after you log in) Windows runs
# scripts\keepalive.pyw, which starts OnlyFlow again only if it is not running. It does nothing when OnlyFlow runs
# and respects "Quit OnlyFlow" from the tray until the next start.
# Remove it with:  Unregister-ScheduledTask -TaskName "OnlyFlow keep-alive" -Confirm:$false
$app = Split-Path $PSScriptRoot -Parent
$py = Join-Path $app ".venv\Scripts\pythonw.exe"
$script = Join-Path $app "scripts\keepalive.pyw"
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $py -Argument "`"$script`"" -WorkingDirectory $app
$atLogon = New-ScheduledTaskTrigger -AtLogOn -User $user
$atLogon.Delay = "PT1M"
$every = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 3)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "OnlyFlow keep-alive" -Action $action -Trigger @($atLogon, $every) -Settings $settings `
    -Principal $principal -Description "Starts OnlyFlow again if it is not running (does nothing when it is)." -Force |
    Select-Object TaskName, State
