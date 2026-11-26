$ErrorActionPreference='Continue'
$root='C:\Users\User\Strata-Adrian-control\runs\stack5-20261126'
$main='Strata-STACK5-PIPE'; $wdog='Strata-STACK5-WDOG'; $api='Strata-Task020-API'
$base='http://100.126.147.41:8080'
$marker='stack5-20261126'
$grace_min=0.0; $own_cap_h=100.0/60; $poll_s=15; $ErrorActionPreference='Stop'
$liveCfg='C:/Users/User/Strata-Adrian/runs/iq3-campaign-020/server-task020-8080-v0142-s2k-mt1.json'
function loaded(){ try { $h=Invoke-RestMethod -Uri ($base + '/health') -TimeoutSec 20; $liveExe='C:\Users\User\Strata-Adrian-control\runs\both-deploy-20261126\exe\strata.exe'; $p=@(Get-CimInstance Win32_Process -Filter "Name='strata.exe'" | Where-Object { $_.ExecutablePath -eq $liveExe }); return ($h.loaded -and $p.Count -eq 1 -and (Get-FileHash -LiteralPath $liveCfg -Algorithm SHA256).Hash -eq '5EC59F2CC7693CC10F3F35BDBD9E703DCB80EC5E75A7FD2CF669A6FFF4D9FD2F' -and (Get-FileHash -LiteralPath $liveExe -Algorithm SHA256).Hash -eq 'F076A69645C00CE20F81240371365F6F4EE8A35963B11996F80DA33C35F031CB') } catch { return $false } }
function disableboth(){ foreach($t in $main,$wdog){ try { Disable-ScheduledTask -TaskName $t | Out-Null } catch { } } }
function emit($obj){ $line=$obj | ConvertTo-Json -Depth 6 -Compress; Set-Content -LiteralPath (Join-Path $root 'wdog-report.json') -Value $line -Encoding UTF8; Add-Content -LiteralPath (Join-Path $root 'wdog-history.jsonl') -Value $line -Encoding UTF8; Write-Output $line }
$limitsNote=$null

function hardMinutes(){
  $limits=Get-Content -LiteralPath (Join-Path $root 'chain\limits.json') -Raw -Encoding UTF8 | ConvertFrom-Json
  return [double]$limits.watchdog_minutes
}
function chainStart(){
  # chain start = state.json.started (ISO string written by the controller) else chain_started.txt else null
  foreach($f in 'state.json','chain_started.txt'){
    $q=Join-Path $root $f
    if(-not (Test-Path -LiteralPath $q)){ continue }
    try {
      if($f -eq 'state.json'){
        $j=Get-Content -LiteralPath $q -Raw -Encoding UTF8 | ConvertFrom-Json
        $s=$j.started
        if($s -is [string]){ $d=[DateTime]::Parse($s); if($d){ return $d } }
        elseif($s){ $d=[DateTimeOffset]::FromUnixTimeSeconds([int64]$s).LocalDateTime; if($d){ return $d } }
      } else {
        $txt=(Get-Content -LiteralPath $q -Raw -Encoding UTF8)
        if($txt -match '(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})'){ $d=[DateTime]::Parse($matches[1]); if($d){ return $d } }
      }
    } catch { }
  }
  return $null
}
function killTree($onepid){
  # taskkill /T /F ends the process and its whole tree (the runner is a child of the controller).
  try { return (& taskkill /T /F /PID $onepid 2>&1 | Out-String).Trim() } catch { return $_.Exception.Message }
}

