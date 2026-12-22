"""v8 fixes: code runner (Judge0 + local Python), teacher grading queue,
essay marking without an AI key, and editing older assignments in the builder.
Run: python tests/test_v8.py
"""
import base64, json, os, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.getcwd())
os.environ.update(DATABASE_URL='sqlite:///' + tempfile.mktemp(), ADMIN_EMAIL='a@x.in', ADMIN_PASSWORD='adminpass1',
                  LOCAL_RUN_TIMEOUT='2')
for k in ('ANTHROPIC_API_KEY', 'JUDGE0_URL', 'JUDGE0_API_KEY', 'JUDGE0_KEY', 'JUDGE0_RAPIDAPI_HOST'):
    os.environ.pop(k, None)
from wsgi import application as app
from controllers import learn, runner

N = 0
def ok(cond, label):
    global N; N += 1; assert cond, label; print('ok', N, '-', label)

# ---------- local Python fallback runner (no JUDGE0_URL) ----------
r = runner.run_code('a,b=map(int,input().split());print(a+b)', 'Python', '2 3')
ok(r['stdout'].strip() == '5' and r['status'] == 'Accepted', 'local runner: pass with stdin')
r = runner.run_code('print(9)', 'Python', '')
ok(r['stdout'].strip() == '9', 'local runner: wrong answer still returns output')
r = runner.run_code('raise ValueError("boom")', 'Python', '')
ok('boom' in r['stderr'] and r['status'] == 'Runtime Error', 'local runner: runtime error captured')
r = runner.run_code('import time; time.sleep(30)', 'Python', '')
ok(r['timed_out'] and r['status'] == 'Time Limit Exceeded', 'local runner: timeout kills the process')
r = runner.run_code('print("x" * 500000)', 'Python', '')
ok(len(r['stdout']) <= runner.OUT_CAP, 'local runner: output capped')
try:
    runner.run_code('class Main{}', 'Java', ''); ok(False, 'unreachable')
except runner.RunnerUnavailable as e:
    ok('JUDGE0_URL' in str(e), 'local runner: other languages queue for review, clear message')
p, cs = runner.grade_cases([{'in': '2 3', 'out': '5', 'public': True}, {'in': '1 1', 'out': '2', 'public': False}],
                           'a,b=map(int,input().split());print(a+b)', 'Python')
ok(p == 2 and cs[0]['actual'] == '5' and 'actual' not in cs[1], 'grade_cases: per-case results, private case hidden')

