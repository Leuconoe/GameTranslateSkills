"""Shared Eden-MCP tooling for runtime QA (one file, four subcommands). Run with the eden-mcp venv python:
  PY=D:\\workspace\\____personal____\\eden-mcp\\.venv\\Scripts\\python.exe

  broker  <workdir> [log]                      long-lived eden-mcp stdio client; serves <workdir>/q -> <workdir>/r
  call    <workdir> <tool> <json|@file> [timeout_s]   enqueue one MCP call, wait, print "<id> <result json (truncated)>"
  step    <workdir> <sid> <capdir> <name> [ops...]    input ops then a screenshot -> <capdir>/<NN>_<name>.png
          ops: A B X Y UP DOWN LEFT RIGHT PLUS MINUS L R ZL ZR | hBTN (hold 1 s) | wNNNN (wait ms) | tX,Y (touch, 1920x1080)
  session <workdir> <sid> <tid>                 re-register the session after a broker restart (call once before step)
          step prints SAME_SCREEN when the capture is identical to the previous one: stop repeating that input.
  route   <workdir> <sid> <capdir> <ROUTE.json> [from_name]   replay a recorded route (list of {name, ops}) via step
  record  <ROUTE.json> <name> [ops...]          append one step to the route (record while exploring, replay on re-QA)
  publish <tid> <sid> <candidate_dir> <prefix> <tag> <retire_dir>
          candidate_dir holds romfs/ and optionally exefs/. Real copies into <load>/<tid>/.staging_<name>, hash-checked,
          every other entry for this TID moved to <retire_dir>, then an atomic rename. Asserts exactly one entry. No deletes.

Env overrides: MCP_COMMAND (JSON argv; broker/call then serve any stdio MCP server, e.g. ryubing-mcp), EDEN_MCP_EXE, EDEN_CONFIG_FILE, EDEN_SESSIONS_ROOT, EDEN_MAX_SESSIONS (default 8), HOLD (button ms).
The broker writes <workdir>/r/READY.json when connected. Other request writers must write q/<id>.tmp then rename to
q/<id>.json; the broker retries locked/partial files with backoff and quarantines a still-unreadable one as .bad
(with an isError result) instead of exiting. Stop the broker with: call <workdir> __quit__ {}.
Stop a game with eden_stop (not eden_stop_session) so the session stays registered.
Logs: eden_get_logs takes tail_lines (1..2000) and contains / minimum_level; there is no `lines` argument.
Software keyboard applet (name entry): while it is open the render-surface screenshot fails/times out, and pad/touch ops
do not reach it. A stale ROUTE.json (recorded on another build or save state) can open it by pressing A on a name field.
Workaround: capture with PrintWindow on the owned Eden PID's top-level window, type with WM_CHAR posted to that window,
confirm/close, then return to step captures. A screenshot timeout here is not a crash or localization FAIL.
"""
import asyncio, base64, hashlib, json, os, shutil, sys, time
from pathlib import Path

EXE = os.environ.get('EDEN_MCP_EXE', r'D:\workspace\____personal____\eden-mcp\.venv\Scripts\eden-mcp.exe')
CONFIG = os.environ.get('EDEN_CONFIG_FILE', r'E:\NSW\_tools\Eden\mcp-v0.4.0\eden-mcp.toml')
SESSIONS = Path(os.environ.get('EDEN_SESSIONS_ROOT', r'E:\NSW\_tools\Eden\mcp-v0.4.0\sessions'))
BTN = {'UP': 'DPadUp', 'DOWN': 'DPadDown', 'LEFT': 'DPadLeft', 'RIGHT': 'DPadRight', 'PLUS': 'Plus', 'MINUS': 'Minus'}
TRANSIENT = (PermissionError, json.JSONDecodeError, UnicodeDecodeError, FileNotFoundError, OSError)
MAX_TRIES = 40  # per request file; backoff 0.2 s doubling to 5 s => ~2.5 min before quarantine


def _write_atomic(p, text, tries=20):
    """Write <p>.tmp then rename onto p; retry the rename while another process holds p (Windows sharing)."""
    p = Path(p); tmp = p.with_suffix('.tmp')
    tmp.write_text(text, encoding='utf-8')
    for k in range(tries):
        try:
            return tmp.replace(p)
        except PermissionError:
            if k == tries - 1: raise
            time.sleep(min(0.05 * 2 ** k, 1.0))


