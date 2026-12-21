#!/usr/bin/env python3
"""AssadNet Intelligence Center — Network Design, Assad, 2026."""
import csv
import os
import json
import secrets
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from flask import Flask, jsonify, request, Response, send_file

app = Flask(__name__)
TOKEN = secrets.token_urlsafe(32)
LOCK = threading.Lock()
MODES = ('static', 'floating', 'bgp', 'hybrid')
NODES = ('isp-alpha', 'isp-beta', 'nablus', 'ramallah', 'jenin')
LINKS = [('isp-alpha','eth1','nablus','eth1'), ('isp-alpha','eth2','ramallah','eth1'), ('isp-alpha','eth3','jenin','eth1'), ('isp-beta','eth1','nablus','eth2'), ('isp-beta','eth2','ramallah','eth2'), ('isp-beta','eth3','jenin','eth2'), ('isp-alpha','eth4','isp-beta','eth4')]
IPS = {'nablus':'10.255.1.1','ramallah':'10.255.2.1','jenin':'10.255.3.1'}
RESULT = Path(__file__).resolve().parent.parent / 'results' / 'dashboard-experiments.csv'
FIELDS = ['utc','mode','outcome','recovery_observed_ms','observation_ms','probes','failed_probes','restore_ok']

def run(*args, timeout=6, env=None):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 125, str(e)

def docker(mode, node, *args, timeout=6):
    return run('docker','exec',f'clab-assadnet-{mode}-{node}',*args,timeout=timeout)

def valid_mode():
    mode = request.args.get('mode','bgp')
    if mode not in MODES:
        raise ValueError('Unknown routing mode')
    return mode

def running(mode):
    rc, out = run('docker','ps','--format','{{.Names}}')
    if rc:
        raise RuntimeError(out)
    return {n: f'clab-assadnet-{mode}-{n}' in out.splitlines() for n in NODES}

def port_data(mode,node):
    rc,out = docker(mode,node,'ip','-j','-s','link','show')
    if rc: return {}
    try:
        return {x['ifname']: {'state': 'up' if 'UP' in x['flags'] and 'LOWER_UP' in x['flags'] else 'down', 'bytes': (x.get('stats64') or x.get('stats') or {}).get('rx',{}).get('bytes')} for x in json.loads(out)}
    except (ValueError,KeyError,TypeError): return {}

def interfaces(mode,node):
    return {k:v['state'] for k,v in port_data(mode,node).items()}

def link(mode,state):
    results = []
    for node in ('nablus','isp-alpha'):
        rc,out = docker(mode,node,'ip','link','set','eth1',state)
        results.append((rc,f'{node}: {out or ("OK" if rc == 0 else "Failed")}'))
    return all(rc == 0 for rc,_ in results), '\n'.join(s for _,s in results)

def probe(mode, target, count=1):
    return docker(mode,'nablus','ping','-I',IPS['nablus'],'-c',str(count),'-W','1',IPS[target],timeout=count+4)

def result_file(mode, http=False):
    original = HTTP_RESULT if http else RESULT
    return original.with_name('hybrid-' + original.name) if mode == 'hybrid' else original

def record(row):
    path = result_file(row['mode'])
    path.parent.mkdir(parents=True,exist_ok=True)
    fresh = not path.exists() or path.stat().st_size == 0
    with path.open('a',newline='') as f:
        w=csv.DictWriter(f,fieldnames=FIELDS)
        if fresh: w.writeheader()
        w.writerow(row)

@app.errorhandler(ValueError)
@app.errorhandler(RuntimeError)
def fail(e): return jsonify(error=str(e)),400

@app.before_request
def protect():
    if request.host not in ('127.0.0.1:8080','localhost:8080'):
        return jsonify(error='Use the local SSH tunnel on port 8080'),403
    if request.method == 'POST' and not secrets.compare_digest(request.headers.get('X-AssadNet-Token',''),TOKEN):
        return jsonify(error='Invalid control token'),403

@app.get('/')
def index(): return Response(HTML.replace('__TOKEN__',TOKEN),mimetype='text/html')

@app.get('/api/status')
def status():
    mode=valid_mode(); nodes=running(mode)
    ports={n:port_data(mode,n) if nodes[n] else {} for n in NODES}
    states=[]
    for a,ai,b,bi in LINKS:
        x,y=ports[a].get(ai,{}).get('state'),ports[b].get(bi,{}).get('state')
        states.append('unknown' if x is None or y is None else ('up' if x==y=='up' else 'down'))
    counters=[]
    for a,ai,b,bi in LINKS:
        x,y=ports[a].get(ai,{}).get('bytes'),ports[b].get(bi,{}).get('bytes')
        counters.append(x+y if isinstance(x,int) and isinstance(y,int) else None)
    hybrid = None
    if mode == 'hybrid':
        name = 'clab-assadnet-hybrid-isp-alpha'
        rc, health = run('docker','inspect','--format','{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}',name)
        prc, processes = run('docker','top',name)
        hybrid = {'health': health if rc == 0 else 'unavailable', 'qemu': prc == 0 and 'qemu-system-x86_64' in processes, 'image': 'RouterOS CHR 7.24.7 / vrnetlab'}
    return jsonify(nodes=nodes,links=states,counters=counters,hybrid=hybrid,utc=datetime.now(timezone.utc).isoformat())

