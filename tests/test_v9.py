"""v9 fixes: code editor Run endpoint, visible/persistent timer,
exam-protection recording, and web hardening headers/cookies.
Run: python tests/test_v9.py
"""
import os, sys, tempfile
from datetime import datetime, timedelta
sys.path.insert(0, os.getcwd())
os.environ.update(DATABASE_URL='sqlite:///' + tempfile.mktemp(suffix='.db'),
                  ADMIN_EMAIL='admin@x.in', ADMIN_PASSWORD='adminpass1',
                  LOCAL_RUN_TIMEOUT='2')
for k in ('ANTHROPIC_API_KEY', 'JUDGE0_URL', 'JUDGE0_API_KEY', 'JUDGE0_KEY',
          'JUDGE0_RAPIDAPI_HOST', 'COOKIE_SECURE'):
    os.environ.pop(k, None)
from wsgi import application as app
from controllers import learn
from controllers.model import db

N = 0
def ok(cond, label):
    global N; N += 1; assert cond, label; print('ok', N, '-', label)

def cl(): return app.test_client()
def login(e, p):
    c = cl(); r = c.post('/api/login', json={'email': e, 'password': p})
    assert r.status_code == 200, r.text; return c, r

anon = cl()
# ---- hardening: headers + cookie flags ----
r = anon.get('/')
ok(r.headers.get('X-Content-Type-Options') == 'nosniff', 'header: X-Content-Type-Options')
ok(r.headers.get('X-Frame-Options') == 'DENY', 'header: X-Frame-Options')
ok("frame-ancestors 'none'" in (r.headers.get('Content-Security-Policy') or ''), 'header: CSP frame-ancestors')
ok(bool(r.headers.get('Referrer-Policy')), 'header: Referrer-Policy')
ok(anon.post('/api/run', json={'code': 'print(1)', 'lang': 'Python'}).status_code == 401,
   'run: anonymous is rejected')
a, login_r = login('admin@x.in', 'adminpass1')
cookie = '; '.join(login_r.headers.getlist('Set-Cookie'))
ok('HttpOnly' in cookie and 'SameSite=Lax' in cookie, 'cookie: HttpOnly + SameSite=Lax')
ok('Secure' not in cookie, 'cookie: Secure off on plain-http localhost (env-driven)')
assert anon.post('/api/signup', json={'name': 'Stu', 'email': 't@x.in', 'password': 'studpass1',
                                      'qualification': 'BE', 'dob': '2005-01-28'}).status_code == 200
t, _ = login('t@x.in', 'studpass1')
assert a.post('/api/subjects', json={'subject': 'CS'}).status_code == 200

CODE_Q = {'kind': 'code', 'prompt': 'Sum of primes', 'marks': 10,
          'sample_in': '2 8 11 10 17', 'sample_out': '30',
          'cases': [{'in': '2 8 11 10 17', 'out': '30', 'public': True},
                    {'in': '4 6', 'out': '999-private', 'public': False}]}
SOL = ('def is_prime(n):\n    return n > 1 and all(n % i for i in range(2, int(n ** .5) + 1))\n'
       'print(sum(n for n in map(int, input().split()) if is_prime(n)))')

# ---- timer: timed PRACTICE test (the reported bug: no timer shown) ----
pid = a.post('/api/tasks', json={'subject_id': 1, 'title': 'Test 1', 'prompt': 'go',
                                 'exam': False, 'minutes': 10, 'questions': [CODE_Q]}).get_json()['id']
g1 = t.get(f'/api/tasks/{pid}').get_json()
ok(g1['minutes'] == 10 and 590 <= g1['left'] <= 600, 'timer: timed practice test reports minutes + left')
qid = g1['questions'][0]['id']
ok(g1['questions'][0]['hidden'] == 1 and len(g1['questions'][0]['cases']) == 1,
   'timer setup: only the public case is exposed to the student')
