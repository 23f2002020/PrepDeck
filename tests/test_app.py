import os, sys, tempfile, io
sys.path.insert(0, os.getcwd())
os.environ.update(DATABASE_URL='sqlite:///'+tempfile.mktemp(), ADMIN_EMAIL='a@x.in', ADMIN_PASSWORD='adminpass1')
os.environ.pop('ANTHROPIC_API_KEY', None)
from wsgi import application as app
from controllers import learn, v2
def cl(): return app.test_client()
def login(e, p):
    c = cl(); r = c.post('/api/login', json={'email': e, 'password': p}); assert r.status_code == 200, r.text; return c
anon = cl()
assert 'Prepdeck' in anon.get('/').text and anon.get('/api/home').status_code == 401 and anon.get('/old/page').headers['Location'] == '/'
assert anon.post('/api/login', json={'email': 'a@x.in', 'password': 'bad'}).status_code == 400
a = login('a@x.in', 'adminpass1')
assert a.post('/api/staff', json={'name': 'S', 'email': 's@x.in', 'password': 'staffpass1'}).status_code == 200
s = login('s@x.in', 'staffpass1')
assert anon.post('/api/signup', json={'name': 'Stu', 'email': 't@x.in', 'password': 'studpass1', 'qualification': 'BE', 'dob': '2005-01-28'}).status_code == 200
t = login('t@x.in', 'studpass1')
assert t.post('/api/subjects', json={'subject': 'X'}).status_code == 403 and t.get('/api/students').status_code == 403
for who, c in (('admin', a), ('staff', s), ('student', t)):
    for u in ('/api/home', '/api/subjects', '/api/tasks', '/api/board', '/api/me'): assert c.get(u).status_code == 200, (who, u)