@app.get('/api/inspect')
def inspect():
    mode=valid_mode(); node=request.args.get('node','nablus'); view=request.args.get('view','summary')
    commands={'summary':'show ip bgp summary','bgp':'show ip bgp','routes':'show ip route','config':'show running-config'}
    if node not in NODES or view not in commands: raise ValueError('Invalid selection')
    if mode == 'hybrid' and node == 'isp-alpha':
        ros_commands = {'summary':'/routing/bgp/session/print detail', 'bgp':'/routing/route/print detail where bgp', 'routes':'/ip/route/print detail', 'config':'/export terse'}
        command = ros_commands[view]
        password = os.environ.get('ASSADNET_ROUTEROS_PASSWORD')
        if not password:
            return jsonify(ok=False,output='Set ASSADNET_ROUTEROS_PASSWORD in the launcher shell to enable RouterOS SSH inspection. FRR inspection still works.',command=command)
        known = RESULT.parent / 'hybrid-routeros-known-hosts'
        known.parent.mkdir(parents=True,exist_ok=True)
        env = os.environ.copy(); env['SSHPASS'] = password
        rc,out=run('sshpass','-e','ssh','-F','/dev/null','-o','ConnectTimeout=5','-o','NumberOfPasswordPrompts=1','-o','StrictHostKeyChecking=accept-new','-o',f'UserKnownHostsFile={known}','-o','PreferredAuthentications=password','-o','PubkeyAuthentication=no','admin@clab-assadnet-hybrid-isp-alpha',command,timeout=15,env=env)
        return jsonify(ok=rc==0,output=out,command=command)
    rc,out=docker(mode,node,'vtysh','-c',commands[view])
    return jsonify(ok=rc==0,output=out,command=commands[view])

@app.post('/api/action')
def action():
    mode=valid_mode(); data=request.get_json(silent=True) or {}; act=data.get('action')
    if not LOCK.acquire(blocking=False): return jsonify(error='Experiment in progress'),409
    try:
        if act=='ping':
            dest=data.get('target','ramallah')
            if dest not in ('ramallah','jenin'): raise ValueError('Invalid destination')
            rc,out=probe(mode,dest,4); return jsonify(ok=rc==0,output=out)
        if act in ('down','up'):
            ok,out=link(mode,act); return jsonify(ok=ok,output=out)
        if act!='experiment': raise ValueError('Unknown action')
        if not all(running(mode).values()): raise ValueError('Deploy all five routers first')
        if any(interfaces(mode,n).get('eth1')!='up' for n in ('nablus','isp-alpha')):
            raise ValueError('Restore the primary link before the experiment')
        rc,out=probe(mode,'ramallah',3)
        if rc: return jsonify(ok=False,output='Baseline failed; experiment not started.\n'+out)
        rc,out=docker(mode,'nablus','ip','route','get',IPS['ramallah'],'from',IPS['nablus'])
        if rc or 'dev eth1' not in out: return jsonify(ok=False,output='Baseline must use primary eth1.\n'+out)
        start=None; probes=misses=0; recovery=None; outcome='link_change_failed'; observation=0
        notes=[]
        try:
            ok,msg=link(mode,'down'); notes.append(msg)
            if ok:
                start=time.monotonic(); deadline=start+15; outcome='not_observed_within_window'
                while time.monotonic()<deadline:
                    rc,out=probe(mode,'ramallah'); probes+=1
                    if rc==0:
                        recovery=round((time.monotonic()-start)*1000); outcome='recovered'; break
                    misses+=1
                    if rc!=1:
                        outcome='probe_error'; notes.append(out); break
                    time.sleep(0.2)
                observation=round((time.monotonic()-start)*1000)
        finally:
            restored, msg=link(mode,'up'); notes.append('Restore: '+msg)
        row=dict(utc=datetime.now(timezone.utc).isoformat(),mode=mode,outcome=outcome,recovery_observed_ms=recovery if recovery is not None else '',observation_ms=observation,probes=probes,failed_probes=misses,restore_ok=restored)
        record(row)
        notes.append(json.dumps(row,indent=2))
        notes.append('Observed recovery = time from both down commands completing until first successful ICMP probe; not exact BGP convergence or packet-loss percentage. Sampling window ~15 s; restore is automatic.')
        return jsonify(ok=restored and outcome in ('recovered','not_observed_within_window'),output='\n'.join(notes),result=row)
    finally: LOCK.release()

@app.get('/api/export')
def export():
    path=result_file(valid_mode())
    if not path.exists(): return Response('No experiments recorded yet.',status=404,mimetype='text/plain')
    return send_file(path,as_attachment=True,download_name=path.name)


# V3 — application service and reproducible HTTP experiments.
SERVICE_IMAGE = 'python:3.12-alpine'
SERVICE_PORT = 8088
HTTP_RESULT = RESULT.with_name('http-experiments.csv')
HTTP_FIELDS = ['utc','mode','source','outcome','recovery_observed_ms','observation_ms','probes','failed_probes','baseline_http_ms','recovered_http_ms','restore_ok']
SERVICE_CODE = r"""import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class Portal(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/':
            self.send_error(404); return
        body = json.dumps({'service':'AssadNet Institutional Portal','site':'Ramallah','status':'OK','author':'Assad','message':'Institutional records service — lab demonstration'}).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers(); self.wfile.write(body)
ThreadingHTTPServer(('10.255.2.1',8088),Portal).serve_forever()
"""
CLIENT_CODE = r"""import sys, time, json, http.client
c = http.client.HTTPConnection('10.255.2.1',8088,timeout=1.0,source_address=(sys.argv[1],0))
t = time.monotonic()
try:
    c.request('GET','/'); r=c.getresponse(); body=json.loads(r.read())
    if r.status != 200 or body.get('service') != 'AssadNet Institutional Portal': raise RuntimeError('Unexpected HTTP response')
    print(json.dumps({'http_status':r.status,'latency_ms':round((time.monotonic()-t)*1000,2),'body':body}))
except Exception as e:
    print(str(e)); sys.exit(1)
finally:
    c.close()
"""
ROLES = {'portal':'ramallah','nablus-client':'nablus','jenin-client':'jenin'}

