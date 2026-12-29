import http.client
import json
import os
import socket
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, 'bin', 'todo')
DB = os.path.join(ROOT, '.tmp', 'web_auth.db')
WEB_DIST = os.path.join(ROOT, 'web', 'dist')
os.makedirs(os.path.join(ROOT, '.tmp'), exist_ok=True)

for suf in ['', '-wal', '-shm']:
    try:
        os.remove(DB + suf)
    except FileNotFoundError:
        pass

if not os.path.exists(os.path.join(WEB_DIST, 'index.html')):
    subprocess.run(['./scripts/build-web.sh'], cwd=ROOT, check=True)


def clean_env(tok=None):
    env = os.environ.copy()
    for k in ('TODO_TOKEN', 'TODO_TOKEN_FILE', 'TODO_API_URL', 'TODO_TRANSPORT', 'TODO_DB', 'TODO_RUN_ID'):
        env.pop(k, None)
    env['TODO_API_URL'] = ''
    if tok:
        env['TODO_TOKEN'] = tok
    return env


def cli(args, tok=None):
    p = subprocess.run([BIN] + args + ['--json'], cwd=ROOT, env=clean_env(tok), capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        raise AssertionError('cli failed: %r rc=%s out=%s err=%s' % (args, p.returncode, p.stdout[:1000], p.stderr[:500]))
    return json.loads(p.stdout)


def create_token(name, actor, caps, boards=None, tok=None):
    args = ['token', 'create', name, '--actor', actor, '--caps', caps, '--db', DB]
    if boards is not None:
        args += ['--boards', boards]
    return cli(args, tok)['token']


htok = create_token('marvin', 'human', 'read,write,move,claim,comment,delete,admin')
agtok = create_token('ag', 'agent', 'read,write,move,claim,comment,delete', boards='dev', tok=htok)

cli(['board', 'ensure', 'dev', '--title', 'Dev', '--db', DB,
     '--col', 'todo:To-Do:active:default', '--col', 'done:Done:done'], htok)
created = cli(['card', 'upsert', 'dev', 'WEB-1', '--title', 'Web card', '--body', 'body', '--db', DB], htok)
card_id = created['card']['card']['id']

sock = socket.socket()
sock.bind(('127.0.0.1', 0))
port = sock.getsockname()[1]
sock.close()

server_log = os.path.join(ROOT, '.tmp', 'web_auth_server.log')
logf = open(server_log, 'w')
srv = subprocess.Popen(
    [BIN, 'serve', '--db', DB, '--listen', '127.0.0.1:%d' % port, '--web-dir', 'web/dist'],
    cwd=ROOT, stdout=logf, stderr=subprocess.STDOUT, text=True,
)


def call(method, path, headers=None, body=None, token=None):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=15)
    hdrs = dict(headers or {})
    if token:
        hdrs['Authorization'] = 'Bearer ' + token
    data = None
    if body is not None:
        data = body.encode('utf-8') if isinstance(body, str) else body
        hdrs.setdefault('Content-Type', 'application/json')
    conn.request(method, path, body=data, headers=hdrs)
    resp = conn.getresponse()
    raw = resp.read()
    status = resp.status
    hdr_list = resp.getheaders()
    conn.close()
    return status, hdr_list, raw.decode('utf-8', errors='replace')


def hget(hdrs, name):
    for k, v in hdrs:
        if k.lower() == name.lower():
            return v
    return None


def hhas(hdrs, name):
    return hget(hdrs, name) is not None


def hlist(hdrs, name):
    return [v for k, v in hdrs if k.lower() == name.lower()]


def body_json(raw):
    try:
        return json.loads(raw)
    except Exception as exc:
        raise AssertionError('expected JSON body, got %r (%s)' % (raw[:300], exc))


