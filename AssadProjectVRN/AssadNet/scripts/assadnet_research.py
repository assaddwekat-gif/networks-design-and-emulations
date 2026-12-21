#!/usr/bin/env python3
"""AssadNet research runner — Assad, 2026. Uses the existing V3 local API."""
import argparse
import csv
import json
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

BASE = 'http://127.0.0.1:8080'
MODES = ('static', 'floating', 'bgp')
FIELDS = ['mode', 'trial', 'utc', 'source', 'outcome', 'recovery_observed_ms',
          'observation_ms', 'probes', 'failed_probes', 'baseline_http_ms',
          'recovered_http_ms', 'restore_ok', 'note']
SUMMARY = ['mode', 'attempts', 'valid_trials', 'recovered', 'not_observed',
           'invalid_trials', 'median_recovery_ms_recovered_only',
           'median_baseline_http_ms_valid_only']

class API:
    def __init__(self):
        with urlopen(BASE + '/', timeout=10) as res:
            page = res.read().decode()
        match = re.search(r"\btoken\s*=\s*'([A-Za-z0-9_-]+)'", page)
        if not match:
            raise RuntimeError('Cannot find control token. Start AssadNet V3 with ./start.sh.')
        self.token = match.group(1)

    def call(self, path, mode, data=None):
        req = Request(BASE + path + '?mode=' + mode)
        if data is not None:
            req = Request(req.full_url, data=json.dumps(data).encode(), headers={
                'Content-Type':'application/json', 'X-AssadNet-Token':self.token})
        try:
            with urlopen(req, timeout=150) as res:
                return json.load(res)
        except HTTPError as e:
            body = e.read().decode(errors='replace')
            raise RuntimeError(f'HTTP {e.code}: {body}') from e