def _read_json(p, tries=20):
    """json.loads(p) retrying PermissionError / partial JSON (writer still flushing)."""
    for k in range(tries):
        try:
            return json.loads(Path(p).read_text(encoding='utf-8'))
        except TRANSIENT:
            if k == tries - 1: raise
            time.sleep(min(0.05 * 2 ** k, 1.0))


def _take(f, state, now=None):
    """Broker side: read + claim one queued request. Returns the request dict, or None to retry later.
    Transient errors (file still being written / locked) back off per file; after MAX_TRIES the file is renamed to
    .bad and an error result is written so the caller does not hang. Never raises."""
    now = time.time() if now is None else now
    tries, due = state.get(f.name, (0, 0.0))
    if now < due:
        return None
    try:
        req = json.loads(f.read_text(encoding='utf-8'))
        if not isinstance(req, dict) or 'tool' not in req: raise json.JSONDecodeError('no tool key', '', 0)
        f.replace(f.with_suffix('.taken'))  # keep the request (no deletes); never re-read
        state.pop(f.name, None)
        return req
    except TRANSIENT as e:
        tries += 1
        if tries < MAX_TRIES:
            state[f.name] = (tries, now + min(0.2 * 2 ** (tries - 1), 5.0))
            return None
        state.pop(f.name, None)
        try:
            f.replace(f.with_suffix('.bad'))
            _write_atomic(f.parent.parent / 'r' / f'{f.stem}.json', json.dumps(dict(isError=True, exception=f'unreadable request: {e!r}')))
        except OSError as e2:
            print(f'quarantine failed {f}: {e2!r}', file=sys.stderr)
            state[f.name] = (tries, now + 5.0)
        return None


def broker(workdir, log=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    d = Path(workdir); q, r = d / 'q', d / 'r'; q.mkdir(parents=True, exist_ok=True); r.mkdir(exist_ok=True)
    logf = open(log or d / 'broker.log', 'a', encoding='utf-8', buffering=1)
    sys.stdout = sys.stderr = logf
    env = dict(os.environ, EDEN_CONFIG_FILE=CONFIG, EDEN_MAX_SESSIONS=os.environ.get('EDEN_MAX_SESSIONS', '8'))

    async def main():
        # MCP_COMMAND (JSON list) reuses this broker for another stdio MCP server, e.g. ryubing-mcp:
        # MCP_COMMAND='["node","D:/workspace/____personal____/ryubing-mcp/dist/index.js"]' RYUBING_MCP_CONFIG=<json>
        cmd = json.loads(os.environ['MCP_COMMAND']) if os.environ.get('MCP_COMMAND') else [EXE]
        async with stdio_client(StdioServerParameters(command=cmd[0], args=cmd[1:], env=env), errlog=logf) as (rd, wr):
            async with ClientSession(rd, wr) as s:
                await s.initialize()
                tools = (await s.list_tools()).tools
                (r / 'READY.json').write_text(json.dumps({t.name: t.inputSchema for t in tools}, indent=1))
                state = {}
                while True:
                    for f in sorted(q.glob('*.json')):
                        n = f.stem; req = _take(f, state)
                        if req is None:
                            continue
                        if req['tool'] == '__quit__':
                            return
                        try:
                            res = await s.call_tool(req['tool'], req.get('args', {}))
                            out = dict(isError=res.isError, text=[], images=[])
                            for k, c in enumerate(res.content):
                                if c.type == 'text': out['text'].append(c.text)
                                elif c.type == 'image':
                                    p = r / f'{n}_{k}.png'; p.write_bytes(base64.b64decode(c.data)); out['images'].append(str(p))
                            if res.structuredContent is not None: out['structured'] = res.structuredContent
                        except Exception as e:
                            out = dict(isError=True, exception=repr(e))
                        try:
                            _write_atomic(r / f'{n}.json', json.dumps(out, ensure_ascii=False, indent=1))
                        except OSError as e:  # never let a result write take the session down
                            print(f'result write failed {n}: {e!r}', file=logf)
                    await asyncio.sleep(0.2)
    asyncio.run(main())


def call(workdir, tool, args, timeout=300):
    d = Path(workdir); q, r = d / 'q', d / 'r'
    n = f'{time.time_ns():020d}'
    _write_atomic(q / f'{n}.json', json.dumps(dict(tool=tool, args=args)))
    if tool == '__quit__':
        return n, {}
    dl = time.time() + timeout
    while not (r / f'{n}.json').exists():
        if time.time() > dl: raise TimeoutError(f'timeout waiting {n}')
        time.sleep(0.3)
    return n, _read_json(r / f'{n}.json')


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        q = Path(d) / 'q'; q.mkdir(); (Path(d) / 'r').mkdir(); st = {}
        f = q / '1.json'; f.write_text('{"tool": "x", "ar', encoding='utf-8')  # writer still flushing
        assert _take(f, st, now=0) is None and st['1.json'][0] == 1 and f.exists()
        assert _take(f, st, now=0.1) is None and st['1.json'][0] == 1  # backing off, not re-read
        orig = Path.read_text
        Path.read_text = lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, 'locked'))
        try:
            assert _take(f, st, now=1) is None and st['1.json'][0] == 2
        finally:
            Path.read_text = orig
        f.write_text('{"tool": "x", "args": {}}', encoding='utf-8')
        assert _take(f, st, now=10) == {'tool': 'x', 'args': {}} and not f.exists() and (q / '1.taken').exists() and not st
        g = q / '2.json'; g.write_text('garbage', encoding='utf-8')
        for k in range(MAX_TRIES): _take(g, st, now=1000 * (k + 1))
        assert (q / '2.bad').exists() and not g.exists() and _read_json(Path(d) / 'r' / '2.json')['isError']
        _write_atomic(q / '3.json', '{"tool": "y"}')
        assert _read_json(q / '3.json') == {'tool': 'y'} and not list(q.glob('*.tmp'))
    print('selftest ok')