try:
    ready = False
    for _ in range(80):
        try:
            st, _, _ = call('GET', '/api/health')
            if st == 200:
                ready = True
                break
        except Exception:
            pass
        time.sleep(0.1)
    if not ready:
        raise AssertionError('server did not start; log=%s' % open(server_log).read()[:2000])

    # 1. unauth /api/auth/me -> 401
    st, hdrs, raw = call('GET', '/api/auth/me')
    assert st == 401, (st, raw)

    # 2. bad token session -> 401
    st, hdrs, raw = call('POST', '/api/auth/session', body=json.dumps({'token': 'todo_tok_bogus'}))
    assert st == 401 and not hhas(hdrs, 'set-cookie'), (st, hdrs, raw)

    # 3. agent token session -> 403, no cookie
    st, hdrs, raw = call('POST', '/api/auth/session', body=json.dumps({'token': agtok}))
    assert st == 403 and not hhas(hdrs, 'set-cookie'), (st, hdrs, raw)
    assert body_json(raw).get('code') == 'PolicyDenied', raw

    # 4. human token session -> 200 + HttpOnly / SameSite=Lax (no Secure on plain http)
    st, hdrs, raw = call('POST', '/api/auth/session', body=json.dumps({'token': htok}))
    assert st == 200, (st, raw)
    info = body_json(raw)
    assert info.get('actor_id') == 'human:marvin' and info.get('is_human') is True, info
    sc = hget(hdrs, 'set-cookie')
    assert sc is not None, hdrs
    assert 'todo_session=' + htok in sc, sc
    assert 'HttpOnly' in sc and 'SameSite=Lax' in sc and 'Path=/' in sc and 'Max-Age=2592000' in sc, sc
    assert 'Secure' not in sc, sc

    # 5. X-Forwarded-Proto: https -> Secure
    st, hdrs, raw = call('POST', '/api/auth/session', body=json.dumps({'token': htok}),
                         headers={'X-Forwarded-Proto': 'HTTPS'})
    assert st == 200, (st, raw)
    sc = hget(hdrs, 'set-cookie') or ''
    assert 'Secure' in sc, sc

    cookie_h = {'Cookie': 'todo_session=' + htok}

    # 6. cookie GET /api/auth/me, /api/inbox, /api/boards -> 200
    st, hdrs, raw = call('GET', '/api/auth/me', headers=cookie_h)
    assert st == 200, ('/api/auth/me', st, raw)
    me = body_json(raw)
    assert me.get('actor_id') == 'human:marvin' and me.get('is_human') is True, me
    for path in ('/api/inbox', '/api/boards'):
        st, hdrs, raw = call('GET', path, headers=cookie_h)
        assert st == 200, (path, st, raw)
        body_json(raw)

    patch_body = json.dumps({'title': 'Cookie check'})

    # 7. cookie PATCH without Origin/Sec-Fetch-Site -> 403 CSRF
    st, hdrs, raw = call('PATCH', '/api/cards/%d' % card_id, headers=cookie_h, body=patch_body)
    assert st == 403, (st, raw)
    err = body_json(raw)
    assert err.get('code') == 'PolicyDenied' and 'CSRF' in err.get('message', '').upper(), err

    # 8. cookie PATCH with evil Origin / cross-site -> 403
    st, hdrs, raw = call('PATCH', '/api/cards/%d' % card_id,
                         headers={'Cookie': 'todo_session=' + htok, 'Origin': 'http://evil.example'},
                         body=patch_body)
    assert st == 403, (st, raw)
    st, hdrs, raw = call('PATCH', '/api/cards/%d' % card_id,
                         headers={'Cookie': 'todo_session=' + htok, 'Sec-Fetch-Site': 'cross-site'},
                         body=patch_body)
    assert st == 403, (st, raw)

    # 9. cookie PATCH with Sec-Fetch-Site: same-origin -> 200
    st, hdrs, raw = call('PATCH', '/api/cards/%d' % card_id,
                         headers={'Cookie': 'todo_session=' + htok, 'Sec-Fetch-Site': 'same-origin'},
                         body=json.dumps({'title': 'Cookie same-origin'}))
    assert st == 200, (st, raw)

    # 10. cookie PATCH with matching Origin -> 200
    st, hdrs, raw = call('PATCH', '/api/cards/%d' % card_id,
                         headers={'Cookie': 'todo_session=' + htok, 'Origin': 'http://127.0.0.1:%d' % port},
                         body=json.dumps({'title': 'Cookie origin'}))
    assert st == 200, (st, raw)

    # 11. Bearer PATCH without Origin -> 200
    st, hdrs, raw = call('PATCH', '/api/cards/%d' % card_id, token=htok,
                         body=json.dumps({'title': 'Bearer patch'}))
    assert st == 200, (st, raw)

    # 12. revoked token cookie -> immediate 401
    cli(['token', 'revoke', 'marvin', '--db', DB], htok)
    st, hdrs, raw = call('GET', '/api/auth/me', headers=cookie_h)
    assert st == 401, (st, raw)

    # 13. logout clears cookie
    st, hdrs, raw = call('POST', '/api/auth/logout',
                         headers={'Cookie': 'todo_session=' + htok, 'Sec-Fetch-Site': 'same-origin'})
    assert st == 200 and body_json(raw).get('ok') is True, (st, raw)
    sc = hget(hdrs, 'set-cookie') or ''
    assert 'todo_session=;' in sc and 'Max-Age=0' in sc and 'Path=/' in sc and 'HttpOnly' in sc and 'SameSite=Lax' in sc, sc

    # 14. GET /, /inbox, /boards/dev -> 200 HTML with CSP + nosniff + no-cache
    for path in ('/', '/inbox', '/boards/dev'):
        st, hdrs, raw = call('GET', path)
        assert st == 200, (path, st, raw[:300])
        ctype = (hget(hdrs, 'content-type') or '').lower()
        assert 'text/html' in ctype, (path, ctype)
        csp = hget(hdrs, 'content-security-policy') or ''
        assert 'wasm-unsafe-eval' in csp, (path, csp)
        assert (hget(hdrs, 'x-content-type-options') or '').lower() == 'nosniff', hdrs
        assert 'no-cache' in (hget(hdrs, 'cache-control') or '').lower(), hdrs
        assert '<html' in raw.lower() or '<!doctype html' in raw.lower(), raw[:100]

    # 15. GET /assets/*.wasm and *.js -> 200 immutable + right Content-Type
    assets = os.listdir(os.path.join(WEB_DIST, 'assets'))
    wasm_name = next((f for f in assets if f.endswith('.wasm')), None)
    js_name = next((f for f in assets if f.endswith('.js')), None)
    assert wasm_name and js_name, assets
    st, hdrs, raw = call('GET', '/assets/' + wasm_name)
    assert st == 200, (st, wasm_name)
    assert (hget(hdrs, 'content-type') or '').lower().startswith('application/wasm'), hdrs
    cc = hget(hdrs, 'cache-control') or ''
    assert 'immutable' in cc and 'max-age=31536000' in cc, cc
    assert (hget(hdrs, 'x-content-type-options') or '').lower() == 'nosniff', hdrs
    st, hdrs, raw = call('GET', '/assets/' + js_name)
    assert st == 200, (st, js_name)
    ct = (hget(hdrs, 'content-type') or '').lower()
    assert ct.startswith('text/javascript') and 'charset=utf-8' in ct, ct
    cc = hget(hdrs, 'cache-control') or ''
    assert 'immutable' in cc and 'max-age=31536000' in cc, cc

    # 16. GET /assets/missing.js -> 404 (not HTML)
    st, hdrs, raw = call('GET', '/assets/missing.js')
    assert st == 404, (st, raw)
    assert '<html' not in raw.lower(), raw[:200]

    # 17. GET /api/missing -> JSON 404 (not HTML)
    st, hdrs, raw = call('GET', '/api/missing')
    assert st == 404, (st, raw)
    assert (hget(hdrs, 'content-type') or '').lower().startswith('application/json'), hdrs
    assert body_json(raw).get('code') == 'NotFound', raw
    assert '<html' not in raw.lower(), raw[:200]

    # 18. PUT /api/cards/1 -> 405
    st, hdrs, raw = call('PUT', '/api/cards/%d' % card_id, body=json.dumps({'title': 'nope'}), token=htok)
    assert st == 405, (st, raw)

    # 19. path traversal rejected
    st, hdrs, raw = call('GET', '/assets/../../workspace.blood')
    assert st in (400, 403, 404), (st, raw)
    assert '<html' not in raw.lower(), raw[:200]

    print('integration_web_auth: OK (19 checks)')
finally:
    srv.terminate()
    try:
        srv.wait(timeout=5)
    except subprocess.TimeoutExpired:
        srv.kill()
    logf.close()