# ---------- Judge0 client against a local mock server ----------
seen = {'headers': None, 'polls': 0, 'body': None}
class MockJudge0(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _json(self, obj):
        b = json.dumps(obj).encode(); self.send_response(200)
        self.send_header('content-type', 'application/json'); self.send_header('content-length', str(len(b)))
        self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        seen['headers'] = dict(self.headers)
        seen['body'] = json.loads(self.rfile.read(int(self.headers['content-length'])))
        assert 'base64_encoded=true' in self.path and 'wait=false' in self.path
        self._json({'token': 'tok-1'})
    def do_GET(self):
        seen['polls'] += 1
        if seen['polls'] == 1:
            self._json({'status': {'id': 2, 'description': 'Processing'}})
        else:
            self._json({'status': {'id': 3, 'description': 'Accepted'},
                        'stdout': base64.b64encode(b'5\n').decode(), 'stderr': None, 'compile_output': None})
srv = ThreadingHTTPServer(('127.0.0.1', 0), MockJudge0)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ['JUDGE0_URL'] = f'http://127.0.0.1:{srv.server_port}'
os.environ['JUDGE0_API_KEY'] = 'secret-token'
r = runner.run_code('print(5)', 'Java', '2 3')
ok(r['stdout'] == '5\n' and r['status'] == 'Accepted' and seen['polls'] == 2, 'judge0: submit + poll until done')
ok(seen['headers'].get('X-Auth-Token') == 'secret-token', 'judge0: JUDGE0_API_KEY sent as X-Auth-Token')
ok(base64.b64decode(seen['body']['source_code']).decode() == 'print(5)'
   and base64.b64decode(seen['body']['stdin']).decode() == '2 3'
   and seen['body']['language_id'] == runner.LANGS['Java'], 'judge0: base64 source/stdin and language id')
os.environ['JUDGE0_RAPIDAPI_HOST'] = 'judge0-ce.p.rapidapi.com'
h = runner._judge0_headers()
ok(h.get('X-RapidAPI-Key') == 'secret-token' and h.get('X-RapidAPI-Host') == 'judge0-ce.p.rapidapi.com',
   'judge0: RapidAPI headers when host configured')
for k in ('JUDGE0_URL', 'JUDGE0_API_KEY', 'JUDGE0_RAPIDAPI_HOST'):
    os.environ.pop(k, None)
srv.shutdown()

# ---------- essay heuristic (no AI key) ----------
pct, msg = learn.heuristic_mark('Photosynthesis converts sunlight water and carbon dioxide into glucose and oxygen in chloroplasts.',
                                'Photosynthesis uses sunlight, water and carbon dioxide to make glucose and oxygen inside chloroplasts. It stores energy in plants.')
ok(pct >= 70 and 'Provisional' in msg and 'teacher' in msg, 'essay heuristic: good answer scores well, labelled provisional')
pct2, _ = learn.heuristic_mark('Photosynthesis converts sunlight water and carbon dioxide into glucose and oxygen in chloroplasts.', 'I do not know.')
ok(pct2 < 30, 'essay heuristic: empty answer scores low')

# ---------- app flow ----------
def cl(): return app.test_client()
def login(e, p):
    c = cl(); r = c.post('/api/login', json={'email': e, 'password': p}); assert r.status_code == 200, r.text; return c
a = login('a@x.in', 'adminpass1')
a.post('/api/staff', json={'name': 'Teach', 'email': 's@x.in', 'password': 'staffpass1'})
s = login('s@x.in', 'staffpass1')
cl().post('/api/signup', json={'name': 'Stu', 'email': 't@x.in', 'password': 'studpass1', 'qualification': 'BE', 'dob': '2005-01-28'})
t = login('t@x.in', 'studpass1')
s.post('/api/subjects', json={'subject': 'CS'})

# paper: python code (local runner) + java code (queued) + essay (provisional, no AI key)
qs = [dict(kind='code', prompt='Add two numbers', marks=4, cases=[{'in': '2 3', 'out': '5', 'public': True}, {'in': '10 1', 'out': '11', 'public': False}]),
      dict(kind='code', prompt='Add in Java', marks=4, cases=[{'in': '2 3', 'out': '5', 'public': True}]),
      dict(kind='essay', prompt='Explain photosynthesis', marks=10,
           answer='Photosynthesis converts sunlight water and carbon dioxide into glucose and oxygen in chloroplasts.')]
pid = s.post('/api/tasks', json=dict(subject_id=1, title='Mixed v8', prompt='', questions=qs)).get_json()['id']
g = t.get(f'/api/tasks/{pid}').get_json(); qids = [x['id'] for x in g['questions']]
r = t.post(f'/api/tasks/{pid}/submit', json={'answers': {str(qids[0]): 'a,b=map(int,input().split());print(a+b)',
                                                         str(qids[1]): 'class Main{}',
                                                         str(qids[2]): 'Photosynthesis uses sunlight, water and carbon dioxide to make glucose and oxygen in chloroplasts. It is how plants store energy.'},
                                             'langs': {str(qids[0]): 'Python', str(qids[1]): 'Java'}})
ok(r.status_code == 200 and r.get_json()['pending'] is True, 'paper submit succeeds without Judge0/AI key, flagged pending')
rs = t.get(f'/api/tasks/{pid}/result').get_json()
ok(rs['items'][0]['got'] == 4 and rs['items'][0]['cases'][0]['ok'] and rs['items'][0]['cases'][0]['actual'] == '5',
   'python coding marked by local runner with per-case results')
ok(rs['items'][1]['got'] is None and rs['items'][1]['pending'] and 'teacher review' in rs['items'][1]['note'],
   'java coding without Judge0 waits for teacher review')
ok(rs['items'][2]['provisional'] and rs['items'][2]['pending'] and rs['items'][2]['got'] >= 7,
   'essay gets provisional pre-mark and queues for final marks')

# grading queue: staff only
ok(t.get('/api/grading').status_code == 403 and cl().get('/api/grading').status_code == 401,
   'grading queue forbidden for students and anonymous')
queue = s.get('/api/grading').get_json()
ok(len(queue) == 1 and queue[0]['waiting'] == 2 and queue[0]['student'] == 'Stu', 'grading queue lists the submission')
sub_id = queue[0]['id']
ok(t.get(f'/api/grading/{sub_id}').status_code == 403 and t.post(f'/api/grading/{sub_id}', json={}).status_code == 403,
   'student cannot open or save grading')
detail = s.get(f'/api/grading/{sub_id}').get_json()
ok(detail['items'][1]['yours'] == 'class Main{}' and detail['items'][2]['model'].startswith('Photosynthesis'),
   'grading detail shows code, essay and model answer')
ok(s.post(f'/api/grading/{sub_id}', json={'items': [{'id': qids[1], 'got': 99}]}).status_code == 400,
   'grading rejects marks above the maximum')
r = s.post(f'/api/grading/{sub_id}', json={'items': [{'id': qids[1], 'got': 3, 'feedback': 'Logic fine, formatting off.'},
                                                     {'id': qids[2], 'got': 9, 'feedback': 'Clear explanation.'}],
                                           'feedback': 'Good work overall.'}).get_json()
ok(r['pending'] is False and r['score'] == round(100 * (4 + 3 + 9) / 18), 'teacher marks update the total correctly')
ok(s.get('/api/grading').get_json() == [], 'queue empties after grading')
rs = t.get(f'/api/tasks/{pid}/result').get_json()
ok(rs['score'] == 89 and not rs['pending'] and rs['items'][1]['got'] == 3
   and rs['items'][2]['teacher_feedback'] == 'Clear explanation.' and rs['teacher_feedback'] == 'Good work overall.',
   'student sees final marks and teacher feedback')

# legacy written assignment: submit (provisional) -> edit in builder -> submission preserved -> grade
lid = s.post('/api/tasks', json={'subject_id': 1, 'title': 'Old essay', 'kind': 'written', 'topic': 'Bio',
                                 'prompt': 'Explain photosynthesis', 'answer': 'sunlight water carbon dioxide glucose oxygen chloroplasts'}).get_json()['id']
r = t.post(f'/api/tasks/{lid}/submit', json={'text': 'Plants use sunlight and water and carbon dioxide to produce glucose and oxygen in chloroplasts. This stores energy.'})
ok(r.status_code == 200 and r.get_json()['pending'] is True and r.get_json()['score'] is not None,
   'legacy essay submits with provisional mark, no AI key needed')
g = s.get(f'/api/tasks/{lid}').get_json()
ok(g['paper'] and g['legacy'] and g['editable'] and g['questions'][0]['kind'] == 'essay'
   and g['questions'][0]['answer'].startswith('sunlight'), 'legacy assignment opens in builder format for staff')
ok(t.get(f'/api/tasks/{lid}').get_json()['kind'] == 'written', 'student still sees the legacy assignment as before')
old_score = r.get_json()['score']
r = s.put(f'/api/tasks/{lid}', json=dict(subject_id=1, title='Old essay (edited)', topic='Bio', prompt='',
                                         questions=[dict(kind='essay', prompt='Explain photosynthesis in detail', marks=100,
                                                         answer='sunlight water carbon dioxide glucose oxygen chloroplasts'),
                                                    dict(kind='mcq', prompt='Pick A', options=['x', 'y'], correct='A', marks=2)]))
ok(r.status_code == 200, 'legacy assignment edits and saves in the new builder')
g = s.get(f'/api/tasks/{lid}').get_json()
ok(g['kind'] == 'paper' and len(g['questions']) == 2 and g['subs'][0]['pending'], 'converted assignment keeps its submission')
rs = t.get(f'/api/tasks/{lid}/result').get_json()
ok(rs['paper'] and rs['items'][0]['got'] == old_score and 'sunlight' in rs['items'][0]['yours']
   and rs['items'][0]['pending'], 'existing submission still displays with its provisional mark after conversion')
queue = s.get('/api/grading').get_json()
ok(len(queue) == 1 and queue[0]['title'] == 'Old essay (edited)', 'converted legacy essay is in the grading queue')
qid0 = s.get(f"/api/grading/{queue[0]['id']}").get_json()['items'][0]['id']
r = s.post(f"/api/grading/{queue[0]['id']}", json={'items': [{'id': qid0, 'got': 85, 'feedback': 'Well covered.'}],
                                                   'feedback': 'Nice.'}).get_json()
ok(r['pending'] is False and r['score'] == round(100 * 85 / 102), 'grading converted legacy essay updates total (added question counts 0)')

# legacy coding assignment: local python marking, then convert endpoint preserves cases + result
cid = s.post('/api/tasks', json={'subject_id': 1, 'title': 'Old code', 'kind': 'code', 'prompt': 'Add',
                                 'answer': json.dumps([['2 3', '5'], ['1 1', '2']])}).get_json()['id']
r = t.post(f'/api/tasks/{cid}/submit', json={'text': 'a,b=map(int,input().split());print(a+b)', 'lang': 'Python'})
ok(r.get_json()['score'] == 100 and r.get_json()['pending'] is False, 'legacy python coding marked by local runner')
ok(s.post(f'/api/tasks/{cid}/convert').status_code == 200, 'convert endpoint works')
g = s.get(f'/api/tasks/{cid}').get_json()
ok(g['questions'][0]['kind'] == 'code' and len(g['questions'][0]['cases']) == 2, 'legacy test cases preserved in conversion')
rs = t.get(f'/api/tasks/{cid}/result').get_json()
ok(rs['paper'] and rs['score'] == 100 and rs['items'][0]['got'] == 100, 'legacy coding result preserved after conversion')
ok(t.post(f'/api/tasks/{cid}/convert').status_code == 403, 'students cannot convert assignments')

# AI essay path still works when a key is configured (ask mocked, no real call)
os.environ['ANTHROPIC_API_KEY'] = 'test-key'
learn.ask = lambda *x: 'SCORE: 80\nGood coverage.'
aid = s.post('/api/tasks', json={'subject_id': 1, 'title': 'AI essay', 'kind': 'written', 'prompt': 'p', 'answer': 'k'}).get_json()['id']
r = t.post(f'/api/tasks/{aid}/submit', json={'text': 'answer'})
ok(r.get_json()['score'] == 80 and r.get_json()['pending'] is False, 'AI marking used when ANTHROPIC_API_KEY is set')
learn.ask = lambda *x: 'The AI request failed. Try again shortly.'
bid = s.post('/api/tasks', json={'subject_id': 1, 'title': 'AI down essay', 'kind': 'written', 'prompt': 'p',
                                 'answer': 'alpha beta gamma delta'}).get_json()['id']
r = t.post(f'/api/tasks/{bid}/submit', json={'text': 'alpha beta gamma delta explained clearly here. More detail follows in this sentence.'})
ok(r.status_code == 200 and r.get_json()['pending'] is True and r.get_json()['score'] is not None,
   'AI failure falls back to provisional pre-mark, submission still succeeds')
os.environ.pop('ANTHROPIC_API_KEY', None)

print(f'ALL {N} V8 TESTS PASSED')