def ops_to_steps(ops, hold_ms=90):
    steps = []
    for o in ops:
        if o.startswith('w') and o[1:].isdigit(): steps.append(dict(op='wait', duration_ms=int(o[1:])))
        elif o.startswith('t') and ',' in o:
            x, y = map(int, o[1:].split(',')); steps.append(dict(op='touch', x=x, y=y, action='tap', source_width=1920, source_height=1080))
        elif o.startswith('h') and len(o) > 1:
            steps += [dict(op='button', button=BTN.get(o[1:], o[1:]), action='tap', hold_ms=1000), dict(op='wait', duration_ms=700)]
        else:
            steps += [dict(op='button', button=BTN.get(o, o), action='tap', hold_ms=hold_ms), dict(op='wait', duration_ms=700)]
    return steps


def step(workdir, sid, capdir, name, ops):
    steps = ops_to_steps(ops, int(os.environ.get('HOLD', '90')))
    if steps:
        _, res = call(workdir, 'eden_run_input_script', dict(session_id=sid, steps=steps))
        if res.get('isError'): sys.exit(f'INPUT ERROR {json.dumps(res)[:800]}')
    _, shot = call(workdir, 'eden_take_screenshot', dict(session_id=sid))
    if shot.get('isError') or not shot.get('images'): sys.exit(f'SHOT ERROR {json.dumps(shot)[:800]}')
    c = Path(capdir); c.mkdir(parents=True, exist_ok=True); k = len(list(c.glob('*.png'))) + 1
    dst = c / f'{k:02d}_{name}.png'; shutil.copyfile(shot['images'][0], dst)
    # Loop guard: identical consecutive screenshots after input usually mean a stuck dialog / ignored input.
    h = _sha(dst); last = Path(workdir) / 'last_shot.sha256'
    same = steps and last.exists() and last.read_text() == h
    last.write_text(h)
    if same: print(f'SAME_SCREEN {dst} (input had no visible effect; change ops instead of repeating)')
    with open(Path(workdir) / 'OPERATIONS.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict(t=time.strftime('%Y-%m-%dT%H:%M:%S'), capture=str(dst), ops=ops), ensure_ascii=False) + '\n')
    print(dst)


def _sha(p):
    with open(p, 'rb') as f: return hashlib.file_digest(f, 'sha256').hexdigest()


def _tree(root, cached=False):
    # cached: source trees reuse the shared path+size+mtime cache (scripts/lib/hash_cache.py); copies are re-hashed.
    if cached:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
        from hash_cache import sha256 as h
    else:
        h = _sha
    return {p.relative_to(root).as_posix(): h(p) for p in sorted(Path(root).rglob('*')) if p.is_file()}


def publish(tid, sid, candidate, prefix, tag, retire_dir):
    src = Path(candidate); parts = [x for x in ('romfs', 'exefs') if (src / x).is_dir()]
    assert 'romfs' in parts or 'exefs' in parts, 'candidate needs romfs/ or exefs/'
    man = {f'{x}/{k}': v for x in parts for k, v in _tree(src / x, cached=True).items()}
    th = hashlib.sha256(''.join(f'{k}\t{v}\n' for k, v in sorted(man.items())).encode()).hexdigest()
    name = f'{prefix}_{tag}_{th[:8]}'
    load = SESSIONS / sid / 'user' / 'load' / tid; load.mkdir(parents=True, exist_ok=True)
    assert not (load / name).exists(), f'already published: {name}'
    stg = load / f'.staging_{name}'
    for x in parts: shutil.copytree(src / x, stg / x)
    assert {f'{x}/{k}': v for x in parts for k, v in _tree(stg / x).items()} == man, 'staged copy hash mismatch'
    retired = []
    for e in load.iterdir():
        if e.name != stg.name:
            dst = Path(retire_dir) / f'{time.strftime("%Y%m%d_%H%M%S")}_{e.name}'; dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(e), str(dst)); retired.append(str(dst))
    stg.rename(load / name)
    assert [e.name for e in load.iterdir()] == [name]
    rec = dict(t=time.strftime('%Y-%m-%dT%H:%M:%S'), tid=tid, sid=sid, src=str(src), tree_sha256=th, files=len(man),
               entry=str(load / name), retired=retired)
    print(json.dumps(rec, ensure_ascii=False))
    return rec


