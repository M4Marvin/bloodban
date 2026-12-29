import json, subprocess, os, time, signal, threading, http.server, urllib.parse
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.abspath(__file__))); BIN=ROOT+'/bin/todo'; DB=ROOT+'/.tmp/adv3.db'; os.makedirs(ROOT+'/.tmp', exist_ok=True)
for suf in ['', '-wal', '-shm']:
    try: os.remove(DB+suf)
    except FileNotFoundError: pass
def run(args, tok=None, input_data=None, env_extra=None):
    env=os.environ.copy()
    if tok: env['TODO_TOKEN']=tok
    if env_extra: env.update(env_extra)
    return subprocess.run([BIN]+args, capture_output=True, text=True, env=env, input=input_data)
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
A=jrun(['token','create','ag','--actor','agent','--boards','dev,morning-plate','--caps','read,write,move,claim,comment','--max-writes-per-min','100','--db',DB], htok); atok=A[1]['token']
A2=jrun(['token','create','ag2','--actor','agent','--boards','dev,morning-plate','--caps','read,write,move,claim,comment','--max-writes-per-min','100','--db',DB], htok); a2tok=A2[1]['token']
cli(['board','ensure','dev','--title','Dev','--db',DB,'--col','todo:To-Do:active:default','--col','doing:Doing:in_progress','--col','done:Done:done'], htok)
cli(['board','ensure','morning-plate','--title','Morning Plate','--policy','outreach','--wip-limit','3','--human-only-col','done','--human-only-col','replied','--db',DB,'--col','today:Today:active:default','--col','follow-up:Follow-Up:waiting','--col','replied:Replied:replied','--col','not-now:Not Now:parked','--col','done:Done:done'], htok)
# token create dry-run
drc,drout,_,_=jrun(['token','create','dry','--actor','agent','--dry-run','--db',DB], htok)
assert drc==0 and drout['dry_run'] is True and 'token' not in drout, drout
assert not any(t['name']=='dry' for t in cli(['token','ls','--db',DB], htok))
# upsert OCC: agent create then update requires expect_version
cA=cli(['card','upsert','dev','A-1','--title','Task A','--body','a','--db',DB], atok)['card']['card']['id']
r=run(['card','upsert','dev','A-1','--title','Hijack','--db',DB,'--json'], atok)
assert r.returncode==4 and json.loads(r.stdout)['code']=='Validation', (r.returncode,r.stdout)
u=cli(['card','upsert','dev','A-1','--title','Task A2','--expect-version','1','--db',DB], atok)
assert u['card']['card']['version']==2 and u['card']['card']['title']=='Task A2', u
# human-only guard on upsert outreach board column done (valid audit? guard runs first)
meta={'company':'Mollie','role':'Senior Backend Engineer','contact_name':'Priya Sharma','contact_url':'https://linkedin.com/in/priya','contact_email':'','size_band':'midsize','channel':'eu_direct','region':'EU'}
body='#### LinkedIn Connect Note\n```text\nHi Priya, saw your move. Built Rust deploy tools. Mind a quick question?\n```\n\n#### After-Accept DM\n```text\nThanks for connecting. Would a referral make sense?\n```\n'
r=run(['card','upsert','morning-plate','D-900','--title','Mollie — Senior Backend Engineer','--body',body,'--meta',json.dumps(meta),'--column','done','--db',DB,'--json'], atok)
assert r.returncode==2 and json.loads(r.stdout)['code']=='PolicyDenied', (r.returncode,r.stdout)
# create valid outreach card and handoff to done denied
od=cli(['card','upsert','morning-plate','D-001','--title','Mollie — Senior Backend Engineer','--body',body,'--meta',json.dumps(meta),'--column','today','--db',DB], atok)
ocid=od['card']['card']['id']
r=run(['card','handoff',str(ocid),'--expect-version','1','--ask','x','--to','done','--db',DB,'--json'], atok)
assert r.returncode==2 and json.loads(r.stdout)['code']=='PolicyDenied', (r.returncode,r.stdout)
# cross-board dep denied
cB=cli(['card','upsert','dev','B-1','--title','Task B','--body','b','--db',DB], atok)['card']['card']['id']
r=run(['card','dep',str(cB),'--blocked-by',str(ocid),'--db',DB,'--json'], atok)
assert r.returncode==4 and json.loads(r.stdout)['code']=='Validation', (r.returncode,r.stdout)
# soft delete then undo restores card
cli(['card','delete',str(cB),'--reason','oops','--db',DB], htok)
r=run(['card','show',str(cB),'--db',DB,'--json'], htok)
assert r.returncode==3, (r.returncode,r.stdout)
evs=cli(['events','dev','--since-id','0','--limit','200','--db',DB], htok)
ev=[e for e in evs if e['kind']=='soft_deleted' and e['card_id']==cB][-1]
ur=cli(['undo',str(ev['id']),'--db',DB], htok)
assert ur['restored_version']>=2, ur
back=cli(['card','show',str(cB),'--db',DB], htok)
assert back['card']['deleted_at'] is None, back
# soft delete then revive by upsert same key
cli(['card','delete',str(cB),'--reason','again','--db',DB], htok)
r=run(['card','upsert','dev','B-1','--title','Revived B','--expect-version','4','--db',DB,'--json'], atok)
assert r.returncode==3 and json.loads(r.stdout)['code']=='NotFound', (r.returncode,r.stdout)
# MCP resources board and card
mcp_in='\n'.join([
 json.dumps({'jsonrpc':'2.0','id':1,'method':'resources/read','params':{'uri':'todo://board/morning-plate/compact'}}),
 json.dumps({'jsonrpc':'2.0','id':2,'method':'resources/read','params':{'uri':'todo://card/1'}}),
 json.dumps({'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'card_get','arguments':{'id':1}}})])+'\n'
mp=run(['mcp','--db',DB], atok, mcp_in)
assert mp.returncode==0, (mp.returncode,mp.stdout,mp.stderr)
lines=[json.loads(l) for l in mp.stdout.strip().split('\n') if l.strip()]
assert 'morning-plate' in lines[0]['result']['contents'][0]['text'], lines[0]
assert '"id":1' in lines[1]['result']['contents'][0]['text'], lines[1]
# token precedence: --token-file beats TODO_TOKEN
tokfile=ROOT+'/.tmp/human.tok'; open(tokfile,'w').write(htok+'\n')
r=run(['board','ls','--token-file',tokfile,'--db',DB,'--json'], env_extra={'TODO_TOKEN':atok})
assert r.returncode==0, (r.returncode,r.stdout,r.stderr)
bl=json.loads(r.stdout)
assert len(bl)==2, len(bl)
# rollback dry-run returns RollbackReport
rb=cli(['rollback','--actor','agent:ag','--since','15m','--dry-run','--db',DB], htok)
assert rb['dry_run'] is True and 'affected' in rb, rb
# Mock Vikunja migration
class VK(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self):
        if self.headers.get('Authorization')!='Bearer vk-secret':
            self.send_response(401); self.end_headers(); return
        u=urllib.parse.urlparse(self.path); path=u.path; q=urllib.parse.parse_qs(u.query)
        page=int(q.get('page',['1'])[0])
        data=[]
        if page==1:
            if path=='/api/v2/projects': data=[{'id':13,'title':'Morning Plate'},{'id':8,'title':'Applications'}]
            elif path=='/api/v2/labels': data=[{'id':1,'title':'outreach','hex_color':'3b82f6'}]
            elif path=='/api/v2/projects/13/views': data=[{'id':60,'view_kind':'kanban'}]
            elif path=='/api/v2/projects/13/views/60/buckets': data=[{'id':69,'title':'Today','position':100},{'id':71,'title':'Done','position':200},{'id':72,'title':'Replied','position':300}]
            elif path=='/api/v2/projects/13/views/60/buckets/tasks': data=[{'id':69,'tasks':[{'id':388}]}]
            elif path=='/api/v2/projects/13/tasks':
                data=[{'id':388,'title':'[D-001] Mollie — Senior Backend Engineer','description':'Body here\n- [ ] Sent Touch 1\n','done':False,'bucket_id':0,'labels':[{'id':1}],'due_date':''},
                      {'id':389,'title':'[WEEKLY 2026-W52] Weekly','description':'Report','done':True,'bucket_id':0,'labels':[],'due_date':'0001-01-01T00:00:00Z'},
                      {'id':390,'title':'Orphan','description':'No bucket','done':False,'bucket_id':0,'labels':[],'due_date':''}]
            elif path=='/api/v2/tasks/388/comments': data=[{'id':7,'comment':'migrated comment'}]
            elif path=='/api/v2/tasks/389/comments' or path=='/api/v2/tasks/390/comments': data=[]
        body=json.dumps(data).encode()
        self.send_response(200); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
srv=http.server.ThreadingHTTPServer(('127.0.0.1',18099), VK)
th=threading.Thread(target=srv.serve_forever, daemon=True); th.start()
vkf=ROOT+'/.tmp/vk-token.json'; open(vkf,'w').write(json.dumps({'token':'vk-secret'}))
# bad vikunja token -> AuthFailed exit 2
badtok=ROOT+'/.tmp/vk-bad.json'; open(badtok,'w').write('wrong')
r=run(['migrate-vikunja','--from','http://127.0.0.1:18099/api/v2','--token-file',badtok,'--db',DB,'--json'], htok)
assert r.returncode==2 and json.loads(r.stdout)['code']=='AuthFailed', (r.returncode,r.stdout,r.stderr)
# dry run
dry=cli(['migrate-vikunja','--from','http://127.0.0.1:18099/api/v2','--token-file',vkf,'--exclude-project','8','--dry-run','--db',DB], htok)
assert dry['boards']==1 and dry['columns']==3 and dry['cards']==3 and dry['orphans_repaired']==1 and dry['comments']==1 and dry['skipped_projects']==1 and dry['dry_run'] is True, dry
# live
live=cli(['migrate-vikunja','--from','http://127.0.0.1:18099/api/v2','--token-file',vkf,'--exclude-project','8','--db',DB], htok)
assert live['cards']==3 and live['comments']==1 and live['dry_run'] is False, live
snap=cli(['card','ls','morning-plate','--include-done','--db',DB], htok)
keys={c['external_key'] for c in snap['cards']}
assert {'D-001','WEEKLY 2026-W52','VIKUNJA:390'} <= keys, keys
assert snap['board']['policy']=='Outreach', snap['board']
# comments exist
first=[c for c in snap['cards'] if c['external_key']=='D-001'][0]
det=cli(['card','show',str(first['id']),'--db',DB], htok)
assert any(c['body_md']=='migrated comment' for c in det['comments']), det['comments']
assert any(t['name']=='outreach' for t in det['card']['tags']), det['card']['tags']
# rerun idempotent
live2=cli(['migrate-vikunja','--from','http://127.0.0.1:18099/api/v2','--token-file',vkf,'--exclude-project','8','--db',DB], htok)
snap2=cli(['card','ls','morning-plate','--include-done','--db',DB], htok)
assert len(snap2['cards'])==len(snap['cards'])+0, (len(snap['cards']),len(snap2['cards']))
srv.shutdown()
print('ALL ADV3 CHECKS PASSED')
