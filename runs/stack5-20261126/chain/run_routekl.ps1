$ErrorActionPreference='Stop'
(Get-Process -Id $PID).PriorityClass='AboveNormal'
$root=Split-Path $PSScriptRoot
$py='C:\Users\User\Strata\archive\legacy\20261009\Strata-lm-run-2026-09-28\.venv\Scripts\python.exe'
Start-Process -FilePath $py -ArgumentList ('-u "'+(Join-Path $PSScriptRoot 'controller_stack5.py')+'"') -WindowStyle Hidden -Wait -PassThru -WorkingDirectory $root -RedirectStandardOutput (Join-Path $root 'chain.stdout.log') -RedirectStandardError (Join-Path $root 'chain.stderr.log') | ForEach-Object { exit $_.ExitCode }
