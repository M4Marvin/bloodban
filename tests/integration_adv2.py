import json, subprocess, os, sys, time, signal, urllib.request, urllib.error
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.abspath(__file__))); BIN=ROOT+'/bin/todo'; DB=ROOT+'/.tmp/adv2.db'; os.makedirs(ROOT+'/.tmp', exist_ok=True)
for suf in ['', '-wal', '-shm']:
    try: os.remove(DB+suf)
    except FileNotFoundError: pass
def run(args, tok=None, input_data=None):
    env=os.environ.copy()
    if tok: env['TODO_TOKEN']=tok
    return subprocess.run([BIN]+args, capture_output=True, text=True, env=env, input=input_data)
def jrun(args, tok=None, input_data=None):
    p=run(args+['--json'], tok, input_data)
    try: out=json.loads(p.stdout)
    except Exception: out=None
    return p.returncode, out, p.stdout, p.stderr
H=jrun(['token','create','marvin','--actor','human','--caps','read,write,move,claim,comment,delete,admin','--db',DB])
assert H[0]==0, H
htok=H[1]['token']; assert H[1]['actor_id']=='human:marvin', H[1]
A=jrun(['token','create','ag','--actor','agent','--boards','dev,morning-plate','--caps','read,write,move,claim,comment','--max-writes-per-min','100','--db',DB], htok)
assert A[0]==0, A
atok=A[1]['token']
A2=jrun(['token','create','ag2','--actor','agent','--boards','dev','--caps','read,write,move,claim,comment','--max-writes-per-min','100','--db',DB], htok)
a2tok=A2[1]['token']
def cli(args, tok=None, input_data=None, expect=0):
    rc,out,so,se=jrun(args, tok, input_data)
    if rc!=expect:
        print('FAIL', args, 'rc', rc, 'expect', expect, 'out', so[:500], 'err', se[:500]); raise SystemExit(1)
    return out
# boards
cli(['board','ensure','dev','--title','Dev','--db',DB,'--col','todo:To-Do:active:default','--col','doing:Doing:in_progress','--col','done:Done:done'], htok)
cli(['board','ensure','morning-plate','--title','Morning Plate','--policy','outreach','--wip-limit','3','--human-only-col','done','--human-only-col','replied','--db',DB,'--col','today:Today:active:default','--col','follow-up:Follow-Up:waiting','--col','replied:Replied:replied','--col','not-now:Not Now:parked','--col','done:Done:done'], htok)
# outreach invalid push
meta={'company':'Mollie','role':'Senior Backend Engineer','contact_name':'Priya Sharma','contact_url':'https://linkedin.com/in/priya','contact_email':'','size_band':'midsize','channel':'eu_direct','region':'EU'}
body='#### LinkedIn Connect Note\n```text\nHi Priya, saw your move to Amsterdam. Built Rust deploy tools. Mind a quick question?\n```\n\n#### After-Accept DM\n```text\nThanks for connecting. Would a referral make sense?\n```\n'
items=[{'external_id':'D-001','title':'Mollie — Senior Backend Engineer','bucket':'today','body':body,'steps':['Sent Touch 1'],'labels':['outreach'],'meta':meta},
       {'external_id':'D-002','title':'Acme — Senior Backend Engineer','bucket':'today','body':body,'steps':['Sent Touch 1'],'labels':['outreach'],'meta':meta},
       {'external_id':'D-003','title':'Beta — Senior Backend Engineer','bucket':'today','body':body,'steps':['Sent Touch 1'],'labels':['outreach'],'meta':meta}]