def primary_ready(mode, timeout=90):
    """Wait for a usable outbound primary path plus both link endpoints up."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        checks = [('nablus', '10.255.2.1', '10.255.1.1'),
                  ('ramallah', '10.255.1.1', '10.255.2.1')]
        all_ok = True
        for node, dest, source in checks:
            p = subprocess.run(['docker','exec',f'clab-assadnet-{mode}-{node}',
                                'ip','-j','route','get',dest,'from',source],
                               capture_output=True,text=True,timeout=8)
            try:
                routes = json.loads(p.stdout)
                if p.returncode or not routes or routes[0].get('dev') != 'eth1':
                    all_ok = False
            except (ValueError, TypeError, KeyError):
                all_ok = False
        if all_ok:
            return True
        time.sleep(2)
    return False


def valid(row):
    return (row.get('outcome') in ('recovered','not_observed_within_window')
            and str(row.get('restore_ok')).lower() == 'true')


def median(rows, key):
    values = [float(r[key]) for r in rows if r.get(key) not in ('',None)]
    return round(statistics.median(values), 2) if values else ''


def write_summary(folder, rows, modes):
    with (folder/'summary.csv').open('w',newline='') as f:
        writer = csv.DictWriter(f,fieldnames=SUMMARY)
        writer.writeheader()
        for mode in modes:
            attempts = [r for r in rows if r['mode']==mode]
            good = [r for r in attempts if valid(r)]
            recovered = [r for r in good if r['outcome']=='recovered']
            writer.writerow(dict(mode=mode,attempts=len(attempts),valid_trials=len(good),
                recovered=len(recovered),not_observed=len(good)-len(recovered),
                invalid_trials=len(attempts)-len(good),
                median_recovery_ms_recovered_only=median(recovered,'recovery_observed_ms'),
                median_baseline_http_ms_valid_only=median(good,'baseline_http_ms')))


def run_suite(api, folder, modes, trials, ready=primary_ready, pause=time.sleep):
    rows=[]
    folder.mkdir(parents=True,exist_ok=False)
    with (folder/'trials.csv').open('w',newline='') as f, (folder/'events.jsonl').open('w') as log:
        writer=csv.DictWriter(f,fieldnames=FIELDS)
        writer.writeheader(); f.flush()
        def record(row,detail):
            rows.append(row); writer.writerow({k:row.get(k,'') for k in FIELDS}); f.flush()
            log.write(json.dumps({'row':row,'detail':detail},ensure_ascii=False)+'\n'); log.flush()
            write_summary(folder,rows,modes)
        for mode in modes:
            print(f'\n[{mode.upper()}] Checking five routers...',flush=True)
            status=api.call('/api/status',mode)
            if len(status.get('nodes',{}))!=5 or not all(status['nodes'].values()):
                print(f'  SKIP: deploy topology/{mode}.clab.yml first.',flush=True)
                log.write(json.dumps({'mode':mode,'skipped':'routers not running'})+'\n'); log.flush(); continue
            if status.get('links') != ['up']*7:
                print('  SKIP: restore all seven links before testing.',flush=True)
                log.write(json.dumps({'mode':mode,'skipped':'links not all up'})+'\n'); log.flush(); continue
            start=api.call('/api/service',mode,{'action':'start'})
            if not start.get('ok'):
                print('  SKIP: '+start.get('output','service start failed'),flush=True)
                log.write(json.dumps({'mode':mode,'skipped':start})+'\n'); log.flush(); continue
            for trial in range(1,trials+1):
                row={'mode':mode,'trial':trial,'utc':datetime.now(timezone.utc).isoformat(),'source':'nablus'}
                print(f'  Trial {trial}/{trials}: waiting for primary route...',flush=True)
                if not ready(mode):
                    row.update(outcome='baseline_route_not_ready',note='Both directions must use eth1 before fault.')
                    record(row,row['note']); print('  STOP MODE: primary route not ready.',flush=True); break
                baseline=api.call('/api/service',mode,{'action':'test','source':'nablus'})
                if not baseline.get('ok'):
                    row.update(outcome='baseline_http_failed',note=baseline.get('output',''))
                    record(row,baseline); print('  STOP MODE: HTTP baseline failed.',flush=True); break
                print('  Running HTTP fault and recovery experiment...',flush=True)
                try:
                    result=api.call('/api/service',mode,{'action':'benchmark','source':'nablus'})
                except Exception as e:
                    row.update(outcome='api_error',note=str(e)); record(row,str(e))
                    raise RuntimeError('Benchmark request failed. Check dashboard and restore primary link after any running experiment finishes.') from e
                measured=result.get('result')
                if not isinstance(measured,dict):
                    row.update(outcome='benchmark_rejected',note=result.get('output',''))
                    record(row,result); print('  STOP MODE: benchmark rejected.',flush=True); break
                row.update({k:measured[k] for k in FIELDS if k in measured and k not in ('mode','trial')})
                record(row,result)
                print(f"  {row.get('outcome')} | recovery: {row.get('recovery_observed_ms') or 'not measured'} ms | restored: {row.get('restore_ok')}",flush=True)
                if str(row.get('restore_ok')).lower()!='true':
                    raise RuntimeError('Link restoration failed. Stop and restore the primary link manually.')
                if not valid(row):
                    print('  STOP MODE: invalid experiment.',flush=True); break
                pause(2)
    write_summary(folder,rows,modes)
    return rows


def main():
    parser=argparse.ArgumentParser(description='AssadNet — repeatable HTTP research experiments')
    parser.add_argument('--mode',choices=['all',*MODES],default='all')
    parser.add_argument('--trials',type=int,default=5)
    args=parser.parse_args()
    if not 1<=args.trials<=30: parser.error('--trials must be 1–30')
    modes=MODES if args.mode=='all' else (args.mode,)
    root=Path(__file__).resolve().parent.parent
    folder=root/'results'/('research-'+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f'))
    print('ASSADNET | RESEARCH ENGINE\nDesigned & Developed by Assad — 2026\nDo not use dashboard control buttons during this run.',flush=True)
    try:
        rows=run_suite(API(),folder,modes,args.trials)
        print(f'\nResults: {folder}\nValid trials: {sum(map(valid,rows))}/{len(rows)}')
        if not rows or not all(sum(1 for r in rows if r['mode']==m and valid(r))==args.trials for m in modes):
            print('Incomplete experiment set. See events.jsonl and correct any skipped or failed mode.')
            return 2
    except (Exception, KeyboardInterrupt) as e:
        print(f'\nSTOP: {e}\nPartial files (if created): {folder}',file=sys.stderr)
        print('Check dashboard and restore primary link if needed after any running request finishes.',file=sys.stderr)
        return 1
    return 0

if __name__=='__main__':
    sys.exit(main())