g2 = t.get(f'/api/tasks/{pid}').get_json()
ok(g2['left'] <= g1['left'], 'timer: refresh does not reset the countdown')
with app.app_context():
    att = learn.Attempt.query.filter_by(task_id=pid).first()
    assert att is not None
    att.started_at = datetime.utcnow() - timedelta(seconds=120); db.session.commit()
g3 = t.get(f'/api/tasks/{pid}').get_json()
ok(470 <= g3['left'] <= 485 and g3['elapsed'] >= 115,
   'timer: server-side attempt start drives left/elapsed after refresh')

# ---- Run endpoint ----
r = t.post('/api/run', json={'code': SOL, 'lang': 'Python', 'input': '2 3 4',
                             'task_id': pid, 'question_id': qid})
j = r.get_json()
ok(r.status_code == 200 and j['stdout'].strip() == '5' and j['status'] == 'Accepted',
   'run: Python runs with custom input')
ok(len(j['cases']) == 1 and j['cases'][0]['ok'] is True,
   'run: public example checked and passes')
ok('999-private' not in r.text, 'run: private test case never leaks')
r = t.post('/api/run', json={'code': 'def broken(:', 'lang': 'Python', 'input': ''}).get_json()
ok('SyntaxError' in r['stderr'], 'run: syntax error surfaced in stderr')
r = t.post('/api/run', json={'code': 'raise ValueError("boom")', 'lang': 'Python', 'input': ''}).get_json()
ok('boom' in r['stderr'] and r['status'] == 'Runtime Error', 'run: runtime error surfaced')
r = t.post('/api/run', json={'code': 'class Main{}', 'lang': 'Java', 'input': ''}).get_json()
ok('JUDGE0_URL' in (r.get('error') or ''), 'run: other language without Judge0 gives a clear message')
ok(t.post('/api/run', json={'code': 'print(1)', 'lang': 'Brainf***'}).status_code == 400,
   'run: unknown language rejected')
ok(t.get(f'/api/tasks/{pid}').get_json()['done'] is False,
   'run: running code does not submit or affect the attempt')

# ---- untimed test: elapsed instead of a countdown ----
uid_ = a.post('/api/tasks', json={'subject_id': 1, 'title': 'Practice', 'prompt': 'go',
                                  'exam': False, 'questions': [CODE_Q]}).get_json()['id']
g = t.get(f'/api/tasks/{uid_}').get_json()
ok(g['minutes'] is None and g['left'] == 0 and g['elapsed'] >= 0,
   'timer: untimed test reports elapsed with no limit')

# ---- late submission is rejected server-side ----
with app.app_context():
    att = learn.Attempt.query.filter_by(task_id=pid).first()
    att.started_at = datetime.utcnow() - timedelta(seconds=10 * 60 + 120); db.session.commit()
r = t.post(f'/api/tasks/{pid}/submit', json={'answers': {str(qid): SOL},
                                             'langs': {str(qid): 'Python'}, 'exits': 0})
ok(r.status_code == 408, 'timer: late submission rejected with 408')

# ---- exam mode: exits recorded for the teacher ----
eid = a.post('/api/tasks', json={'subject_id': 1, 'title': 'Exam', 'prompt': 'go',
                                 'exam': True, 'minutes': 10, 'questions': [CODE_Q]}).get_json()['id']
g = t.get(f'/api/tasks/{eid}').get_json()
ok(g['exam'] and 590 <= g['left'] <= 600, 'exam: timed exam also reports a countdown')
eqid = g['questions'][0]['id']
r = t.post(f'/api/tasks/{eid}/submit', json={'answers': {str(eqid): SOL},
                                             'langs': {str(eqid): 'Python'}, 'exits': 3})
ok(r.status_code == 200, 'exam: submission with recorded exits succeeds')
subs = a.get(f'/api/tasks/{eid}').get_json()['subs']
ok(subs and subs[0]['exits'] == 3, 'exam: exit count is recorded for the teacher')

print(f'ALL {N} V9 TESTS PASSED')