bad=[{'external_id':'D-000','title':'BigCo — Staff Engineer','bucket':'today','body':body,'meta':meta}]
r=run(['outreach','push','--project','morning-plate','--file','-','--db',DB,'--json'], atok, json.dumps(bad))
assert r.returncode==4 and json.loads(r.stdout)['code']=='GateRejected', (r.returncode,r.stdout,r.stderr)
out=cli(['outreach','push','--project','morning-plate','--file','-','--preserve-order','--db',DB], atok, json.dumps(items))
assert len(out)==3 and out[0]['external_id']=='D-001' and out[0]['action']=='created', out
snap=cli(['card','ls','morning-plate','--include-done','--db',DB], atok)
assert [c['external_key'] for c in snap['cards']]==['D-001','D-002','D-003'], [c['external_key'] for c in snap['cards']]
# idempotent push
out2=cli(['outreach','push','--project','morning-plate','--file','-','--preserve-order','--db',DB], atok, json.dumps(items))
assert all(o['action']=='exists' for o in out2), out2
# sync/status
sync=cli(['outreach','sync','--project','morning-plate','--db',DB], atok)
assert len(sync)==3 and sync[2]['bucket_title']=='today' and not sync[2]['done'], sync
st=cli(['outreach','status','--project','morning-plate','--db',DB], atok)
assert st['total']==3, st
due=cli(['outreach','due','--sent','2026-12-24','--offset','4','--region','EU','--db',DB], htok)
assert due['followup_date']=='2027-01-05', due
open(ROOT+'/.tmp/card.md','w').write(body)
g=run(['outreach','gate',ROOT+'/.tmp/card.md','--title','Mollie — Senior Backend Engineer','--meta',json.dumps(meta),'--db',DB,'--json'], htok)
assert g.returncode==0 and json.loads(g.stdout)['ok'], (g.returncode,g.stdout,g.stderr)
gb=run(['outreach','gate',ROOT+'/.tmp/card.md','--title','Mollie — Staff Engineer','--db',DB,'--json'], htok)
assert gb.returncode==4, (gb.returncode,gb.stdout,gb.stderr)
# copy block
cb=run(['card','show','1','--copy-block','0','--db',DB], atok)
assert cb.returncode==0 and cb.stdout.strip()=='Hi Priya, saw your move to Amsterdam. Built Rust deploy tools. Mind a quick question?', (cb.returncode,cb.stdout,cb.stderr)
# full card ls
full=cli(['card','ls','morning-plate','--full','--include-done','--db',DB], atok)
assert full[0]['card']['body_md'].startswith(body) and '- [ ] Sent Touch 1' in full[0]['card']['body_md'], full[0]
# dry run purity
before=cli(['card','show','1','--db',DB], atok)
dr=cli(['card','move','1','--to','done','--dry-run','--db',DB], atok)
assert dr['method']=='POST' and 'redacted' in dr['headers'] and atok not in json.dumps(dr), dr
after=cli(['card','show','1','--db',DB], atok)
assert before['card']['version']==after['card']['version'] and after['column_slug']=='today', (before,after)
# deps + claim_next + human lease override
cA=cli(['card','upsert','dev','A-1','--title','Task A','--body','a','--db',DB], atok)['card']['card']['id']
cB=cli(['card','upsert','dev','B-1','--title','Task B','--body','b','--db',DB], atok)['card']['card']['id']
cli(['card','dep',str(cB),'--blocked-by',str(cA),'--db',DB], atok)
nxt=cli(['next','--board','dev','--db',DB], atok)
assert nxt['card']['card']['id']==cA, nxt
# second agent cannot patch leased task
v=nxt['card']['card']['version']
r2=run(['card','patch',str(cA),'--expect-version',str(v),'--title','hijack','--db',DB,'--json'], a2tok)
assert r2.returncode==6 and json.loads(r2.stdout)['code']=='LeaseHeld', (r2.returncode,r2.stdout)
# human moves A done overriding lease
moved=cli(['card','move',str(cA),'--to','done','--db',DB], htok)
assert moved['closed_at'] is not None and moved['claim_actor'] is None, moved
nxt2=cli(['next','--board','dev','--db',DB], atok)
assert nxt2['card']['card']['id']==cB, nxt2
# human patch B while agent holds lease -> clears claim; stale agent patch conflicts
v2=nxt2['card']['card']['version']
hp=cli(['card','patch',str(cB),'--expect-version',str(v2),'--title','Human Edit','--db',DB], htok)
assert hp['claim_actor'] is None, hp
r3=run(['card','patch',str(cB),'--expect-version',str(v2),'--star','--db',DB,'--json'], atok)
assert r3.returncode==6 and json.loads(r3.stdout)['code']=='Conflict', (r3.returncode,r3.stdout)
# undo event: list events and undo last patched for B
evs=cli(['events','dev','--since-id','0','--limit','200','--db',DB], htok)
ev=[e for e in evs if e['kind']=='patched' and e['card_id']==cB][-1]
ur=cli(['undo',str(ev['id']),'--db',DB], htok)
assert ur['restored_version']>ev['after_version'], ur
# scoped list_boards: agent2 only dev
boards=cli(['board','ls','--db',DB], a2tok)
assert [b['board']['slug'] for b in boards]==['dev'], boards
# remote CLI via HTTP
port=18015
srv=subprocess.Popen([BIN,'serve','--db',DB,'--listen',f'127.0.0.1:{port}'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
time.sleep(1.0)
try:
    rem=cli(['board','ls','--api-url',f'http://127.0.0.1:{port}','--db',DB], htok)
    assert len(rem)==2, rem
    rr=run(['card','show','1','--api-url',f'http://127.0.0.1:{port}','--json'], atok)
    assert rr.returncode==0 and json.loads(rr.stdout)['card']['id']==1, (rr.returncode,rr.stdout,rr.stderr)
    # MCP over stdio (local)
    mcp_in='\n'.join([
      json.dumps({'jsonrpc':'2.0','id':1,'method':'initialize','params':{}}),
      json.dumps({'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'board_list','arguments':{}}}),
      json.dumps({'jsonrpc':'2.0','id':3,'method':'resources/read','params':{'uri':'todo://card/1'}}),
      json.dumps({'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'card_get','arguments':{'id':1}}})])+'\n'
    mp=run(['mcp','--db',DB], atok, mcp_in)
    assert mp.returncode==0, (mp.returncode,mp.stdout,mp.stderr)
    lines=[json.loads(l) for l in mp.stdout.strip().split('\n') if l.strip()]
    assert lines[0]['result']['protocolVersion']=='2025-06-18', lines[0]
    assert atok not in mp.stdout and atok not in mp.stderr
    tools_text=lines[1]['result']['content'][0]['text']
    assert 'morning-plate' in tools_text, tools_text[:200]
    # MCP refuses without token
    mp2=run(['mcp','--db',DB], None, '{"jsonrpc":"2.0","id":1,"method":"ping"}\n')
    assert mp2.returncode==2, (mp2.returncode,mp2.stdout,mp2.stderr)
    # MCP refuses human token without override
    mp3=run(['mcp','--db',DB], htok, '{"jsonrpc":"2.0","id":1,"method":"ping"}\n')
    assert mp3.returncode==2, (mp3.returncode,mp3.stdout,mp3.stderr)
finally:
    srv.send_signal(signal.SIGTERM)
    try: srv.wait(timeout=3)
    except Exception: srv.kill()
print('ALL ADV2 CHECKS PASSED')