$ownEnd=(Get-Date).AddHours($own_cap_h)
while($true){
    $now=Get-Date
  (Get-Process -Id $PID).PriorityClass='AboveNormal'
  $hm=hardMinutes
  $start=chainStart
  $hardAt=if($start){ $start.AddMinutes($hm + $grace_min) } else { $ownEnd }
  $done=Test-Path -LiteralPath (Join-Path $root 'chain_done.txt')
  $startedFile=Test-Path -LiteralPath (Join-Path $root 'chain_started.txt')
  $mt=Get-ScheduledTask -TaskName $main -ErrorAction SilentlyContinue
  $state=if($mt){ $mt.State } else { 'MISSING' }
  $procs=@(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
  $ctl=@($procs | Where-Object { $_.CommandLine -like ('*' + $marker + '*controller_stack5.py*') })
  $runner=@($procs | Where-Object { $_.CommandLine -like ('*' + $marker + '*abctl.py*') })
  $eng=@($procs | Where-Object { $_.Name -eq 'strata.exe' })
  $cs=if($start){ $start.ToString('s') } else { 'UNKNOWN' }
  $el=if($start){ [Math]::Round(($now - $start).TotalMinutes,1) } else { 'UNKNOWN' }
  $rep=[ordered]@{ ts=$now.ToString('s'); main_state=$state; started=[int]$startedFile; done=[int]$done;
    hard_minutes=$hm; chain_started=$cs; elapsed_min=$el;
    hard_deadline=$hardAt.ToString('s'); own_deadline=$ownEnd.ToString('s');
    limits_note=$limitsNote; health_loaded=(loaded);
    controller_pids=(@($ctl) | ForEach-Object { $_.ProcessId });
    runner_pids=(@($runner) | ForEach-Object { $_.ProcessId });
    engine_pids=(@($eng) | ForEach-Object { $_.ProcessId }) }
  $stop=$false
  if($done){ $rep.action='noop_chain_done'; disableboth; $stop=$true }
  elseif(($now -ge $hardAt) -or ($now -ge $ownEnd)){
    # Past the hard budget (limits.json hard_minutes from the chain start, plus grace) the chain is not
    # allowed to keep adding work: the watchdog ends it (task + processes + their trees) and restores.
    $rep.action='HARD_STOP_RESTORE'
    try { $rep.stop_main_task=(Stop-ScheduledTask -TaskName $main -ErrorAction Stop | ConvertTo-Json -Compress) } catch { $rep.stop_main_task=$_.Exception.Message }
    $hits=@(@($ctl) + @($runner))
    $hits += @($procs | Where-Object { ($_.Name -eq 'strata.exe') -and ($_.CommandLine -like ('*' + $marker + '*')) })
    $killed=@()
    foreach($q in $hits){
      if(-not $q){ continue }
      if($q.CommandLine -like '*wdog_routekl.ps1*'){ continue }
      if($q.ProcessId -eq $PID){ continue }
      if((@($killed) | ForEach-Object { $_.pid }) -contains $q.ProcessId){ continue }
      $killed += [ordered]@{ pid=$q.ProcessId; name=$q.Name; kill=(killTree $q.ProcessId) }
    }
    $rep.killed=$killed
    if(-not $startedFile){ $rep.note='chain_never_started_no_restore' }
    else {
      $rep.start_output=(& schtasks.exe /Run /TN $api 2>&1 | Out-String).Trim()
      $rep.start_rc=$LASTEXITCODE
      $rep.first_check=(loaded)
      Start-Sleep -Seconds 120
      $rep.restored=(loaded); $rep.waited_s=120
    }
    if($rep.restored){
      Set-Content -LiteralPath (Join-Path $root 'chain_done.txt') -Value 'CHAIN_DONE' -Encoding ASCII
      disableboth
    }
    $stop=$true
  }
  elseif(($state -eq 'Running') -or $ctl.Count -gt 0 -or $runner.Count -gt 0){ $rep.action='noop' }
  elseif($eng.Count -gt 0){ $rep.action='noop_engine_present_do_not_touch' }
  else {
    $rep.action='restore_api'
    if(-not $startedFile){ $rep.note='chain_never_started_no_restore' }
    else {
      $rep.start_output=(& schtasks.exe /Run /TN $api 2>&1 | Out-String).Trim()
      $rep.start_rc=$LASTEXITCODE
      $rep.first_check=(loaded)
      Start-Sleep -Seconds 120
      $rep.restored=(loaded); $rep.waited_s=120
    }
    if($rep.restored){
      Set-Content -LiteralPath (Join-Path $root 'chain_done.txt') -Value 'CHAIN_DONE' -Encoding ASCII
      disableboth
      $stop=$true
    }
  }
  emit $rep
  if($stop){ break }
  Start-Sleep -Seconds $poll_s
}
Write-Output 'WDOG_END'

