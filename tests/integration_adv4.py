import json, subprocess, os, time, signal, threading, http.server, urllib.parse, urllib.request, urllib.error, sqlite3
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); BIN=ROOT+'/bin/todo'; DB=ROOT+'/.tmp/adv4.db'; os.makedirs(ROOT+'/.tmp', exist_ok=True)
for suf in ['', '-wal', '-shm']:
    try: os.remove(DB+suf)
    except FileNotFoundError: pass
def run(args, tok=None, input_data=None, env_extra=None, timeout=30):
    env=os.environ.copy()
    for k in ('TODO_TOKEN','TODO_TOKEN_FILE','TODO_API_URL','TODO_TRANSPORT','TODO_DB','TODO_RUN_ID'):
        env.pop(k, None)
    env['TODO_API_URL']=''
    if tok: env['TODO_TOKEN']=tok
    if env_extra: env.update(env_extra)
    return subprocess.run([BIN]+args, capture_output=True, text=True, env=env, input=input_data, timeout=timeout)
def jrun(args, tok=None, input_data=None, env_extra=None):
    p=run(args+['--json'], tok, input_data, env_extra)
    try: out=json.loads(p.stdout)
    except Exception: out=None
    return p.returncode, out, p.stdout, p.stderr
def cli(args, tok=None, exp=0, input_data=None, env_extra=None):
    rc,out,so,se=jrun(args, tok, input_data, env_extra)
    if rc!=exp:
        print('FAIL',args,'rc',rc,'exp',exp,'out',so[:800],'err',se[:500]); raise SystemExit(1)
    return out
H=jrun(['token','create','marvin','--actor','human','--caps','read,write,move,claim,comment,delete,admin','--db',DB]); htok=H[1]['token']
def mktok(name, boards, caps, maxw=None):
    args=['token','create',name,'--actor','agent','--boards',boards,'--caps',caps]
    if maxw is not None: args += ['--max-writes-per-min',str(maxw)]
    rc,out,so,se=jrun(args+['--db',DB], htok)
    assert rc==0 and out, (rc,so,se)
    return out['token']
ag=mktok('ag','dev,race','read,write,move,claim,comment,delete',100)
ag2=mktok('ag2','dev,race','read,write,move,claim,comment,delete',100)
rb=mktok('rb','dev','read,write,move,claim,comment,delete',100)
burst=mktok('burst','dev','read,write,move,claim,comment,delete',3)
DEVCOLS=['--col','todo:To-Do:active:default','--col','doing:Doing:in_progress','--col','done:Done:done']
cli(['board','ensure','dev','--title','Dev','--db',DB]+DEVCOLS, htok)
cli(['board','ensure','race','--title','Race','--db',DB]+DEVCOLS, htok)
for i in range(1,4):
    cli(['card','upsert','race',f'R-{i}','--title',f'Race {i}','--body','race body','--db',DB], htok)
