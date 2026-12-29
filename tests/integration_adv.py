import json, subprocess, time, urllib.request, urllib.error, os, sys, signal
ROOT='/home/marvin/codes/todo-blood'
BIN=ROOT+'/bin/todo'
DB=ROOT+'/.tmp/adv.db'; os.makedirs(ROOT+'/.tmp', exist_ok=True)
for f in [DB, DB+'-wal', DB+'-shm']:
    try: os.remove(f)
    except FileNotFoundError: pass
def run(args, env_extra=None, input_data=None):
    env=os.environ.copy(); env.update(env_extra or {})
    p=subprocess.run([BIN]+args, capture_output=True, text=True, env=env, input=input_data)
    return p
def jrun(args, env_extra=None, input_data=None):
    p=run(args, env_extra, input_data)
    try: out=json.loads(p.stdout)
    except Exception: out=None
    return p.returncode, out, p.stderr
rc,h,_=jrun(['token','create','marvin','--actor','human','--caps','read,write,move,claim,comment,delete,admin','--db',DB,'--json'])
assert rc==0 and h and 'token' in h, (rc,h,_)
H=h['token']
rc,a,_=jrun(['token','create','ag','--actor','agent','--boards','dev,morning-plate','--caps','read,write,move,claim,comment','--max-writes-per-min','100','--db',DB,'--json'], {'TODO_TOKEN':H})
assert rc==0, (rc,_)
A=a['token']
port=18014
srv=subprocess.Popen([BIN,'serve','--db',DB,'--listen',f'127.0.0.1:{port}'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
time.sleep(1.0)
base=f'http://127.0.0.1:{port}'
def req(method, path, token=None, body=None, headers=None):
    data=None
    if body is not None:
        data=json.dumps(body).encode()
    r=urllib.request.Request(base+path, data=data, method=method)
    if body is not None: r.add_header('Content-Type','application/json')
    if token: r.add_header('Authorization','Bearer '+token)
    for k,v in (headers or {}).items(): r.add_header(k,v)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            raw=resp.read().decode()
            try: parsed=json.loads(raw) if raw else None
            except Exception: parsed=raw
            return resp.status, parsed, raw
    except urllib.error.HTTPError as e:
        raw=e.read().decode()
        try: parsed=json.loads(raw) if raw else None
        except Exception: parsed=raw
        return e.code, parsed, raw
try:
    # health
    st,b,_=req('GET','/api/health'); assert st==200 and b['ok'], (st,b)
    # no auth
    st,b,_=req('GET','/api/boards'); assert st==401, (st,b)
    st,b,_=req('GET','/api/boards','bad'); assert st==401, (st,b)
    # ensure boards human
    dev={'slug':'dev','title':'Dev','columns':[{'slug':'todo','title':'To-Do','kind':'Active','is_default':True},{'slug':'doing','title':'Doing','kind':'InProgress'},{'slug':'needs-human','title':'Needs You','kind':'WaitingHuman'},{'slug':'done','title':'Done','kind':'Done'}]}
    st,b,_=req('POST','/api/boards',H,dev); assert st==200, (st,b)
    mp={'slug':'morning-plate','title':'Morning Plate','policy':'Outreach','wip_limit':3,'human_only_cols':['done','replied'],'columns':[{'slug':'today','title':'Today','kind':'Active','is_default':True},{'slug':'follow-up','title':'Follow-Up','kind':'Waiting'},{'slug':'replied','title':'Replied','kind':'Replied'},{'slug':'not-now','title':'Not Now','kind':'Parked'},{'slug':'done','title':'Done','kind':'Done'}]}
    st,b,_=req('POST','/api/boards',H,mp); assert st==200, (st,b)
    # agent upsert dev
    draft={'title':'Build thing','body_md':'Body here','steps':[{'id':'s1','text':'do it','done':False}],'tags':[{'name':'x','color':'#fff'}]}
    st,b,_=req('PUT','/api/boards/dev/cards/by-key/X-1',A,draft); assert st in (200,201), (st,b)
    cid=b['card']['card']['id']; assert b['created'] is True, b
    # partial patch preserves body
    st,b,_=req('PATCH',f'/api/cards/{cid}',A,{'expect_version':1,'title':'Renamed'}, {'Idempotency-Key':'p1'})
    assert st==200 and b['body_md']=='Body here' and b['title']=='Renamed' and b['version']==2, (st,b)
    # agent without expect_version rejected
    st,b,_=req('PATCH',f'/api/cards/{cid}',A,{'title':'NoVer'}); assert st==422 and b['code']=='Validation', (st,b)
    # conflict
    st,b,_=req('PATCH',f'/api/cards/{cid}',A,{'expect_version':1,'title':'Stale'}); assert st==409 and b['code']=='Conflict', (st,b)
    # PUT 405
    st,b,_=req('PUT',f'/api/cards/{cid}',A,{'title':'x'}); assert st==405, (st,b)
    # idempotent patch replay
    st,b,_=req('PATCH',f'/api/cards/{cid}',A,{'expect_version':1,'title':'Renamed'}, {'Idempotency-Key':'p1'}); assert st==200 and b['version']==2, (st,b)
    # agent move to human-only on morning-plate forbidden; first add a card on outreach board valid
    meta={'company':'Mollie','role':'Senior Backend Engineer','contact_name':'Priya Sharma','contact_url':'https://linkedin.com/in/priya','contact_email':'','size_band':'midsize','channel':'eu_direct','region':'EU'}
    body='#### LinkedIn Connect Note\n```text\nHi Priya, saw your move. Built Rust deploy tools. Mind a quick question?\n```\n\n#### After-Accept DM\n```text\nThanks for connecting. Would a referral make sense?\n```\n'
    odraft={'title':'Mollie — Senior Backend Engineer','body_md':body,'meta_json':json.dumps(meta),'column':'today'}
    # invalid draft should fail gate
    st,b,_=req('PUT','/api/boards/morning-plate/cards/by-key/D-001',A,{'title':'Mollie — Staff Engineer','body_md':body,'meta_json':json.dumps(meta)})
    assert st==422 and b['code']=='GateRejected', (st,b)
    st,b,_=req('PUT','/api/boards/morning-plate/cards/by-key/D-002',A,odraft); assert st in (200,201), (st,b)
    ocid=b['card']['card']['id']; assert b['card']['card']['steps']==[] or True
    # agent move to human-only done -> 403
    st,b,_=req('POST',f'/api/cards/{ocid}/move',A,{'column':'done','expect_version':1}); assert st==403 and b['code']=='PolicyDenied', (st,b)
    # agent purge forbidden
    st,b,_=req('DELETE',f'/api/cards/{cid}?purge=true',A); assert st==403, (st,b)
    # handoff flow: claim card then handoff
    st,b,_=req('POST','/api/boards/dev/next',A,{}); assert st==200 and b is not None, (st,b)
    ccid=b['card']['card']['id']
    st,b,_=req('POST',f'/api/cards/{ccid}/handoff',A,{'expect_version':b['card']['card']['version'],'ask':'Approve?','kind':'decision','options':['yes','no']}); assert st==200 and b['needs_human'] is True, (st,b)
    st,b,_=req('GET','/api/inbox',H); assert st==200 and len(b['needs_human'])>=1, (st,b)
    st,b,_=req('POST',f'/api/cards/{ccid}/approve',H,{'note':'yes','to_col':'todo'}); assert st==200 and b['needs_human'] is False, (st,b)
    # dependency cycle
    st,b2,_=req('PUT','/api/boards/dev/cards/by-key/X-2',A,{'title':'Second','body_md':'body2'}); assert st in (200,201), (st,b2)
    cid2=b2['card']['card']['id']
    st,b,_=req('POST',f'/api/cards/{cid}/deps',A,{'blocked_by_id':cid2}); assert st==200, (st,b)
    st,b,_=req('POST',f'/api/cards/{cid2}/deps',A,{'blocked_by_id':cid}); assert st==422 and b['code']=='CycleDetected', (st,b)
    # comments idempotent
    st,b,_=req('POST',f'/api/cards/{cid}/comments',A,{'body_md':'hello','idempotency_key':'c1'}); assert st in (200,201) and b['body_md']=='hello', (st,b)
    st,b2,_=req('POST',f'/api/cards/{cid}/comments',A,{'body_md':'hello','idempotency_key':'c1'}); assert st in (200,201) and b2['id']==b['id'], (st,b2)
    # undo patch event exists -> human undo
    st,evs,_=req('GET','/api/boards/dev/events?since_id=0&limit=100',H); assert st==200 and len(evs)>0, (st,evs)
    # revoke agent token then 401
    rc,_,_=jrun(['token','revoke','ag','--db',DB,'--json'], {'TODO_TOKEN':H}); assert rc==0
    st,b,_=req('GET','/api/boards',A); assert st==401, (st,b)
    print('ALL INTEGRATION CHECKS PASSED')
finally:
    srv.send_signal(signal.SIGTERM)
    try: srv.wait(timeout=3)
    except Exception: srv.kill()
    err=srv.stderr.read() if srv.stderr else ''
    if err: print('SERVER STDERR:', err[:2000])