# staff builds content
assert s.post('/api/subjects', json={'subject': 'DBMS', 'description': 'd'}).status_code == 200
assert s.post('/api/chapters', json={'subject_id': 1, 'chapter': 'Keys'}).status_code == 200
assert s.post('/api/chapters/1/content', data={'title': 'Notes', 'file': (io.BytesIO(b'%PDF-1.4'), 'n.pdf')}, content_type='multipart/form-data').status_code == 200
assert s.post('/api/chapters/1/content', data={'title': 'Video', 'link': 'https://youtu.be/x'}, content_type='multipart/form-data').status_code == 200
assert s.post('/api/chapters/1/content', data={'title': 'Bad', 'link': 'http://x'}, content_type='multipart/form-data').status_code == 400
qid = s.post('/api/quizzes', json={'chapter_id': 1, 'title': 'Q1', 'duration': 5, 'passing': 1}).get_json()['id']
assert s.post(f'/api/quizzes/{qid}/questions', json={'q': 'PK?', 'type': 'mcq', 'options': ['yes', 'no'], 'correct': 'A', 'marks': 2}).status_code == 200
assert s.post(f'/api/quizzes/{qid}/questions', json={'q': '2+2', 'type': 'numeric', 'answer': 4, 'tolerance': 0.1, 'marks': 1}).status_code == 200
assert s.post(f'/api/quizzes/{qid}/questions', json={'q': 'bad', 'type': 'mcq', 'options': ['a'], 'correct': 'A'}).status_code == 400
g = t.get(f'/api/quizzes/{qid}').get_json(); assert g['total'] == 3 and 'correct' not in g['questions'][0]
ids = [x['id'] for x in g['questions']]
r = t.post(f'/api/quizzes/{qid}/submit', json={'answers': {str(ids[0]): 'A', str(ids[1]): '4.05'}, 'seconds': 30}).get_json()
assert r['score'] == 3 and r['passed'] and t.post(f'/api/quizzes/{qid}/submit', json={}).status_code == 409
assert t.get('/api/chapters/1').get_json()['quizzes'][0]['score'] == 3
# demo data, board, personal stats
v2.seed(); b = t.get('/api/board').get_json(); assert len(b) == 9 and any(x['demo'] for x in b)
h = t.get('/api/home').get_json(); assert h['stats']['quizzes'] == 1 and h['stats']['rank'] >= 1 and 'DBMS' in [p['subject'] for p in h['plan']]
assert 'students' in a.get('/api/home').get_json()['stats'] and len(s.get('/api/students').get_json()) == 9
assert s.delete('/api/demo').status_code == 403 and a.delete('/api/demo').status_code == 200 and len(t.get('/api/board').get_json()) == 1
# assignments
assert s.post('/api/tasks', json={'subject_id': 1, 'title': 'E1', 'kind': 'written', 'prompt': 'p', 'answer': 'k', 'exam': True, 'minutes': 1}).status_code == 200
assert s.post('/api/tasks', json={'subject_id': 1, 'title': 'C', 'kind': 'code', 'prompt': 'p', 'answer': 'oops'}).status_code == 400
assert t.get('/api/tasks/1').get_json()['left'] > 0
os.environ['ANTHROPIC_API_KEY'] = 'test-key'   # AI marking path (ask is mocked, no real call)
learn.ask = lambda *x: 'SCORE: 80\nGood.'
assert t.post('/api/tasks/1/submit', json={'text': 'x', 'exits': 1}).get_json()['score'] == 80 and t.post('/api/tasks/1/submit', json={'text': 'y'}).status_code == 409
assert s.get('/api/tasks/1').get_json()['subs'][0]['score'] == 80
# settings and old plain-text passwords upgrade
assert t.put('/api/me', json={'name': 'New', 'qualification': 'ME', 'current': 'studpass1', 'new': 'newpass123'}).status_code == 200 and t.put('/api/me', json={'current': 'bad', 'new': 'abcdefgh9'}).status_code == 400
from controllers.model import db, User_Info
db.session.add(User_Info(email='old@x.in', password='plain', fullname='Old', qualification='-', dob=__import__('datetime').date(2000, 1, 1))); db.session.commit()
login('old@x.in', 'plain'); assert User_Info.query.filter_by(email='old@x.in').first().password.startswith(('scrypt', 'pbkdf2'))
# topics, release, analysis, review
assert s.post('/api/tasks', json={'subject_id': 1, 'title': 'Trees', 'kind': 'written', 'prompt': 'p', 'answer': 'k', 'topic': 'Trees'}).status_code == 200
assert t.post('/api/tasks/2/submit', json={'text': 'ans'}).get_json()['score'] == 80
assert t.get('/api/tasks/1/result').status_code == 403 and t.get('/api/tasks').get_json()[1]['can_view'] is False
r = t.get('/api/tasks/2/result').get_json(); assert r['yours'] == 'ans' and r['model'] == 'k' and r['feedback']
assert s.post('/api/tasks/1/release').status_code == 200 and t.get('/api/tasks/1/result').status_code == 200
an = t.get('/api/analysis').get_json(); assert an['subjects'][0]['subject'] == 'DBMS' and {x['topic'] for x in an['subjects'][0]['topics']} >= {'Keys', 'Trees'} and {k['kind'] for k in an['skills']} >= {'Quizzes', 'Written'}
assert s.get('/api/analysis?user=3').status_code == 200 and t.get('/api/analysis?user=1').get_json()['overall'] == an['overall']
rv = t.get(f'/api/quizzes/{qid}/review').get_json(); assert rv['items'][0]['yours'] == 'yes' and rv['items'][0]['good'] and rv['items'][1]['right'] == 4.0
assert a.post('/api/staff', json={'name': 'A2', 'email': 'a2@x.in', 'password': 'adminpass2', 'role': 'admin'}).status_code == 200 and login('a2@x.in', 'adminpass2').delete('/api/demo').status_code == 200
# multi-question tests: start time, public/private cases, locked state, edit window, release
from datetime import datetime, timedelta
fut = (datetime.utcnow() + timedelta(hours=2)).isoformat() + 'Z'
def paper(**k):
    qs = [dict(kind='mcq', prompt='Pick A', options=['x', 'y'], correct='A', marks=2), dict(kind='essay', prompt='Explain', answer='key point', marks=2),
          dict(kind='code', prompt='Add', marks=2, sample_in='2 3', sample_out='5', cases=[{'in': '2 3', 'out': '5', 'public': True}, {'in': '1 1', 'out': '2', 'public': False}])]
    return dict(subject_id=2, title='Mixed', topic='Lists', prompt='Do all', questions=qs, **k)