if __name__ == '__main__':
    cmd, a = sys.argv[1], sys.argv[2:]
    if cmd == 'broker': broker(*a[:2])
    elif cmd == 'call':
        arg = a[2] if len(a) > 2 else '{}'
        args = json.loads(Path(arg[1:]).read_text(encoding='utf-8')) if arg.startswith('@') else json.loads(arg)
        n, res = call(a[0], a[1], args, float(a[3]) if len(a) > 3 else 300)
        sys.stdout.reconfigure(encoding='utf-8'); s_ = json.dumps(res, ensure_ascii=False)
        print(n, s_[:6000] + (f' …[truncated; full: {Path(a[0]) / "r" / (n + ".json")}]' if len(s_) > 6000 else ''))
    elif cmd == 'session':  # session <workdir> <sid> <tid> : (re)register a session after a broker restart (idempotent)
        n, res = call(a[0], 'eden_create_session', dict(session_id=a[1], application_id=a[2]))
        print(n, json.dumps(res, ensure_ascii=False)[:2000])
    elif cmd == 'step': step(a[0], a[1], a[2], a[3], a[4:])
    elif cmd == 'route':  # route <workdir> <sid> <capdir> <ROUTE.json> [from_name]
        steps_ = json.loads(Path(a[3]).read_text(encoding='utf-8'))
        start = next((i for i, s in enumerate(steps_) if len(a) > 4 and s['name'] == a[4]), 0)
        for s in steps_[start:]: step(a[0], a[1], a[2], s['name'], s.get('ops', []))
    elif cmd == 'record':  # record <ROUTE.json> <name> [ops...]  -> append one step to the route file
        p = Path(a[0]); r_ = json.loads(p.read_text(encoding='utf-8')) if p.exists() else []
        r_.append(dict(name=a[1], ops=a[2:])); p.write_text(json.dumps(r_, ensure_ascii=False, indent=1), encoding='utf-8')
    elif cmd == 'publish': publish(*a[:6])
    elif cmd == 'selftest': selftest()
    else: sys.exit(__doc__)
