$ErrorActionPreference='Stop'
(Get-Process -Id $PID).PriorityClass='AboveNormal'
$principal=(Get-ScheduledTask -TaskName 'Strata-Task020-API').Principal
$settings=New-ScheduledTaskSettingsSet -Priority 2 -ExecutionTimeLimit (New-TimeSpan -Minutes 100)
$root=Split-Path $PSScriptRoot
Get-ScheduledTask -TaskName 'Strata-*' | Sort-Object TaskName | ForEach-Object {
    $i=$_ | Get-ScheduledTaskInfo
    '{0} state={1} next=[{2}] priority={3}' -f $_.TaskName,$_.State,$i.NextRunTime,$_.Settings.Priority
} | Set-Content -LiteralPath (Join-Path $root 'tasks-before-arming.txt') -Encoding UTF8
$actions=@{'Strata-STACK5-PIPE'='run_routekl.ps1'; 'Strata-STACK5-WDOG'='wdog_routekl.ps1'}
foreach($name in ($actions.Keys | Sort-Object)){
    $old=Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if($old -and $old.State -eq 'Running'){ throw "$name already running" }
    $file=Join-Path $PSScriptRoot $actions[$name]
    $action=New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "'+$file+'"')
    Register-ScheduledTask -TaskName $name -Action $action -Settings $settings -Principal $principal -Force | Out-Null
    $task=Get-ScheduledTask -TaskName $name
    $info=$task | Get-ScheduledTaskInfo
    if(@($task.Triggers | Where-Object { $_ }).Count -or $info.NextRunTime -or $task.Settings.Priority -ne 2 -or $task.Principal.UserId -ne $principal.UserId -or $task.Principal.LogonType -ne $principal.LogonType -or $task.Principal.RunLevel -ne $principal.RunLevel){ throw "Unexpected settings for $name" }
    "$name state=$($task.State) triggers=0 priority=$($task.Settings.Priority) principal=$($task.Principal.UserId)/$($task.Principal.LogonType)/$($task.Principal.RunLevel)"
}