a.post('/api/subjects', json={'subject': 'DS'}); a.post('/api/chapters', json={'subject_id': 2, 'chapter': 'Lists'})
r = s.post('/api/tasks', json=paper(start=fut, exam=True)); assert r.status_code == 200, r.text; pid = r.get_json()['id']
g = t.get(f'/api/tasks/{pid}').get_json(); assert g['locked'] and g['questions'] == [] and t.post(f'/api/tasks/{pid}/submit', json={'answers': {}}).status_code == 403
assert t.get('/api/tasks').get_json()[0]['locked'] and s.get(f'/api/tasks/{pid}').get_json()['editable']
bad = paper(); bad['questions'][2]['cases'] = []; assert s.put(f'/api/tasks/{pid}', json=bad).status_code == 400
assert s.put(f'/api/tasks/{pid}', json=paper(start=(datetime.utcnow() - timedelta(minutes=1)).isoformat() + 'Z', exam=True)).status_code == 200
assert s.put(f'/api/tasks/{pid}', json=paper()).status_code == 409
g = t.get(f'/api/tasks/{pid}').get_json(); assert not g['locked'] and len(g['questions']) == 3 and len(g['questions'][2]['cases']) == 1 and g['questions'][2]['hidden'] == 1 and 'correct' not in g['questions'][0]
sg = s.get(f'/api/tasks/{pid}').get_json(); assert len(sg['questions'][2]['cases']) == 2 and sg['questions'][0]['correct'] == 'A'
from controllers import runner
os.environ['JUDGE0_URL'] = 'http://fake'; runner.run_code = lambda c, l, i: {'stdout': '5\n', 'stderr': '', 'status': 'Accepted'}
qs = [x['id'] for x in g['questions']]
r = t.post(f'/api/tasks/{pid}/submit', json={'answers': {str(qs[0]): 'A', str(qs[1]): 'my answer', str(qs[2]): 'print(5)'}, 'langs': {str(qs[2]): 'Python'}, 'exits': 0})
assert r.status_code == 200 and r.get_json()['score'] == 83, r.text      # mcq 2 + essay 2 + code 1 = 5 of 6
assert t.post(f'/api/tasks/{pid}/submit', json={'answers': {}}).status_code == 409
assert t.get(f'/api/tasks/{pid}/result').status_code == 403 and t.get('/api/tasks').get_json()[0]['can_view'] is False
assert s.post(f'/api/tasks/{pid}/release').status_code == 200
rs = t.get(f'/api/tasks/{pid}/result').get_json(); assert rs['paper'] and [x['got'] for x in rs['items']] == [2, 2, 1] and [c['public'] for c in rs['items'][2]['cases']] == [True, False] and 'in' not in rs['items'][2]['cases'][1]
an = t.get('/api/analysis').get_json(); assert {'MCQ', 'Essay', 'Coding'} <= {k['kind'] for k in an['skills']} and 'Lists' in [x['topic'] for sj in an['subjects'] for x in sj['topics']]
# deletes
assert s.delete(f'/api/questions/{ids[0]}').status_code == 200 and s.get(f'/api/quizzes/{qid}').get_json()['total'] == 1
assert s.delete('/api/chapters/1').status_code == 200 and s.delete('/api/subjects/1').status_code == 403 and a.delete('/api/subjects/1').status_code == 200
print('ALL TESTS PASSED')