def helper(mode,role): return f'assadnet-v3-{mode}-{role}'

def helper_state(mode,role):
    name=helper(mode,role)
    rc,out=run('docker','inspect','--format','{{.State.Running}} {{.HostConfig.NetworkMode}}',name)
    if rc or not out.startswith('true container:'): return False
    rc,router_id=run('docker','inspect','--format','{{.Id}}',f'clab-assadnet-{mode}-{ROLES[role]}')
    return rc==0 and out.split('container:',1)[1] in (router_id,f'clab-assadnet-{mode}-{ROLES[role]}')

def stop_helpers(mode):
    notes=[]; ok=True
    for role in ROLES:
        name=helper(mode,role)
        rc,out=run('docker','rm','-f',name,timeout=15)
        if rc and 'No such container' not in out: ok=False; notes.append(out)
    return ok, '; '.join(notes) or 'Service and clients removed.'

def start_helpers(mode):
    if not all(running(mode).values()): raise ValueError('Deploy all five routers in this mode first.')
    rc,out=run('docker','image','inspect',SERVICE_IMAGE)
    if rc: raise ValueError('Run docker pull '+SERVICE_IMAGE+' in SSH first.')
    if all(helper_state(mode,r) for r in ROLES): return True,'Service containers already running.'
    ok,msg=stop_helpers(mode)
    if not ok: return False,msg
    for role,node in ROLES.items():
        code=SERVICE_CODE if role=='portal' else 'import time; time.sleep(10**8)'
        rc,out=run('docker','run','-d','--name',helper(mode,role),'--network',f'container:clab-assadnet-{mode}-{node}','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user','65534:65534','--pids-limit','32','--memory','64m',SERVICE_IMAGE,'python','-u','-c',code,timeout=25)
        if rc:
            stop_helpers(mode)
            return False,out
    time.sleep(.5)
    if not all(helper_state(mode,r) for r in ROLES):
        rc,out=run('docker','logs',helper(mode,'portal'))
        stop_helpers(mode)
        return False,'Service did not stay running. '+out
    return True,'Portal and two clients started. Use Test HTTP to verify connectivity.'

def http_probe(mode,source):
    rc,out=run('docker','exec',helper(mode,source+'-client'),'python','-c',CLIENT_CODE,IPS[source],timeout=4)
    if rc: return False,None,out,rc
    try:
        j=json.loads(out)
        return True,j['latency_ms'],out,0
    except (ValueError,KeyError): return False,None,out,125

def http_rows():
    rows = []
    for path in (HTTP_RESULT, result_file('hybrid', http=True)):
        if path.exists():
            with path.open(newline='') as f: rows.extend(csv.DictReader(f))
    return sorted(rows,key=lambda r:r.get('utc',''))[-120:]

def save_http(row):
    path=result_file(row['mode'], http=True)
    path.parent.mkdir(parents=True,exist_ok=True)
    fresh=not path.exists() or not path.stat().st_size
    with path.open('a',newline='') as f:
        w=csv.DictWriter(f,fieldnames=HTTP_FIELDS)
        if fresh: w.writeheader()
        w.writerow(row)

@app.get('/api/service')
def service_status():
    mode=valid_mode()
    return jsonify(helpers={r:helper_state(mode,r) for r in ROLES},results=http_rows())

@app.get('/api/service/export')
def service_export():
    path=result_file(valid_mode(), http=True)
    if not path.exists(): return Response('No HTTP experiments recorded yet.',status=404,mimetype='text/plain')
    return send_file(path,as_attachment=True,download_name=path.name)

@app.post('/api/service')
def service_action():
    mode=valid_mode(); data=request.get_json(silent=True) or {}; act=data.get('action'); source=data.get('source','nablus')
    if source not in ('nablus','jenin'): raise ValueError('Invalid client')
    if not LOCK.acquire(blocking=False): return jsonify(error='Experiment in progress'),409
    try:
        if act in ('start','stop'):
            ok,out=(start_helpers(mode) if act=='start' else stop_helpers(mode))
            return jsonify(ok=ok,output=out)
        if act not in ('test','benchmark'): raise ValueError('Unknown service action')
        if not all(helper_state(mode,r) for r in ROLES): raise ValueError('Start service in this mode first.')
        if act=='test':
            ok,ms,out,_=http_probe(mode,source)
            return jsonify(ok=ok,output=out,latency_ms=ms)
        source='nablus' # Same link and client across all modes.
        if not all(running(mode).values()): raise ValueError('Deploy all routers first.')
        if any(interfaces(mode,n).get('eth1')!='up' for n in ('nablus','isp-alpha')): raise ValueError('Restore primary link first.')
        ok,baseline,out,_=http_probe(mode,source)
        if not ok: return jsonify(ok=False,output='Baseline HTTP failed; experiment not started. '+out)
        rc,out=docker(mode,'nablus','ip','route','get',IPS['ramallah'],'from',IPS['nablus'])
        if rc or 'dev eth1' not in out: return jsonify(ok=False,output='Baseline must use primary eth1. '+out)
        recovery=None; recovered_ms=None; observation=0; probes=misses=0; outcome='link_change_failed'; notes=[]
        try:
            ok,msg=link(mode,'down'); notes.append(msg)
            if ok:
                start=time.monotonic(); deadline=start+15; outcome='not_observed_within_window'
                while time.monotonic()<deadline:
                    ok,ms,out,rc=http_probe(mode,source); probes+=1
                    if ok:
                        recovery=round((time.monotonic()-start)*1000); recovered_ms=ms; outcome='recovered';
                        if mode=='hybrid':
                            _,route=docker(mode,'nablus','ip','route','get',IPS['ramallah'],'from',IPS['nablus']); notes.append('Recovery route: '+route)
                        break
                    misses+=1
                    if rc not in (1,): outcome='probe_error'; notes.append(out); break
                    time.sleep(.2)
                observation=round((time.monotonic()-start)*1000)
        finally:
            restored,msg=link(mode,'up'); notes.append('Restore: '+msg)
        row=dict(utc=datetime.now(timezone.utc).isoformat(),mode=mode,source=source,outcome=outcome,recovery_observed_ms=recovery if recovery is not None else '',observation_ms=observation,probes=probes,failed_probes=misses,baseline_http_ms=baseline,recovered_http_ms=recovered_ms if recovered_ms is not None else '',restore_ok=restored)
        save_http(row); notes.append(json.dumps(row,indent=2)); notes.append('HTTP recovery observed after both link-down commands complete. Includes probe and Docker execution overhead. Not exact BGP convergence. Failure counts are HTTP probes, not packet-loss percentage.')
        return jsonify(ok=restored and outcome in ('recovered','not_observed_within_window'),output='\n'.join(notes),result=row)
    finally: LOCK.release()