# ---- input / transport checks ----
r=run(['card','upsert','dev','BAD-BODY','--title','Bad','--body-file','/nonexistent/adv4-missing.md','--db',DB,'--json'], ag)
assert r.returncode==4 and json.loads(r.stdout)['code']=='Validation', (r.returncode,r.stdout,r.stderr)
snap=cli(['card','ls','dev','--include-done','--db',DB], htok)
assert 'BAD-BODY' not in {c['external_key'] for c in snap['cards']}, snap['cards']
r=run(['inbox','--since','bogus','--db',DB,'--json'], htok)
assert r.returncode==4, (r.returncode,r.stdout,r.stderr)
r=run(['events','dev','--wait','bogus','--db',DB,'--json'], htok)
assert r.returncode==4, (r.returncode,r.stdout,r.stderr)
r=run(['serve','--listen','999.999.999.999:8013','--db',DB,'--json'], htok)
assert r.returncode==4, (r.returncode,r.stdout,r.stderr)
r=run(['board','ls','--transport','http','--db',DB,'--json'], htok, env_extra={'TODO_API_URL':''})
assert r.returncode==4, (r.returncode,r.stdout,r.stderr)
r=run(['board','ls','--local','--db',DB,'--json'], htok, env_extra={'TODO_API_URL':'http://127.0.0.1:1'})
assert r.returncode==0, (r.returncode,r.stdout,r.stderr)
# ---- LIKE wildcard search ----
cli(['card','upsert','dev','LIKE-1','--title','100% ready','--body','a','--db',DB], htok)
cli(['card','upsert','dev','LIKE-2','--title','1000 ready','--body','b','--db',DB], htok)
snap=cli(['card','ls','dev','-q','100%','--db',DB], htok)
titles=[c['title'] for c in snap['cards']]
assert titles==['100% ready'], titles
# ---- live rollback ----
pre=cli(['card','upsert','dev','PRE-1','--title','Pre Title','--body','pre body','--column','todo','--db',DB], htok)
pre_id=pre['card']['card']['id']; pre_ver=pre['card']['card']['version']
pre_title=pre['card']['card']['title']; pre_body=pre['card']['card']['body_md']; pre_col=pre['card']['column_slug']
newc=cli(['card','upsert','dev','RB-NEW','--title','Agent New','--body','agent new body','--db',DB], rb)
new_id=newc['card']['card']['id']
p=cli(['card','patch',str(pre_id),'--expect-version',str(pre_ver),'--title','Agent Title','--body','agent body','--db',DB], rb)
assert p['title']=='Agent Title' and p['body_md']=='agent body', p
m=cli(['card','move',str(pre_id),'--to','doing','--expect-version',str(p['version']),'--db',DB], rb)
assert m['column_id']!=pre['card']['card']['column_id'], m
rep=cli(['rollback','--actor','agent:rb','--since','10m','--db',DB], htok)
assert rep['dry_run'] is False, rep
assert pre_id in rep['card_ids'] and new_id in rep['card_ids'], rep
rest=cli(['card','show',str(pre_id),'--db',DB], htok)
assert rest['card']['title']==pre_title and rest['card']['body_md']==pre_body and rest['column_slug']==pre_col, rest
rg=run(['card','show',str(new_id),'--db',DB,'--json'], htok)
assert rg.returncode==3, (rg.returncode,rg.stdout,rg.stderr)
# ---- live server ----
port=18020
srv=subprocess.Popen([BIN,'serve','--db',DB,'--listen',f'127.0.0.1:{port}'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
def http_call(method, path, token=None, body=None):
    url=f'http://127.0.0.1:{port}{path}'
    data=body.encode() if isinstance(body,str) else body
    req=urllib.request.Request(url, data=data, method=method)
    if token: req.add_header('Authorization', f'Bearer {token}')
    if body is not None: req.add_header('Content-Type','application/json')
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
try:
    ready=False
    for _ in range(50):
        try:
            st,_=http_call('GET','/api/health'); ready=(st==200)
            if ready: break
        except Exception: pass
        time.sleep(0.1)
    assert ready, 'server did not start'
    def mkcard(key, title):
        return cli(['card','upsert','dev',key,'--title',title,'--body','lease body','--db',DB], htok)['card']['card']['id']
    # ---- lease delete protection ----
    l1=mkcard('LEASE-1','Lease delete')
    cl=cli(['claim',str(l1),'--ttl','600','--db',DB], ag)
    assert cl['card']['card']['claim_actor']=='agent:ag', cl
    r=run(['card','delete',str(l1),'--db',DB,'--json'], ag2)
    assert r.returncode==6 and json.loads(r.stdout)['code']=='LeaseHeld', (r.returncode,r.stdout,r.stderr)
    st,raw=http_call('DELETE',f'/api/cards/{l1}', ag2)
    assert st==409 and json.loads(raw)['code']=='LeaseHeld', (st,raw)
    cli(['card','delete',str(l1),'--db',DB], htok)
    rg=run(['card','show',str(l1),'--db',DB,'--json'], htok)
    assert rg.returncode==3, (rg.returncode,rg.stdout,rg.stderr)
    # ---- lease expiry renew/release/claim ----
    l2=mkcard('LEASE-2','Lease expiry')
    cli(['claim',str(l2),'--ttl','600','--db',DB], ag)
    con=sqlite3.connect(DB, timeout=10); con.execute('UPDATE cards SET claim_expires_at=0 WHERE id=?',(l2,)); con.commit(); con.close()
    st,raw=http_call('POST',f'/api/cards/{l2}/renew', ag, body='{"ttl_secs":600}')
    assert st==409 and json.loads(raw)['code']=='LeaseHeld', (st,raw)
    r=run(['renew',str(l2),'--ttl','600','--db',DB,'--json'], ag)
    assert r.returncode==6 and json.loads(r.stdout)['code']=='LeaseHeld', (r.returncode,r.stdout,r.stderr)
    rel=cli(['release',str(l2),'--db',DB], ag2)
    assert rel['claim_actor'] is None, rel
    cl2=cli(['claim',str(l2),'--ttl','600','--db',DB], ag2)
    assert cl2['card']['card']['claim_actor']=='agent:ag2', cl2
    # ---- parallel claim_next race ----
    results=[]; barrier=threading.Barrier(6); lock=threading.Lock()
    def worker():
        barrier.wait()
        st,raw=http_call('POST','/api/boards/race/next', ag, body='{"ttl_secs":600}')
        with lock: results.append((st,raw))
    threads=[threading.Thread(target=worker) for _ in range(6)]
    for t in threads: t.start()
    for t in threads: t.join()
    assert len(results)==6, results
    statuses=[s for s,_ in results]
    assert statuses.count(204)==3 and statuses.count(200)==3, statuses
    ids=[json.loads(raw)['card']['card']['id'] for s,raw in results if s==200]
    assert len(ids)==3 and len(set(ids))==3, ids
    # ---- burst limit ----
    for i in range(1,4):
        st,raw=http_call('PUT',f'/api/boards/dev/cards/by-key/BURST-{i}', burst, body=json.dumps({'title':f'Burst {i}','body_md':'b'}))
        assert st in (200,201), (i,st,raw)
    st4,raw4=http_call('PUT','/api/boards/dev/cards/by-key/BURST-4', burst, body=json.dumps({'title':'Burst 4','body_md':'b'}))
    assert st4==429 and json.loads(raw4)['code']=='BurstExceeded', (st4,raw4)
    r=run(['card','upsert','dev','BURST-5','--title','Burst 5','--body','b','--api-url',f'http://127.0.0.1:{port}','--db',DB,'--json'], burst)
    assert r.returncode==4 and json.loads(r.stdout)['code']=='BurstExceeded', (r.returncode,r.stdout,r.stderr)
    # ---- rpc without Authorization ----
    plan=cli(['card','upsert','dev','DRY-X','--title','Dry','--dry-run','--db',DB], htok)
    env={'proto_ver':1,'req_id':1,'op':json.loads(plan['body'])}
    st,raw=http_call('POST','/api/rpc', None, body=json.dumps(env))
    assert st==401, (st,raw)
    assert json.loads(raw)['error']['code']=='AuthFailed', raw
finally:
    srv.send_signal(signal.SIGTERM)
    try: srv.wait(timeout=3)
    except Exception: srv.kill()
# ---- Vikunja migration non-truncation ----
class VK(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self):
        if self.headers.get('Authorization')!='Bearer vk-secret':
            self.send_response(401); self.end_headers(); return
        u=urllib.parse.urlparse(self.path); path=u.path; q=urllib.parse.parse_qs(u.query)
        page=int(q.get('page',['1'])[0])
        if path=='/api/v2/projects':
            data=[{'id':13,'title':'Big Board'}] if page==1 else []
        elif path=='/api/v2/projects/13/tasks':
            if page==1:
                data=[{'id':1000+i,'title':f'Task {i}','description':'desc','done':False,'bucket_id':0,'labels':[],'due_date':''} for i in range(50)]
            else:
                self.send_response(500); self.end_headers(); return
        else:
            data=[]
        body=json.dumps(data).encode()
        self.send_response(200); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
vkport=18098
vkserver=http.server.ThreadingHTTPServer(('127.0.0.1',vkport), VK)
vth=threading.Thread(target=vkserver.serve_forever, daemon=True); vth.start()
vkf=ROOT+'/.tmp/adv4-vk-token.json'; open(vkf,'w').write(json.dumps({'token':'vk-secret'}))
try:
    r=run(['migrate-vikunja','--from',f'http://127.0.0.1:{vkport}/api/v2','--token-file',vkf,'--db',DB,'--json'], htok)
    assert r.returncode==5, (r.returncode,r.stdout,r.stderr)
    assert json.loads(r.stdout)['code']=='NetworkError', r.stdout
finally:
    vkserver.shutdown()
print('ALL ADV4 CHECKS PASSED')
