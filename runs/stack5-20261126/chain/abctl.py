import argparse, copy, datetime, json, os, psutil, re, sys, traceback
from pathlib import Path

BEST = r'C:\Users\User\Strata-Adrian-control\runs\both-deploy-20261126\exe\strata.exe'
SHA = 'F076A69645C00CE20F81240371365F6F4EE8A35963B11996F80DA33C35F031CB'
CONFIG = 'C:\\Users\\User\\Strata-Adrian\\runs\\iq3-campaign-020\\server-task020-8080-v0142-s2k-mt1.json'
CONFIG_SHA = '5EC59F2CC7693CC10F3F35BDBD9E703DCB80EC5E75A7FD2CF669A6FFF4D9FD2F'
PY = r'C:\Users\User\Strata\archive\legacy\20261009\Strata-lm-run-2026-09-28\.venv\Scripts\python.exe'
SERVE = r'C:\Users\User\Strata-Adrian\runs\iq3-campaign-020\upstream-v0142'

def plan(arms, rounds, root):
    result=[]
    for rnd in range(1, rounds+1):
        offset = (rnd - 1) % len(arms)
        order = arms[offset:] + arms[:offset]
        for arm in order:
            i=len(result)+1
            d=root/'out'/('block-%02d-%s-r%d' % (i,arm['name'],rnd))
            result.append({'index':i,'round':rnd,'arm':arm['name'],'dir':str(d),
                'exe':arm.get('exe',BEST),'sha':arm.get('sha',SHA),
                'command':[PY,'-u','-m','serve.server','--engine','strata','--config',str(d/'config.json'),'--host','127.0.0.1','--port','8081'],
                'cwd':SERVE,'extra_env':arm.get('env',{}),'extra_args':arm.get('args',{}),'gate_slots':arm.get('gate_slots',False)})
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--arms-file',required=True,type=Path);p.add_argument('--rounds',type=int,required=True);p.add_argument('--mode', choices=['serve','generate'], default='serve');p.add_argument('--dry-run',action='store_true');p.add_argument('--deadline-iso',help='absolute ISO local datetime: no new block starts after it');p.add_argument('--limits-file',type=Path,help='limits.json re-read before every block; stop_now=true stops the phase');a=p.parse_args()
    cfg=json.loads(a.arms_file.read_text(encoding='utf-8-sig'));arms=cfg['arms'];assert arms and a.rounds>0
    assert len({x['name'] for x in arms})==len(arms)
    assert all(('exe' in x)==('sha' in x) and ('sha' not in x or x['sha']) for x in arms)
    diagnostics=cfg.get('diagnostics', [])
    blocks=plan(arms,a.rounds,a.root)
    if diagnostics:
        tail=plan(diagnostics,1,a.root)
        for block in tail:
            index=len(blocks)+1
            path=a.root/'out'/('block-%02d-%s-r%d' % (index,block['arm'],a.rounds+1))
            block.update(index=index,round=a.rounds+1,dir=str(path))
            block['command'][block['command'].index('--config')+1]=str(path/'config.json')
            blocks.append(block)
        arms=arms+diagnostics
    if a.dry_run:
        for b in blocks:
            if a.mode == 'generate':
                b['command'] = [b['exe']]
                b['cwd'] = str(Path(b['exe']).parent)
        print(json.dumps({'mode':a.mode,'blocks':blocks,'total':len(blocks)},indent=2));return
    assert a.mode == 'serve', 'Generate stages are executed by controller_routekl'
    sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'base-copy'))
    import base as c
    rp,ns=c.rp,c.ns
    # The historical base.py carries an older campaign identity.  Keep the
    # overnight controller tied to the current-best/config verified by gate.ps1.
    ns.EXE_C=Path(BEST);ns.EXE_C_SHA=SHA;ns.CONFIG=Path(CONFIG);ns.CONFIG_SHA=CONFIG_SHA
    def current_identity():
        assert ns.sha(ns.EXE_C)==ns.EXE_C_SHA and ns.sha(ns.CONFIG)==ns.CONFIG_SHA
    c.identity=current_identity
    c.R=a.root;rp.make_body=c.make_body;ns.log.path=a.root/'controller.log'
    assert os.environ['COMPUTERNAME']=='DESKTOP-LKMLUPC'
    c.identity();assert not ns.api_pids() and not ns.engines()
    assert not (a.root/'progress.json').exists()
    (a.root/'out').mkdir(parents=True)
    specs={x['name']:x for x in arms}
    def capacity(arm,spec,facts):
        errors=[]
        if not arm.startswith('C'):return True,'recorded only: slots=%s ram=%s locked=%s'%(facts.get('slots'),facts.get('ram_budget_gib'),facts.get('locked_mib')),False
        if specs[arm].get('gate_slots',False) and str(facts.get('slots')) != '2462':errors.append('slots')
        if str(facts.get('ram_budget_gib'))!='20.00':errors.append('RAM budget')
        if str(facts.get('locked_mib'))!='20479':errors.append('locked MiB')
        return not errors, ', '.join(errors), specs[arm].get('gate_slots',False)
    rp.capacity_ok=capacity
    current={'dir':None}
    if 'request_set' in cfg:
        requests=json.loads(Path(cfg['request_set']).read_text(encoding='utf-8-sig'))
        points=[k for k in requests if not k.startswith('_')]
        warmup=cfg.get('warmup', False)
        rp.POINTS=(['warm-'+k for k in points] if warmup else [])+points
        built={}
        def request_body(point,maximum):
            actual=point.removeprefix('warm-')
            prefix='warm-' if point!=actual else ''
            spec=copy.deepcopy(requests[actual]);chain=spec.pop('_chain',None);spec.pop('_max_tokens',None)
            if chain:
                prev=built[prefix+chain['prev']]
                answer=json.loads((Path(current['dir'])/('resp-'+prefix+chain['prev']+'.json')).read_text(encoding='utf-8'))['choices'][0]['message'].get('content') or ''
                spec['messages']=copy.deepcopy(prev['messages'])+[{'role':'assistant','content':answer},{'role':'user','content':chain['followup']}]
            spec.update(cfg.get('sampling',{}));spec['max_tokens']=maxper.get(actual,512);built[point]=spec;return copy.deepcopy(spec)
        rp.make_body=request_body
    maxper={k:v['_max_tokens'] for k,v in requests.items() if isinstance(v.get('_max_tokens'),int)} if 'request_set' in cfg else {}
    results=[]
    try:
        stop_at=datetime.datetime.fromisoformat(a.deadline_iso) if a.deadline_iso else None
        def limits_note(text):
            with (a.root/'limits.log').open('a',encoding='utf-8') as fh:
                fh.write('%s %s\n'%(datetime.datetime.now().isoformat(timespec='seconds'),text))
        def stop_now():
            # limits.json is the live control surface: re-read before every block start.
            # Unreadable file -> treat as "no stop" and log it (mirrors the controller keeping last good values).
            if not a.limits_file:return False
            try:
                raw=json.loads(a.limits_file.read_text(encoding='utf-8-sig'))
                if not isinstance(raw,dict):raise ValueError('not a JSON object')
                return bool(raw.get('stop_now'))
            except BaseException as exc:
                limits_note('LIMITS_KEEP reason=%s tag=abctl'%repr(exc)[:200]);return False
        status='DONE'
        def gate_info(exc,meta=None):
            # name/pid/parent pid/command line of the processes seen when the block failed (PROCESS_GATE or any error)
            raw=None
            for arg in getattr(exc,'args',()):
                if isinstance(arg,list) and arg and isinstance(arg[0],dict) and 'pid' in arg[0]:raw=arg;break
            if raw is None and isinstance(meta,dict):
                for key in ('processes','gate_processes'):
                    if isinstance(meta.get(key),list) and meta[key]:raw=meta[key];break
            if raw is None:
                try:raw=ns.processes()
                except BaseException:raw=[]
            out=[]
            for p in raw or []:
                if not isinstance(p,dict):p={'cmdline':str(p)}
                pid=p.get('pid')
                row=dict(name=p.get('name'),pid=pid,cmdline=p.get('cmdline'))
                try:row['ppid']=psutil.Process(pid).ppid()
                except BaseException:row['ppid']=None
                out.append(row)
            return out
        def do_block(b,retry_of=None):
            nonlocal status
            holder={}
            if stop_at and datetime.datetime.now()>=stop_at:
                status='DEADLINE';limits_note('STOP reason=DEADLINE deadline=%s block=%d'%(a.deadline_iso,b['index']));return False
            if stop_now():
                status='STOP_NOW';limits_note('STOP reason=STOP_NOW block=%d'%b['index']);return False
            try:
                current['dir']=b['dir']
                c.gate('block-%02d'%b['index']);assert not ns.api_pids() and not ns.engines()
                av=psutil.virtual_memory().available/2**20
                assert av>=2560.0,'RAM_FLOOR at block start: available %.1f MiB < 2560 MiB (engine not loaded yet)'%av
                x=specs[b['arm']];env={'STRATA_NATIVE_PIPE':'1'};env.update(x.get('env',{}))
                spec=dict(exe=b['exe'],sha=b['sha'],serve_dir=SERVE,env=env,args=x.get('args',{}),strict_capacity=x.get('gate_slots',False),split=False)
                meta,rows=rp.run_block(a.root/'out',b['index'],b['round'],b['arm'],spec,maxper.get('w00',512))
                holder['meta']=meta
                if meta['status']!='OK':raise RuntimeError('BLOCK_META_NOT_OK '+str(meta))
                assert len(rows) == len(points) == 10
                d=Path(b['dir']);n=sum(r['windows'] for r in rows)
                cnt=[l.strip() for l in (d/'engine.log').read_text(encoding='utf-8',errors='replace').splitlines() if 'STRATA_CNT' in l] if (d/'engine.log').exists() else []
                (d/'counters.json').write_text(json.dumps({'arm':b['arm'],'round':b['round'],'lines':cnt},indent=2),encoding='utf-8')
                if cfg.get('capture_startup'):
                    engine=(d/'engine.log').read_text(encoding='utf-8',errors='replace').splitlines()
                    startup_hcq8={
                        'tail_skip_env': x.get('env',{}).get('STRATA_ROUTE_TAIL_SKIP'),
                        'tail_skip_startup': next((line for line in engine if re.search(r'STRATA_ROUTE_TAIL_SKIP=\d+ is ON',line)),None),
                        'deferral_startup': next(line for line in engine if 'expert deferral ON:' in line),
                        'deferrable_entries': next((line for line in reversed(engine) if 'CPU entries deferrable with' in line),None)}
                    (d/'tail-deferral.json').write_text(json.dumps(startup_hcq8,indent=2),encoding='utf-8')
                    print('TAIL_DEFERRAL',b['arm'],json.dumps(startup_hcq8),flush=True)
                for row in rows:
                    response=json.loads((d/('resp-'+row['pid']+'.json')).read_text(encoding='utf-8'))
                    usage = response['usage']
                    choice = response['choices'][0]
                    details = usage.get('completion_tokens_details') or {}
                    row.update(
                        output_text=choice['message'],
                        finish_reason=choice['finish_reason'],
                        reasoning_tokens=details.get('reasoning_tokens', usage.get('reasoning_tokens')),
                    )
                results.append(dict(index=b['index'],round=b['round'],arm=b['arm'],status='OK',path=str(d),rate=c.rate(rows),tokens=sum(r['m_out_tokens'] for r in rows),windows=n,tok_per_window=sum(r['m_out_tokens'] for r in rows)/n,slots=meta['startup']['slots'],startup=meta['startup'],segments={k:sum(r[k]*r['windows'] for r in rows)/n for k in ('gpu_wait_ms','cpu_ms','draft_ms','ms_window')},rows=rows))
            except BaseException as exc:
                # a failed block is recorded as ERROR and the run continues with the next block
                holder['gp']=gate_info(exc,holder.get('meta'))
                results.append(dict(index=b['index'],round=b['round'],arm=b['arm'],status='ERROR',path=str(b['dir']),reason=repr(exc)[:600]))
                with (a.root/'block-errors.log').open('a',encoding='utf-8') as fh:
                    fh.write('==== block-%02d %s r%d retry_of=%s %s ====\n%s\n'%(b['index'],b['arm'],b['round'],retry_of,repr(exc)[:600],traceback.format_exc()))
                    fh.write('GATE_PROCESSES %s\n'%json.dumps(holder['gp'],ensure_ascii=False)[:2000])
                status='PARTIAL'
            if retry_of is not None:results[-1]['retry_of']=retry_of
            if holder.get('gp'):results[-1]['gate_processes']=holder['gp']
            (a.root/'blocks.json').write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding='utf-8')
            (a.root/'progress.json').write_text(json.dumps({'completed':len(results),'total':len(blocks),'status':'RUNNING'}),encoding='utf-8')
            return True
        for b in blocks:
            if not do_block(b):break
    except BaseException:
        status='FAILED';(a.root/'error.txt').write_text(traceback.format_exc(),encoding='utf-8');raise
    finally:
        (a.root/'progress.json').write_text(json.dumps({'completed':len(results),'total':len(blocks),'status':status}),encoding='utf-8')
if __name__=='__main__':main()