HTML=r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AssadNet | Intelligence Center</title>
<style>
:root{color-scheme:dark;--bg:#07111e;--panel:#101d2c;--line:#26394c;--text:#eaf3fa;--muted:#93a9bd;--cyan:#55dfed;--green:#49e2aa;--red:#ff7185}*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 15% 0%,#112c40 0,transparent 45%),var(--bg);color:var(--text);font:14px/1.5 system-ui,sans-serif}main{max-width:1380px;margin:auto;padding:30px 32px}header{display:flex;align-items:center;justify-content:space-between;gap:20px;flex-wrap:wrap;border-bottom:1px solid var(--line);padding-bottom:22px}.brand{display:flex;align-items:center;gap:15px}.logo{width:58px;height:58px;border-radius:15px;border:1px solid #397282;background:#102f40;display:grid;place-items:center;box-shadow:0 0 30px #28d6ee19}.logo svg{width:39px}.eyebrow{font-size:10px;font-weight:750;letter-spacing:2px;color:var(--cyan);text-transform:uppercase}h1{font-size:32px;line-height:1.1;letter-spacing:-1.4px;margin:4px 0}h1 span,.accent{color:var(--cyan)}.muted,small{color:var(--muted)}.header-controls{display:flex;align-items:center;gap:18px;flex-wrap:wrap}.live{display:flex;align-items:center;gap:8px;font-size:11px;letter-spacing:1px;font-weight:700;color:var(--muted)}.dot{width:8px;height:8px;border-radius:50%;background:var(--muted)}.live.online{color:var(--green)}.live.online .dot{background:var(--green);box-shadow:0 0 12px #49e2aa88;animation:pulse 2s infinite}.live.error{color:var(--red)}.live.error .dot{background:var(--red)}@keyframes pulse{50%{opacity:.45}}label{display:block;font-size:11px;color:var(--muted);margin-bottom:5px}button,select,a.button{font:inherit;color:var(--text);background:#172a3c;border:1px solid #344c62;border-radius:9px;padding:10px 14px;cursor:pointer;text-decoration:none;transition:background .18s,border-color .18s,transform .18s}button:hover,a.button:hover{border-color:var(--cyan);background:#203d50;transform:translateY(-1px)}button:disabled{opacity:.45;cursor:wait;transform:none}button:focus-visible,select:focus-visible,a:focus-visible{outline:2px solid var(--cyan);outline-offset:3px}.primary{background:#123c45;border-color:#337f8b;color:#b8f5f9}.danger{background:#412331;border-color:#8c4357;color:#ffbac5}.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:15px;margin:22px 0 16px}.panel{background:linear-gradient(145deg,#142333,#0e1a28);border:1px solid var(--line);border-radius:15px;padding:20px;min-width:0;box-shadow:0 8px 25px #0002}.metric-card{position:relative;overflow:hidden}.metric-card:after{content:"";position:absolute;top:0;left:20px;right:20px;height:1px;background:linear-gradient(90deg,transparent,#55dfed55,transparent)}.metric{font-size:34px;font-weight:750;letter-spacing:-1px;font-variant-numeric:tabular-nums;margin:6px 0}.meter{height:4px;background:#25394a;border-radius:3px;overflow:hidden;margin:12px 0 7px}.meter div{height:100%;background:linear-gradient(90deg,#168c9e,var(--green));width:0;transition:width .5s}.split{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);gap:16px;margin-bottom:16px}.section-head{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:14px;flex-wrap:wrap}h2{font-size:17px;margin:0;font-weight:680}.section-id{color:var(--cyan);font:11px ui-monospace,monospace;margin-right:7px}.topo-stage{border:1px solid #25394a;border-radius:12px;background-color:#0a1623;background-image:radial-gradient(#2e485b88 1px,transparent 1px);background-size:19px 19px;overflow:hidden}.topo-stage svg{display:block;width:100%;height:auto}.legend{display:flex;gap:13px;flex-wrap:wrap;color:var(--muted);font-size:11px;margin-top:13px}.legend span{display:flex;align-items:center;gap:6px}.swatch{width:15px;height:3px;border-radius:3px;background:var(--green)}.swatch.red{background:var(--red)}.swatch.gray{background:#536578}.swatch.cyan{background:var(--cyan)}.help{font-size:12px;color:var(--muted);line-height:1.6;margin:10px 0 0}.controls{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}.terminal-head{display:flex;align-items:center;justify-content:space-between;background:#0a1420;border:1px solid #24364a;border-bottom:0;border-radius:10px 10px 0 0;padding:9px 12px;color:var(--muted);font:10px ui-monospace,monospace;letter-spacing:1px}.terminal-dots{display:flex;gap:5px}.terminal-dots i{width:7px;height:7px;border-radius:50%;background:#526578}.terminal-dots i:first-child{background:#ed7182}.terminal-dots i:nth-child(2){background:#efbb65}.terminal-dots i:nth-child(3){background:#49d6a4}pre{margin:0;background:#08131e;color:#c9e9ef;border:1px solid #24364a;border-radius:0 0 10px 10px;padding:14px;min-height:155px;max-height:420px;overflow:auto;font:12px/1.7 ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere}#routeout{min-height:245px}#error{color:#ffacba;white-space:pre-wrap}#error:not(:empty){padding:12px 0}footer{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;border-top:1px solid var(--line);margin-top:24px;padding-top:15px;color:var(--muted);font-size:11px}.packet{filter:drop-shadow(0 0 5px #55dfed)}.packets-off .packet{display:none}.node-label{font-weight:700;letter-spacing:.3px}.motion-button{font-size:11px;padding:6px 10px}.action-status{font-size:11px;color:var(--muted)}@media(max-width:950px){.split{grid-template-columns:1fr}}@media(max-width:620px){main{padding:17px 12px}.grid{grid-template-columns:1fr;gap:9px}.metric{font-size:27px}.panel{padding:14px}.header-controls{gap:10px}h1{font-size:27px}}@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}.packet{display:none}}
.servicegrid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:12px}.serviceitem{background:#0a1624;border:1px solid #26394c;border-radius:12px;padding:16px;min-width:0}.serviceitem h3{margin:7px 0;font-size:18px}.serviceitem code{color:var(--cyan);overflow-wrap:anywhere}#comparison{grid-template-columns:repeat(auto-fit,minmax(210px,1fr))}.comparebar{height:6px;background:#26394c;border-radius:4px;overflow:hidden;margin:12px 0}.comparebar i{display:block;height:100%;background:var(--cyan)}@media(max-width:760px){.servicegrid{grid-template-columns:1fr}}
</style></head><body><main>
<header><div class="brand"><div class="logo"><svg viewBox="0 0 48 48" fill="none" aria-hidden="true"><path d="M24 3 42 13v22L24 45 6 35V13Z M6 13l18 11 18-11M6 35l18-11 18 11M24 3v21 21" stroke="#55dfed" stroke-width="1.3"/><path d="m15 33 9-20 9 20m-15-6h12" stroke="#eaf3fa" stroke-width="3" stroke-linejoin="round"/><circle cx="24" cy="3" r="2" fill="#55dfed"/><circle cx="6" cy="35" r="2" fill="#55dfed"/><circle cx="42" cy="35" r="2" fill="#55dfed"/></svg></div><div><div class="eyebrow">Network design laboratory / 2026</div><h1>ASSAD<span>NET</span></h1><div class="muted">Intelligence Center · Designed &amp; Developed by Assad</div></div></div><div class="header-controls"><div id="live" class="live"><i class="dot"></i><span id="liveText">CONNECTING</span></div><div><label for="mode">Routing lab · deploy separately</label><select id="mode"><option value="bgp">Dynamic BGP</option><option value="static">Basic Static</option><option value="floating">Floating Static</option><option value="hybrid">Hybrid BGP · vrnetlab</option></select></div></div></header>
<div id="error" role="alert"></div>
<div class="grid"><div class="panel metric-card"><div class="eyebrow">01 / Infrastructure</div><div id="nodes" class="metric">—</div><small>Running routers</small><div class="meter"><div id="nodeMeter"></div></div></div><div class="panel metric-card"><div class="eyebrow">02 / Connectivity</div><div id="links" class="metric">—</div><small>Operational links · <span id="unknown">Awaiting telemetry</span></small><div class="meter"><div id="linkMeter"></div></div></div><div class="panel metric-card"><div class="eyebrow">03 / Routing mode</div><div id="modeLabel" class="metric accent">BGP</div><small>Last refresh: <span id="stamp">No data yet</span></small><div class="help">Live polling / every 4 seconds when available</div></div></div>
<div class="split"><section class="panel"><div class="section-head"><h2><span class="section-id">01</span> Live network topology</h2><button id="motion" class="motion-button" aria-pressed="true">Signals: ON</button></div><div class="topo-stage"><svg id="topo" viewBox="0 0 640 340" role="img" aria-label="AssadNet five-router topology with animated link indicators"></svg></div><div class="legend"><span><i class="swatch"></i>Link up</span><span><i class="swatch red"></i>Link down</span><span><i class="swatch gray"></i>Unavailable</span><span><i class="swatch cyan"></i>Animated link signal</span></div><p class="help">Signals move only on links reported up. Motion is illustrative, not captured packets, traffic volume, or the selected forwarding path.</p></section>
<section class="panel"><div class="section-head"><h2><span class="section-id">02</span> Routing inspector</h2></div><div class="controls"><select id="router" aria-label="Router"><option>nablus</option><option>ramallah</option><option>jenin</option><option>isp-alpha</option><option>isp-beta</option></select><select id="view" aria-label="Command"><option value="summary">BGP sessions</option><option value="bgp">BGP table</option><option value="routes">IP routes</option><option value="config">Running config</option></select><button id="inspect">Read router</button></div><div class="terminal-head"><span>FRROUTING / LIVE OUTPUT</span><span class="terminal-dots"><i></i><i></i><i></i></span></div><pre id="routeout">Select a router and read its live state.</pre></section></div>
<section class="panel"><div class="section-head"><h2><span class="section-id">03</span> Experiment center</h2><span id="actionStatus" class="action-status">Ready</span></div><div class="controls"><select id="target" aria-label="Ping destination"><option value="ramallah">Nablus → Ramallah</option><option value="jenin">Nablus → Jenin</option></select><button data-act="ping" class="primary">Ping</button><button data-act="down" class="danger">Disconnect primary</button><button data-act="up">Restore primary</button><button data-act="experiment" class="primary">Measure failover</button><a class="button" id="exportIcmp" href="/api/export?mode=bgp">Export CSV</a></div><p class="help">Failover test uses Ramallah, observes recovery for approximately 15 seconds, restores the primary link, and records results. Mode selection monitors an existing lab; it does not deploy it.</p><div style="height:14px"></div><div class="terminal-head"><span>ASSADNET / EXPERIMENT LOG</span><span class="terminal-dots"><i></i><i></i><i></i></span></div><pre id="events">No actions yet.</pre></section>
<section class="panel" style="margin-top:16px"><div class="section-head"><h2><span class="section-id">04</span> Institutional service lab</h2><span class="action-status" id="serviceState">Checking service…</span></div><p class="help">Local use case: access an institutional records service hosted in Ramallah from Nablus and Jenin. HTTP travels over the existing routed lab. Lightweight service containers share their branch router's network namespace; no separate LAN is modeled.</p>
<div class="servicegrid"><div class="serviceitem"><small>APPLICATION / RAMALLAH</small><h3>Institutional Portal</h3><code>10.255.2.1:8088</code><div id="portalState" class="help">—</div></div><div class="serviceitem"><small>CLIENTS</small><h3>Nablus &amp; Jenin</h3><div id="clientsState" class="help">—</div><div id="httpLatency" class="metric accent">—</div><small>Last successful HTTP request</small></div><div class="serviceitem"><small>DATA PLANE</small><h3 id="trafficRate" class="metric accent">—</h3><small>Aggregate link RX rate</small><div class="help">Includes routing control traffic. Sampled from router interface counters, not an end-to-end throughput test.</div></div></div>
<div class="controls" style="margin-top:14px"><button class="primary" data-svc="start">Start service</button><button data-svc="stop">Stop service</button><select id="client"><option value="nablus">Nablus client</option><option value="jenin">Jenin client</option></select><button data-svc="test" class="primary">Test HTTP</button><button data-svc="benchmark" class="danger">HTTP failover test</button><a class="button" id="exportHttp" href="/api/service/export?mode=bgp">Export HTTP CSV</a></div><p class="help">HTTP failover always uses Nablus → Ramallah, disconnects the primary link, observes recovery for ~15 seconds, then restores the link. Run separately in each mode. Start the service in each mode before testing.</p><pre id="serviceLog">Ready for service experiment.</pre></section>
<section id="hybridPanel" class="panel" style="margin:16px 0" hidden><div class="section-head"><h2><span class="section-id">VM</span> vrnetlab / RouterOS engine</h2><small>Software-emulated router · live container telemetry</small></div><div class="servicegrid"><div class="serviceitem"><small>RouterOS healthcheck</small><h3 id="rosHealth">—</h3></div><div class="serviceitem"><small>QEMU process</small><h3 id="qemuState">—</h3></div><div class="serviceitem"><small>Router image</small><h3>CHR 7.24.7</h3><small>vrnetlab · MikroTik</small></div></div><p class="help">The link display reflects Linux endpoint state, not the guest RouterOS carrier. Verify BGP and HTTP separately. A guest may need its BGP hold timer to expire after a simulated failure.</p></section><section class="panel" style="margin-top:16px"><div class="section-head"><h2><span class="section-id">05</span> Research comparison</h2><small>Latest recorded HTTP experiment per mode</small></div><div id="comparison" class="servicegrid"></div><p class="help">No recovery within the observation window is not a zero-millisecond recovery. Failed probes are not a packet-loss measurement. Use repeated trials in the final article.</p></section><footer><span>ASSADNET © 2026 · Designed &amp; Developed by Assad</span><span>Docker / Containerlab / FRRouting / vrnetlab · Local laboratory</span></footer></main>
<script>
const $=id=>document.getElementById(id), token='__TOKEN__';let busy=false,refreshing=false,lastDrawing='',motion=!window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const points={'isp-alpha':[155,83],'isp-beta':[485,83],nablus:[100,265],ramallah:[320,265],jenin:[540,265]},edges=[['isp-alpha','nablus'],['isp-alpha','ramallah'],['isp-alpha','jenin'],['isp-beta','nablus'],['isp-beta','ramallah'],['isp-beta','jenin'],['isp-alpha','isp-beta']],asn={'isp-alpha':65001,'isp-beta':65002,nablus:65101,ramallah:65102,jenin:65103};
function draw(nodes={},links=[]){const key=JSON.stringify([$('mode').value,nodes,links]);if(key===lastDrawing)return;lastDrawing=key;let s='<text x="320" y="23" font-size="10" letter-spacing="2" fill="#8ba3b6" text-anchor="middle">PROVIDER LAYER</text><text x="320" y="327" font-size="10" letter-spacing="2" fill="#8ba3b6" text-anchor="middle">PALESTINIAN BRANCH NETWORK</text>';
edges.forEach(([a,b],i)=>{let [x,y]=points[a],[u,v]=points[b],state=links[i],c=state==='up'?'#49e2aa':state==='down'?'#ff7185':'#536578',d=`M${x} ${y} L${u} ${v}`;s+=`<g><title>${a} to ${b}: ${state||'unknown'}</title>${state==='up'?`<path d="${d}" stroke="${c}" stroke-width="9" opacity=".10" fill="none"/>`:''}<path d="${d}" stroke="${c}" stroke-width="2.5" opacity=".9" fill="none" ${state!=='up'||(i>=3&&i<=5)?'stroke-dasharray="7 5"':''}/>`;if(state==='up'){for(let j=0;j<2;j++){let path=j?`M${u} ${v} L${x} ${y}`:d;s+=`<circle class="packet" r="${j?3.2:4}" fill="${j?'#b8fff1':'#55dfed'}"><animateMotion path="${path}" dur="${(2.3+i*.15).toFixed(2)}s" begin="-${(i*.32+j*.9).toFixed(2)}s" repeatCount="indefinite"/></circle>`}}s+='</g>'});
Object.entries(points).forEach(([n,[x,y]])=>{const online=!!nodes[n],vm=$('mode').value==='hybrid'&&n==='isp-alpha',c=online?(vm?'#55dfed':'#49e2aa'):'#788ca0';s+=`<g><rect x="${x-77}" y="${y-36}" width="154" height="72" rx="11" fill="#112438" stroke="${online?(vm?'#55dfed':'#3e8b91'):'#485b70'}" stroke-width="1.5"/><rect x="${x-65}" y="${y-22}" width="24" height="19" rx="4" fill="#0b1725" stroke="${c}"/><path d="M${x-61} ${y-15}h16m-12-4-4 4 4 4m8-8 4 4-4 4" stroke="${c}" stroke-width="1" fill="none"/><text class="node-label" x="${x+9}" y="${y-10}" font-size="12" fill="#eaf3fa" text-anchor="middle">${n.toUpperCase()}</text><text x="${x}" y="${y+10}" font-size="11" fill="#9ab4c8" text-anchor="middle">${vm?'CHR / vrnetlab · ':''}AS ${asn[n]}</text><circle cx="${x-34}" cy="${y+24}" r="3" fill="${c}"/><text x="${x+5}" y="${y+28}" font-size="9" fill="${c}" text-anchor="middle">${online?'RUNNING':'OFFLINE'}</text></g>`});$('topo').innerHTML=s}
function syncMotion(){$('topo').classList.toggle('packets-off',!motion);$('motion').textContent='Signals: '+(motion?'ON':'OFF');$('motion').setAttribute('aria-pressed',String(motion));if(motion)$('topo').unpauseAnimations?.();else $('topo').pauseAnimations?.()}
$('motion').onclick=()=>{motion=!motion;syncMotion()};
function live(state,label){$('live').className='live '+state;$('liveText').textContent=label}
async function api(path,action){const mode=$('mode').value;let r=await fetch(path+(path.includes('?')?'&':'?')+'mode='+mode,action?{method:'POST',headers:{'Content-Type':'application/json','X-AssadNet-Token':token},body:JSON.stringify(action)}:{cache:'no-store'});let j=await r.json();if(!r.ok)throw Error(j.error||r.status);return j}
async function refresh(){if(refreshing)return;refreshing=true;let mode=$('mode').value;try{let j=await api('/api/status');if(mode!==$('mode').value)return;let n=Object.values(j.nodes).filter(Boolean).length,l=j.links.filter(x=>x==='up').length;$('nodes').textContent=n+' / 5';$('links').textContent=l+' / 7';$('nodeMeter').style.width=n/5*100+'%';$('linkMeter').style.width=l/7*100+'%';$('unknown').textContent=j.links.filter(x=>x==='unknown').length+' unknown';$('stamp').textContent=new Date(j.utc).toLocaleTimeString();$('error').textContent='';live(n===5&&l===7?'online':'',n===5&&l===7?'LAB ONLINE':n?'LAB DEGRADED':'LAB OFFLINE');draw(j.nodes,j.links);syncMotion();traffic(j,mode);if(j.hybrid){$('rosHealth').textContent=j.hybrid.health;$('qemuState').textContent=j.hybrid.qemu?'RUNNING':'NOT DETECTED'}}catch(e){if(mode!==$('mode').value)return;$('error').textContent=e.message;$('nodes').textContent=$('links').textContent='—';$('nodeMeter').style.width=$('linkMeter').style.width='0%';$('stamp').textContent='Telemetry error';$('unknown').textContent='Unavailable';live('error','TELEMETRY ERROR');draw();syncMotion();trafficSample=null;$('trafficRate').textContent='—';$('rosHealth').textContent='Unavailable';$('qemuState').textContent='Unavailable'}finally{refreshing=false;if(mode!==$('mode').value)refresh()}}
$('inspect').onclick=async()=>{let mode=$('mode').value;$('inspect').disabled=true;$('routeout').textContent='Reading router…';try{let j=await api('/api/inspect?node='+$('router').value+'&view='+$('view').value);if(mode===$('mode').value)$('routeout').textContent=(j.ok?'':'[CHECK] ')+j.command+'\n\n'+(j.output||'(No output)')}catch(e){if(mode===$('mode').value)$('routeout').textContent=e.message}finally{$('inspect').disabled=false}};
document.querySelectorAll('[data-act]').forEach(b=>b.onclick=async()=>{if(busy)return;busy=true;document.querySelectorAll('[data-act],[data-svc],#mode').forEach(x=>x.disabled=true);$('actionStatus').textContent='Running…';$('events').textContent='Running '+b.dataset.act+'…';try{let j=await api('/api/action',{action:b.dataset.act,target:$('target').value});$('events').textContent=(j.ok?'[OK] ':'[CHECK] ')+j.output;$('actionStatus').textContent=j.ok?'Completed':'Check output'}catch(e){$('events').textContent=e.message;$('actionStatus').textContent='Action error'}finally{busy=false;document.querySelectorAll('[data-act],[data-svc],#mode').forEach(x=>x.disabled=false);refresh()}});

let serviceRefreshing=false, trafficSample=null,serviceEpoch=0;
function traffic(j,mode){const t=Date.parse(j.utc);let rate=0,valid=0;const a=j.counters||[];if(trafficSample&&trafficSample.mode===mode&&t>trafficSample.t){a.forEach((v,i)=>{let old=trafficSample.a[i];if(typeof v==='number'&&typeof old==='number'&&v>=old){rate+=(v-old)*8*1000/(t-trafficSample.t);valid++}})}trafficSample={mode,t,a};$('trafficRate').textContent=valid?(rate/1000).toFixed(2)+' kb/s':'—';}
function renderComparison(rows){const root=$('comparison');root.replaceChildren();['static','floating','bgp','hybrid'].forEach(mode=>{const last=[...rows].reverse().find(r=>r.mode===mode);const box=document.createElement('div');box.className='serviceitem';const label=document.createElement('small');label.textContent=({static:'BASIC STATIC',floating:'FLOATING STATIC',bgp:'DYNAMIC BGP',hybrid:'HYBRID BGP / VRNETLAB'})[mode];box.append(label);const h=document.createElement('h3');h.textContent=!last?'Not tested':last.outcome==='recovered'?last.recovery_observed_ms+' ms':last.outcome==='not_observed_within_window'?'Not recovered in window':'Test error';box.append(h);if(last){const track=document.createElement('div');track.className='comparebar';const bar=document.createElement('i');bar.style.width=last.outcome==='recovered'?Math.min(100,Math.max(1,Number(last.recovery_observed_ms)/150))+'%':'0%';track.append(bar);box.append(track);const d=document.createElement('small');d.textContent='Probes: '+last.probes+' · Failed: '+last.failed_probes+' · Restored: '+last.restore_ok;box.append(d)}root.append(box)})}
async function refreshService(){if(serviceRefreshing)return;serviceRefreshing=true;const mode=$('mode').value,epoch=serviceEpoch;try{let j=await api('/api/service');if(mode!==$('mode').value||epoch!==serviceEpoch)return;let h=j.helpers;$('portalState').textContent=h.portal?'Container running — HTTP test required':'Offline';$('clientsState').textContent=(h['nablus-client']?'Nablus ready':'Nablus offline')+' / '+(h['jenin-client']?'Jenin ready':'Jenin offline');$('serviceState').textContent=Object.values(h).filter(Boolean).length+' / 3 components';renderComparison(j.results)}catch(e){if(mode===$('mode').value)$('serviceState').textContent='Service telemetry unavailable'}finally{serviceRefreshing=false;if(mode!==$('mode').value||epoch!==serviceEpoch)refreshService()}}
function controlsDisabled(flag){document.querySelectorAll('[data-act],[data-svc],#mode').forEach(x=>x.disabled=flag)}
document.querySelectorAll('[data-svc]').forEach(b=>b.onclick=async()=>{if(busy)return;busy=true;controlsDisabled(true);$('serviceLog').textContent='Running '+b.dataset.svc+'…';try{let j=await api('/api/service',{action:b.dataset.svc,source:$('client').value});$('serviceLog').textContent=(j.ok?'[OK] ':'[CHECK] ')+j.output;if(b.dataset.svc==='test')$('httpLatency').textContent=j.latency_ms!=null?j.latency_ms+' ms':'Unavailable';}catch(e){$('serviceLog').textContent=e.message}finally{busy=false;controlsDisabled(false);serviceEpoch++;refreshService();refresh()}});
$('client').onchange=()=>{$('httpLatency').textContent='—'};
$('mode').onchange=()=>{const mode=$('mode').value;$('hybridPanel').hidden=mode!=='hybrid';$('rosHealth').textContent=$('qemuState').textContent='—';$('exportIcmp').href='/api/export?mode='+mode;$('exportHttp').href='/api/service/export?mode='+mode;serviceEpoch++;trafficSample=null;$('trafficRate').textContent='—';$('httpLatency').textContent='—';$('serviceLog').textContent='Selected '+$('mode').value;$('serviceState').textContent='Checking service…';refreshService();$('modeLabel').textContent=$('mode').value.toUpperCase();$('nodes').textContent=$('links').textContent='—';$('nodeMeter').style.width=$('linkMeter').style.width='0%';$('stamp').textContent='Awaiting telemetry';$('unknown').textContent='Waiting';$('routeout').textContent='Read selected lab';$('events').textContent='Selected '+$('mode').value;$('actionStatus').textContent='Ready';live('','CONNECTING');draw();syncMotion();refresh()};draw();syncMotion();refresh();setInterval(refresh,4000);refreshService();setInterval(refreshService,10000);
</script></body></html>
'''

if __name__=='__main__':
    print('AssadNet Intelligence Center — http://127.0.0.1:8080')
    app.run(host='127.0.0.1',port=8080,debug=False,threaded=True)
