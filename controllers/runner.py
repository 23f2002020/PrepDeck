"""Code execution for coding questions.

Two backends, chosen automatically:

1. Judge0 (recommended): set JUDGE0_URL to a Judge0 CE server, e.g.
   JUDGE0_URL=https://judge0.example.com. Optional auth:
   - JUDGE0_API_KEY: sent as X-Auth-Token for a self-hosted Judge0 with
     AUTHN_TOKEN set, or as X-RapidAPI-Key when JUDGE0_RAPIDAPI_HOST is set
     (or the URL is a RapidAPI host). JUDGE0_KEY is accepted as an old alias.
   - JUDGE0_TIMEOUT: overall seconds to wait per test case (default 30).

2. Built-in local Python fallback (no JUDGE0_URL): student Python runs in a
   subprocess with a strict timeout, an isolated temp directory, a capped
   output file, a minimal environment, and POSIX resource limits where
   available. This is a convenience for a trusted classroom deployment so
   coding questions work out of the box; it is NOT a hardened sandbox.
   For untrusted/public use, run Judge0. Other languages without Judge0
   raise RunnerUnavailable and the submission goes to teacher review.
"""
import base64, json, os, signal, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request

LANGS = {'Python': 71, 'Java': 62, 'C++': 54, 'C': 50, 'SQL': 82, 'Ruby': 72, 'JavaScript': 63}  # Judge0 CE ids
OUT_CAP = 64 * 1024


class RunnerUnavailable(Exception):
    """No backend can run this language right now; queue for teacher review."""


class RunnerError(Exception):
    """The configured backend failed; queue for teacher review."""


def _judge0_headers():
    head = {'content-type': 'application/json'}
    key = os.environ.get('JUDGE0_API_KEY') or os.environ.get('JUDGE0_KEY')
    host = os.environ.get('JUDGE0_RAPIDAPI_HOST')
    url = os.environ.get('JUDGE0_URL', '')
    if key and (host or 'rapidapi.com' in url):
        head['X-RapidAPI-Key'] = key
        head['X-RapidAPI-Host'] = host or urllib.parse.urlparse(url).netloc
    elif key:
        head['X-Auth-Token'] = key
    return head


def _b64(s):
    return base64.b64encode((s or '').encode()).decode()


def _unb64(s):
    if not s:
        return ''
    try:
        return base64.b64decode(s).decode('utf-8', 'replace')
    except Exception:
        return s


def _judge0_request(method, path, body=None, timeout=15):
    url = os.environ['JUDGE0_URL'].rstrip('/') + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data, _judge0_headers(), method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RunnerError(f'Judge0 returned HTTP {e.code}') from e
    except Exception as e:
        raise RunnerError(f'Judge0 request failed: {e}') from e


def judge0_run(code, lang, stdin):
    """Run one test case on Judge0; returns dict(stdout, stderr, status)."""
    if lang not in LANGS:
        raise RunnerUnavailable(f'Unknown language: {lang}')
    deadline = time.time() + float(os.environ.get('JUDGE0_TIMEOUT', '30'))
    body = {'source_code': _b64(code), 'language_id': LANGS[lang], 'stdin': _b64(stdin)}
    sub = _judge0_request('POST', '/submissions?base64_encoded=true&wait=false', body)
    token = sub.get('token')
    if not token:  # some Judge0 setups only support wait=true
        sub = _judge0_request('POST', '/submissions?base64_encoded=true&wait=true', body,
                               timeout=max(5, deadline - time.time()))
        token = None
    while token:
        if time.time() > deadline:
            raise RunnerError('Judge0 timed out waiting for a result')
        time.sleep(0.5)
        sub = _judge0_request('GET', f'/submissions/{token}?base64_encoded=true')
        if (sub.get('status') or {}).get('id', 0) > 2:  # 1/2 = in queue / processing
            break
    status = (sub.get('status') or {}).get('description', '')
    return dict(stdout=_unb64(sub.get('stdout'))[:OUT_CAP],
                stderr=(_unb64(sub.get('stderr')) or _unb64(sub.get('compile_output')))[:OUT_CAP],
                status=status, timed_out='Time Limit' in status)


def local_python_run(code, stdin):
    """Run Python locally with limits. Convenience fallback, not a sandbox."""
    timeout = float(os.environ.get('LOCAL_RUN_TIMEOUT', '5'))
    with tempfile.TemporaryDirectory(prefix='prepdeck-run-') as tmp:
        src = os.path.join(tmp, 'solution.py')
        with open(src, 'w') as f:
            f.write(code)
        out_path, err_path = os.path.join(tmp, 'out.txt'), os.path.join(tmp, 'err.txt')

        def limits():
            try:
                import resource
                resource.setrlimit(resource.RLIMIT_CPU, (int(timeout) + 1, int(timeout) + 2))
                resource.setrlimit(resource.RLIMIT_FSIZE, (OUT_CAP * 4, OUT_CAP * 4))
                resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
            except Exception:
                pass

        env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': tmp, 'TMPDIR': tmp,
               'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}
        with open(out_path, 'wb') as out, open(err_path, 'wb') as err:
            proc = subprocess.Popen([sys.executable, '-I', src], stdin=subprocess.PIPE,
                                    stdout=out, stderr=err, cwd=tmp, env=env,
                                    start_new_session=True,
                                    preexec_fn=limits if os.name == 'posix' else None)
            timed_out = False
            try:
                proc.communicate(input=(stdin or '').encode(), timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except Exception:
                    proc.kill()
                proc.wait()

        def read(path):
            with open(path, 'rb') as f:
                return f.read(OUT_CAP).decode('utf-8', 'replace')

        return dict(stdout=read(out_path), stderr=read(err_path),
                    status='Time Limit Exceeded' if timed_out else ('Accepted' if proc.returncode == 0 else 'Runtime Error'),
                    timed_out=timed_out)


def run_code(code, lang, stdin):
    """Run one test case. Raises RunnerUnavailable/RunnerError to queue for review."""
    if os.environ.get('JUDGE0_URL'):
        return judge0_run(code, lang, stdin)
    if lang == 'Python':
        return local_python_run(code, stdin)
    raise RunnerUnavailable(
        f'No code runner is set up for {lang}. Set JUDGE0_URL on the server, '
        'or a teacher will review this answer.')


def grade_cases(cases, code, lang):
    """cases: [{'in','out','public'}]. Returns (passed, per-case results)."""
    results = []
    for c in cases:
        r = run_code(code, lang, c.get('in', ''))
        actual = (r.get('stdout') or '').strip()
        results.append(dict(public=bool(c.get('public')), ok=actual == str(c.get('out', '')).strip(),
                            **({'in': c.get('in', ''), 'out': c.get('out', ''), 'actual': actual,
                                'stderr': (r.get('stderr') or '').strip()[:2000],
                                'status': r.get('status', '')} if c.get('public') else {})))
    return sum(r['ok'] for r in results), results
