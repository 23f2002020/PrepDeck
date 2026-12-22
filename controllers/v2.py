import os, random, json
from datetime import datetime, timedelta, date, timezone
from types import SimpleNamespace
from flask import current_app as app, request, session, jsonify, abort
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename
from .model import *
from .extras import verify, generate_password_hash, add_user
from . import learn, runner
from .learn import Task, TaskMeta, Sub, TQ, Attempt, grade, grade_detail, ask, time
from sqlalchemy import text as sql

def addcol(table, col, ddl):   # upgrades databases made by earlier versions
    if db.engine.dialect.name != 'sqlite': return
    from sqlalchemy.exc import OperationalError
    try:
        if col not in [r[1] for r in db.session.execute(sql(f'PRAGMA table_info({table})'))]:
            db.session.execute(sql(f'ALTER TABLE {table} ADD COLUMN {col} {ddl}')); db.session.commit()
    except OperationalError:
        db.session.rollback()   # another worker added it first
for t, c, d in (('task', 'topic', 'VARCHAR'), ('task', 'released', 'BOOLEAN DEFAULT 0'), ('sub', 'feedback', 'TEXT'), ('task', 'start', 'DATETIME'),
                ('task', 'legacy', 'BOOLEAN DEFAULT 0'), ('sub', 'pending', 'BOOLEAN DEFAULT 0'), ('sub', 'lang', 'VARCHAR'),
                ('sub', 'teacher_feedback', 'TEXT'), ('sub', 'created_at', 'DATETIME')): addcol(t, c, d)

@app.errorhandler(HTTPException)
def err(e):
    if request.path.startswith(('/api', '/tutor')):
        return jsonify(error={401: 'Please log in', 403: 'Not allowed', 404: 'Not found', 409: 'Already done', 408: 'Time is up'}.get(e.code, e.description)), e.code
    return e

@app.route('/')
def index(): return app.send_static_file('spa.html')

def need(*roles):
    if 'user_id' not in session: abort(401)
    if roles and session['role'] not in roles: abort(403)
STAFF = (0, 2)
def me_json(u): return dict(id=u.id, name=u.fullname, email=u.email, role=u.role, qualification=u.qualification)

@app.post('/api/login')
def api_login():
    j = request.get_json(silent=True) or {}
    u = User_Info.query.filter_by(email=(j.get('email') or '').strip()).first()
    if not u or not verify(u, j.get('password')): abort(400, 'Wrong email or password')
    session.clear(); session.update(user_id=u.id, role=u.role); return jsonify(me_json(u))

@app.post('/api/signup')
def api_signup():
    j = request.get_json(silent=True) or {}
    try: dob = datetime.strptime(j['dob'], '%Y-%m-%d').date(); email = j['email'].strip(); pw = j['password']
    except Exception: abort(400, 'Fill every field, with a valid date of birth')
    if len(pw) < 8: abort(400, 'Password needs 8 or more characters')
    if User_Info.query.filter_by(email=email).first(): abort(400, 'That email already has an account')
    db.session.add(User_Info(email=email, password=generate_password_hash(pw), role=1, fullname=j['name'].strip(), qualification=j.get('qualification') or '-', dob=dob)); db.session.commit()
    return api_login()

@app.post('/api/logout')
def api_logout(): session.clear(); return jsonify(ok=1)

@app.get('/api/me')
def api_me(): need(); return jsonify(me_json(db.session.get(User_Info, session['user_id'])))

@app.put('/api/me')
def api_me_put():
    need(); u = db.session.get(User_Info, session['user_id']); j = request.get_json()
    u.fullname, u.qualification = j.get('name') or u.fullname, j.get('qualification') or u.qualification
    if j.get('new'):
        if not verify(u, j.get('current')) or len(j['new']) < 8: abort(400, 'Current password is wrong, or the new one is too short')
        u.password = generate_password_hash(j['new'])
    db.session.commit(); return jsonify(me_json(u))

def agg():
    names = {s.id: s.subject for s in Subject.query}; out = {}
    for r in QuizResult.query:
        q = r.quiz
        if q and q.totalMarks and q.chapter_ref: out.setdefault(r.user_id, {}).setdefault(names.get(q.chapter_ref.subject_id, 'Other'), []).append(100 * r.score / q.totalMarks)
    for s, t in db.session.query(Sub, Task).filter(Sub.task_id == Task.id):
        if s.score is not None and not s.pending and (not t.exam or t.released): out.setdefault(s.user_id, {}).setdefault(names.get(t.subject_id, 'Other'), []).append(s.score)
    return out
mean = lambda l: round(sum(l) / len(l)) if l else 0
def overall(d): return mean([x for v in d.values() for x in v])

def board():
    data, rows = agg(), []
    for u in User_Info.query.filter_by(role=1):
        if u.id in data: rows.append(dict(id=u.id, name=u.fullname, avg=overall(data[u.id]), demo=u.email.endswith('@demo.prepdeck')))
    rows.sort(key=lambda r: -r['avg'])
    for i, r in enumerate(rows): r['rank'] = i + 1
    return rows

@app.get('/api/board')
def api_board(): need(); return jsonify(board())

def tree(): return [dict(id=s.id, subject=s.subject, description=s.description, chapters=[dict(id=c.id, chapter=c.chapter, quizzes=len(c.quizzes), notes=len(c.content)) for c in s.chapters]) for s in Subject.query]

@app.get('/api/subjects')
def api_subjects(): need(); return jsonify(tree())

@app.get('/api/home')
def api_home():
    need(); uid, role = session['user_id'], session['role']; data = agg(); b = board()
    tasks = Task.query.order_by(Task.id.desc()).all(); done = {s.task_id: s.score for s in Sub.query.filter_by(user_id=uid)}
    tl = [dict(id=t.id, title=t.title, exam=t.exam, done=t.id in done) for t in tasks[:5]]
    out = dict(subjects=tree(), tasks=tl, board=b[:5])
    if role == 1:
        mine = data.get(uid, {}); r = next((x['rank'] for x in b if x['id'] == uid), 0)
        out.update(stats=dict(quizzes=QuizResult.query.filter_by(user_id=uid).count(), avg=overall(mine), pending=len([t for t in tasks if t.id not in done]), rank=r),
                   plan=[dict(subject=k, avg=mean(v)) for k, v in mine.items()], me=next((x for x in b if x['id'] == uid), None))
    else:
        by = {}
        for d in data.values():
            for k, v in d.items(): by.setdefault(k, []).extend(v)
        out.update(stats=dict(students=User_Info.query.filter_by(role=1).count(), subjects=Subject.query.count(), tasks=len(tasks), attempts=QuizResult.query.count()),
                   plan=[dict(subject=k, avg=mean(v)) for k, v in by.items()],
                   recent=[dict(who=r.User_info_ref.fullname, quiz=r.quiz.title, pct=round(100 * r.score / (r.quiz.totalMarks or 1))) for r in QuizResult.query.order_by(QuizResult.id.desc()).limit(6) if r.quiz])
    return jsonify(out)

# ---- content management
@app.post('/api/subjects')
def subject_add():
    need(*STAFF); j = request.get_json(); db.session.add(Subject(subject=j['subject'].strip(), description=j.get('description'))); db.session.commit(); return jsonify(ok=1)

def drop_quiz(q):
    UserAnswers.query.filter_by(quiz_id=q.id).delete(); QuizResult.query.filter_by(quiz_id=q.id).delete(); db.session.delete(q)
def drop_chapter(c):
    for q in list(c.quizzes): drop_quiz(q)
    content.query.filter_by(chapter_id=c.id).delete(); db.session.delete(c)

@app.delete('/api/subjects/<int:i>')
def subject_del(i):
    need(0); s = db.get_or_404(Subject, i)
    for c in list(s.chapters): drop_chapter(c)
    for t in Task.query.filter_by(subject_id=i):
        Sub.query.filter_by(task_id=t.id).delete(); TaskMeta.query.filter_by(task_id=t.id).delete(); Attempt.query.filter_by(task_id=t.id).delete(); TQ.query.filter_by(task_id=t.id).delete(); db.session.delete(t)
    db.session.delete(s); db.session.commit(); return jsonify(ok=1)

@app.post('/api/chapters')
def chapter_add():
    need(*STAFF); j = request.get_json(); db.get_or_404(Subject, j['subject_id'])
    db.session.add(Chapter(subject_id=j['subject_id'], chapter=j['chapter'].strip(), description=j.get('description'))); db.session.commit(); return jsonify(ok=1)

@app.delete('/api/chapters/<int:i>')
def chapter_del(i): need(*STAFF); drop_chapter(db.get_or_404(Chapter, i)); db.session.commit(); return jsonify(ok=1)

@app.get('/api/chapters/<int:i>')
def chapter_get(i):
    need(); c = db.get_or_404(Chapter, i); uid = session['user_id']
    res = {r.quiz_id: r for r in QuizResult.query.filter_by(user_id=uid)}
    return jsonify(id=c.id, chapter=c.chapter, description=c.description, subject=c.subject_ref.subject,
        content=[dict(id=x.id, title=x.title, type=x.content_type, path=x.file_path) for x in c.content],
        quizzes=[dict(id=q.id, title=q.title, duration=q.duration, marks=q.totalMarks, count=q.totalNoQues, passing=q.passingMarks, score=(rr.score if (rr := res.get(q.id)) else None)) for q in c.quizzes])

@app.post('/api/chapters/<int:i>/content')
def content_add(i):
    need(*STAFF); db.get_or_404(Chapter, i); f, title = request.files.get('file'), request.form.get('title', '').strip()
    if f and f.filename:
        ext = f.filename.rsplit('.', 1)[-1].lower()
        if ext not in ('pdf', 'pptx', 'docx', 'png', 'jpg'): abort(400, 'Use pdf, pptx, docx, png or jpg')
        d = os.path.join(app.root_path, 'static/uploads', str(i), 'pdf'); os.makedirs(d, exist_ok=True)
        name = secure_filename(f.filename); f.save(os.path.join(d, name)); path, kind = f'{i}/pdf/{name}', ext
    else:
        path = request.form.get('link', '').strip(); kind = 'link'
        if not path.startswith('https://'): abort(400, 'Choose a file, or paste an https link (YouTube or Drive)')
    db.session.add(content(title=title or 'Untitled', chapter_id=i, content_type=kind, file_path=path)); db.session.commit(); return jsonify(ok=1)

@app.delete('/api/content/<int:i>')
def content_del(i): need(*STAFF); db.session.delete(db.get_or_404(content, i)); db.session.commit(); return jsonify(ok=1)

@app.post('/api/quizzes')
def quiz_add():
    need(*STAFF); j = request.get_json(); db.get_or_404(Chapter, j['chapter_id'])
    q = Quiz(chapter_id=j['chapter_id'], title=j['title'].strip(), duration=int(j.get('duration') or 10), passingMarks=int(j.get('passing') or 0), deadline=datetime.utcnow() + timedelta(days=60))
    db.session.add(q); db.session.commit(); return jsonify(id=q.id)

@app.delete('/api/quizzes/<int:i>')
def quiz_del(i): need(*STAFF); drop_quiz(db.get_or_404(Quiz, i)); db.session.commit(); return jsonify(ok=1)

def opts(x): return [dict(k=chr(65 + n), t=o) for n, o in enumerate([x.option1, x.option2, x.option3, x.option4]) if o]
def retotal(q): db.session.flush(); db.session.refresh(q); q.totalNoQues = len(q.questions); q.totalMarks = sum(x.marks for x in q.questions)

@app.get('/api/quizzes/<int:i>')
def quiz_get(i):
    need(); q = db.get_or_404(Quiz, i); staff = session['role'] in STAFF
    done = QuizResult.query.filter_by(user_id=session['user_id'], quiz_id=i).first()
    qs = [dict(id=x.id, q=x.question, type=x.question_type, marks=x.marks, options=opts(x), **(dict(correct=x.correct, answer=x.numeric_answer, why=x.explanation) if staff else {})) for x in q.questions]
    return jsonify(id=q.id, title=q.title, duration=q.duration, chapter_id=q.chapter_id, passing=q.passingMarks, total=q.totalMarks, questions=qs, done=bool(done), score=done.score if done else None, staff=staff)

@app.post('/api/quizzes/<int:i>/questions')
def question_add(i):
    need(*STAFF); q = db.get_or_404(Quiz, i); j = request.get_json(); o = [x.strip() for x in j.get('options', []) if x.strip()]
    x = Question(quiz_id=i, question=j['q'].strip(), question_type=j['type'], marks=max(1, int(j.get('marks') or 1)), explanation=j.get('why') or 'NA', answer_type=j['type'])
    if j['type'] == 'numeric':
        try: x.numeric_answer, x.tolerance = float(j['answer']), float(j.get('tolerance') or 0)
        except (KeyError, ValueError): abort(400, 'Enter the numeric answer')
    else:
        if len(o) < 2 or j.get('correct') not in 'ABCD'[:len(o)]: abort(400, 'Give 2 to 4 options and pick the correct one')
        x.option1, x.option2, x.option3, x.option4 = (o + [None] * 4)[:4]; x.correct = j['correct']
    db.session.add(x); retotal(q); db.session.commit(); return jsonify(ok=1)

@app.delete('/api/questions/<int:i>')
def question_del(i):
    need(*STAFF); x = db.get_or_404(Question, i); q = x.quiz
    UserAnswers.query.filter_by(question_id=i).delete(); db.session.delete(x); retotal(q); db.session.commit(); return jsonify(ok=1)

@app.post('/api/quizzes/<int:i>/submit')
def quiz_submit(i):
    need(1); uid = session['user_id']; q = db.get_or_404(Quiz, i)
    if QuizResult.query.filter_by(user_id=uid, quiz_id=i).first(): abort(409)
    j = request.get_json() or {}; ans = j.get('answers', {}); score, review = 0, []
    for x in q.questions:
        a = ans.get(str(x.id))
        if x.question_type == 'numeric':
            try: v = float(a); good = abs(v - x.numeric_answer) <= (x.tolerance or 0)
            except (TypeError, ValueError): v, good = None, False
            db.session.add(UserAnswers(user_id=uid, quiz_id=i, question_id=x.id, numeric_answer=v, is_correct=good)); right = x.numeric_answer
        else:
            good = a == x.correct; right = next((o['t'] for o in opts(x) if o['k'] == x.correct), x.correct)
            db.session.add(UserAnswers(user_id=uid, quiz_id=i, question_id=x.id, selected_answer=a, is_correct=good))
        score += x.marks if good else 0
        review.append(dict(q=x.question, good=good, right=right, why=x.explanation if x.explanation != 'NA' else ''))
    db.session.add(QuizResult(user_id=uid, quiz_id=i, score=score, time_taken=int(j.get('seconds') or 0))); db.session.commit()
    return jsonify(score=score, total=q.totalMarks, passed=score >= q.passingMarks, review=review)

# ---- assignments
def iso(d): return d.isoformat() + 'Z' if d else None
def parse_start(s):
    if not s: return None
    try: d = datetime.fromisoformat(s.replace('Z', '+00:00'))
    except ValueError: abort(400, 'That start time is not valid')
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d

def qjson(x, full):
    d = json.loads(x.data or '{}'); o = dict(id=x.id, kind=x.kind, prompt=x.prompt, marks=x.marks)
    if x.kind == 'mcq':
        o['options'] = d['options']
        if full: o.update(correct=d['correct'], why=d.get('why', ''))
    if x.kind == 'essay' and full: o['answer'] = d.get('answer', '')
    if x.kind == 'code':
        o.update(sample_in=d.get('sample_in', ''), sample_out=d.get('sample_out', ''), cases=[c for c in d['cases'] if full or c['public']], hidden=len([c for c in d['cases'] if not c['public']]))
    return o

def validate_qs(qs):
    """Validate builder questions first, so a bad edit never deletes the old ones."""
    if not qs: abort(400, 'Add at least one question')
    out = []
    for n, q in enumerate(qs):
        k, p = q.get('kind'), (q.get('prompt') or '').strip(); w = f'Question {n + 1}: '
        if k not in ('mcq', 'essay', 'code') or not p: abort(400, w + 'write the question text')
        if k == 'mcq':
            o = [x.strip() for x in q.get('options', []) if x.strip()]
            if len(o) < 2 or q.get('correct') not in list('ABCD'[:len(o)]): abort(400, w + 'give 2 to 4 options and pick the correct one')
            d = dict(options=o, correct=q['correct'], why=q.get('why', ''))
        elif k == 'essay':
            d = dict(answer=(q.get('answer') or '').strip())
            if not d['answer']: abort(400, w + 'add a model answer or key points')
        else:
            cases = [{'in': str(c.get('in', '')), 'out': str(c.get('out', '')), 'public': bool(c.get('public'))} for c in q.get('cases', []) if str(c.get('out', '')).strip()]
            if not cases: abort(400, w + 'add at least one test case with an expected output')
            d = dict(sample_in=q.get('sample_in', ''), sample_out=q.get('sample_out', ''), cases=cases)
        out.append(dict(kind=k, prompt=p, marks=max(1, int(q.get('marks') or 1)), data=json.dumps(d)))
    return out

def build_qs(tid, qs):
    rows = []
    for n, q in enumerate(validate_qs(qs)):
        x = TQ(task_id=tid, pos=n, **q); db.session.add(x); rows.append(x)
    db.session.flush(); return rows

def remap_subs(t, old_ids, new_rows):
    """Keep existing submissions attached after questions are rebuilt (matched by position)."""
    if not old_ids: return
    new_by_pos = {x.pos: x for x in new_rows}
    for s in Sub.query.filter_by(task_id=t.id):
        try: ans = json.loads(s.text or '{}')
        except Exception: ans = {}
        if not isinstance(ans, dict): ans = {}
        try: res = json.loads(s.feedback or '[]')
        except Exception: res = []
        if not isinstance(res, list): res = []
        new_ans, new_res = {}, []
        for pos, old_id in enumerate(old_ids):
            x = new_by_pos.get(pos)
            if not x: continue
            if str(old_id) in ans: new_ans[str(x.id)] = ans[str(old_id)]
            r = next((r for r in res if r.get('id') == old_id), None)
            if r: new_res.append(dict(r, id=x.id, kind=x.kind, marks=x.marks,
                                      got=None if r.get('got') is None else min(r['got'], x.marks)))
        for x in new_rows[len(old_ids):]:   # questions added after students submitted
            new_res.append(dict(id=x.id, kind=x.kind, marks=x.marks, got=0, note='Added after this submission.'))
        s.text, s.feedback = json.dumps(new_ans), json.dumps(new_res)
        s.pending = any(r.get('pending') or r.get('got') is None for r in new_res)
        s.score = paper_pct(new_res)

def paper_pct(res):
    earned = sum(r['got'] for r in res if r.get('got') is not None)
    graded = sum(r['marks'] for r in res if r.get('got') is not None)
    return round(100 * earned / graded) if graded else None

def paper_save(t, j, link):
    rows_q = validate_qs(j.get('questions'))   # validate before touching anything
    if t is None: t = Task(kind='paper', answer=''); db.session.add(t)
    t.topic, t.subject_id, t.title = (j.get('topic') or '').strip() or None, int(j['subject_id']), j['title'].strip()
    t.exam, t.prompt, t.link, t.start = bool(j.get('exam')), j.get('prompt') or '', link, parse_start(j.get('start'))
    db.session.flush()
    old_ids = [x.id for x in TQ.query.filter_by(task_id=t.id).order_by(TQ.pos)]
    TQ.query.filter_by(task_id=t.id).delete(); TaskMeta.query.filter_by(task_id=t.id).delete()
    rows = []
    for n, q in enumerate(rows_q):
        x = TQ(task_id=t.id, pos=n, **q); db.session.add(x); rows.append(x)
    db.session.flush(); remap_subs(t, old_ids, rows)
    if str(j.get('minutes') or '').isdigit() and int(j['minutes']): db.session.add(TaskMeta(task_id=t.id, minutes=int(j['minutes'])))
    db.session.commit(); return jsonify(id=t.id)

def editable(t):   # editing closes when the test starts; older assignments stay editable so they can be converted
    if t.kind != 'paper' or t.legacy: return True
    return t.start > datetime.utcnow() if t.start else not Sub.query.filter_by(task_id=t.id).first()

def legacy_question(t):
    """An older single-question assignment as one builder question (lossless)."""
    if t.kind == 'code':
        try: cases = [{'in': str(i), 'out': str(o), 'public': True} for i, o in json.loads(t.answer)]
        except Exception: cases = [{'in': '', 'out': t.answer, 'public': True}]
        return dict(kind='code', prompt=t.prompt, marks=100, sample_in=cases[0]['in'] if cases else '',
                    sample_out=cases[0]['out'] if cases else '', cases=cases)
    return dict(kind='essay', prompt=t.prompt, marks=100, answer=t.answer)

def convert_legacy(t):
    """Convert an older assignment in place to the multi-question format.

    Title, subject, topic, exam mode, link, start time, time limit and every
    existing submission are preserved; submission answers/results are
    re-keyed to the new question so they still display and mark as before.
    """
    if t.kind == 'paper': return t
    q = legacy_question(t); subs = Sub.query.filter_by(task_id=t.id).all()
    t.kind, t.legacy = 'paper', True
    rows = build_qs(t.id, [q]); x = rows[0]
    for s in subs:
        got = None if s.score is None else round(x.marks * s.score / 100)
        pending = bool(s.pending) or s.score is None
        s.text = json.dumps({str(x.id): s.text or ''})
        s.feedback = json.dumps([dict(id=x.id, kind=x.kind, marks=x.marks, got=got, pending=pending,
                                      provisional=pending and got is not None, lang=s.lang,
                                      note=s.feedback or ('Waiting for teacher review.' if pending else ''))])
        s.pending = pending
    db.session.commit(); return t

@app.post('/api/tasks/<int:i>/convert')
def task_convert(i):
    need(*STAFF); t = convert_legacy(db.get_or_404(Task, i)); return jsonify(id=t.id, paper=True, legacy=True)

@app.put('/api/tasks/<int:i>')
def task_edit(i):
    need(*STAFF); t = db.get_or_404(Task, i)
    if not editable(t): abort(409, 'This test has started, so it can no longer be edited')
    j = request.get_json(); link = j.get('link') or None
    if link and not link.startswith('https://'): abort(400, 'Links must start with https://')
    if t.kind != 'paper': convert_legacy(t)   # editing an older assignment converts it, keeping submissions
    return paper_save(t, j, link)

def code_grade(d, code, lang, marks):
    lang = lang or 'Python'
    try:
        p, cs = runner.grade_cases(d['cases'], code, lang)
    except runner.RunnerUnavailable as e:
        return dict(got=None, pending=True, lang=lang, note=f'{e} This answer waits for teacher review.')
    except Exception:
        app.logger.exception('runner')
        return dict(got=None, pending=True, lang=lang, note='The code runner failed, so this answer waits for teacher review.')
    return dict(got=round(marks * p / len(cs)), pending=False, lang=lang, cases=cs,
                note=f'Passed {p} of {len(cs)} test cases.')

def clamp_exits(v):
    try: return max(0, min(99, int(v or 0)))
    except (TypeError, ValueError): return 0

def paper_submit(t, j, uid):
    ans, langs = j.get('answers') or {}, j.get('langs') or {}; res = []
    for x in TQ.query.filter_by(task_id=t.id).order_by(TQ.pos):
        d = json.loads(x.data); a = ans.get(str(x.id))
        r = dict(id=x.id, kind=x.kind, marks=x.marks, got=None, note='', pending=False, provisional=False)
        if x.kind == 'mcq': r['got'] = x.marks if a == d['correct'] else 0
        elif x.kind == 'essay':
            if (a or '').strip():
                g = grade_detail(SimpleNamespace(kind='written', prompt=x.prompt, answer=d['answer']), a[:10000], None)
                r.update(note=g['note'], pending=g['pending'], provisional=g['provisional'],
                         got=None if g['score'] is None else round(x.marks * g['score'] / 100))
            else: r['got'] = 0
        elif not (a or '').strip(): r['got'] = 0
        else: r.update(code_grade(d, a[:20000], langs.get(str(x.id)), x.marks))
        res.append(r)
    pct = paper_pct(res); pending = any(r['pending'] or r['got'] is None for r in res)
    db.session.add(Sub(task_id=t.id, user_id=uid, text=json.dumps(ans), score=pct, pending=pending,
                       exits=clamp_exits(j.get('exits')), feedback=json.dumps(res))); db.session.commit()
    return jsonify(score=pct, pending=pending,
                   message='Submitted. Some answers are waiting for teacher review.' if pending else '')

@app.get('/api/tasks')
def tasks_list():
    need(); mine = {s.task_id: s for s in Sub.query.filter_by(user_id=session['user_id'])}; names = {s.id: s.subject for s in Subject.query}
    def seen(t): return t.id in mine and (not t.exam or t.released)
    return jsonify([dict(id=t.id, title=t.title, kind=t.kind, exam=t.exam, topic=t.topic, start=iso(t.start), locked=bool(t.start and t.start > datetime.utcnow() and session['role'] == 1), subject=names.get(t.subject_id, ''), done=t.id in mine, can_view=seen(t), pending=bool(t.id in mine and mine[t.id].pending), score=mine[t.id].score if seen(t) else None) for t in Task.query.order_by(Task.id.desc())])

@app.post('/api/tasks')
def task_add():
    need(*STAFF); j = request.get_json(); link = j.get('link') or None
    if link and not link.startswith('https://'): abort(400, 'Links must start with https://')
    if 'questions' in j: return paper_save(None, j, link)
    if j['kind'] == 'code':
        try: ok = json.loads(j['answer']) and all(len(c) == 2 for c in json.loads(j['answer']))
        except Exception: ok = False
        if not ok: abort(400, 'Test cases look like [["2 3","5"]]')
    t = Task(topic=(j.get('topic') or '').strip() or None, subject_id=int(j['subject_id']), title=j['title'].strip(), kind=j['kind'], exam=bool(j.get('exam')), prompt=j['prompt'], answer=j['answer'], link=link)
    db.session.add(t); db.session.flush()
    if str(j.get('minutes') or '').isdigit(): db.session.add(TaskMeta(task_id=t.id, minutes=int(j['minutes'])))
    db.session.commit(); return jsonify(id=t.id)

def attempt_for(t, uid):
    """Get or create the student's server-side attempt (timer start)."""
    a = Attempt.query.filter_by(task_id=t.id, user_id=uid).first()
    if not a:
        a = Attempt(task_id=t.id, user_id=uid, started_at=datetime.utcnow())
        db.session.add(a)
        try:
            db.session.commit()
        except Exception:   # another worker created it first
            db.session.rollback()
            a = Attempt.query.filter_by(task_id=t.id, user_id=uid).first()
    return a

@app.get('/api/tasks/<int:i>')
def task_get(i):
    need(); t = db.get_or_404(Task, i); uid = session['user_id']
    mine = Sub.query.filter_by(task_id=i, user_id=uid).first()
    # The time limit applies whether or not this is exam mode. (Previously
    # meta was only loaded for exams, so a timed practice test got left=0
    # and the student saw no timer at all.)
    meta = db.session.get(TaskMeta, i)
    locked = bool(session['role'] == 1 and t.kind == 'paper' and t.start and t.start > datetime.utcnow())
    elapsed, left = 0, 0
    if session['role'] == 1 and not mine and not locked:
        a = attempt_for(t, uid)
        elapsed = max(0, int((datetime.utcnow() - a.started_at).total_seconds()))
        if meta: left = meta.minutes * 60 - elapsed
    view = bool(mine) and (not t.exam or t.released)
    out = dict(id=t.id, title=t.title, kind=t.kind, exam=t.exam, topic=t.topic, released=bool(t.released),
               can_view=view, prompt=t.prompt, link=t.link, done=bool(mine), score=mine.score if view else None,
               minutes=meta.minutes if meta else None, elapsed=elapsed, left=left, langs=list(learn_langs()))
    if session['role'] in STAFF: out['subs'] = [dict(id=s.id, who=(u.fullname if (u := db.session.get(User_Info, s.user_id)) else 'Deleted user'), score=s.score, exits=s.exits, pending=bool(s.pending)) for s in Sub.query.filter_by(task_id=i)]
    if t.kind != 'paper' and session['role'] in STAFF:
        # Older single-question assignment, shown in builder format; saving converts it in place.
        q = legacy_question(t)
        out.update(paper=True, legacy=True, subject_id=t.subject_id, start=iso(t.start), locked=False, editable=True,
                   questions=[dict(q, id=None)])
    if t.kind == 'paper':
        st = session['role'] in STAFF
        qs = TQ.query.filter_by(task_id=i).order_by(TQ.pos).all()
        out.update(paper=True, subject_id=t.subject_id, start=iso(t.start), locked=locked, editable=editable(t) if st else False,
                   questions=[] if locked or (not st and mine and t.exam) else [qjson(x, st) for x in qs])
    return jsonify(out)

@app.post('/api/run')
def api_run():
    """Run code against custom input + public/sample cases. Never submits,
    never affects marks, and never reveals private test cases."""
    need(); j = request.get_json(silent=True) or {}
    code, lang = (j.get('code') or '')[:20000], j.get('lang') or 'Python'
    stdin = (j.get('input') or '')[:10000]
    if lang not in runner.LANGS: abort(400, 'Unknown language')
    if not code.strip(): return jsonify(error='Write some code first.')
    cases = []
    if j.get('task_id') and j.get('question_id'):
        x = TQ.query.filter_by(id=j['question_id'], task_id=j['task_id']).first()
        if x and x.kind == 'code':
            d = json.loads(x.data or '{}')
            cases = [c for c in d.get('cases', []) if c.get('public')][:10]
    try:
        r = runner.run_code(code, lang, stdin)
        out = dict(stdout=(r.get('stdout') or '')[:8000], stderr=(r.get('stderr') or '')[:4000],
                   status=r.get('status', ''), timed_out=bool(r.get('timed_out')), cases=[])
        for c in cases:
            cr = runner.run_code(code, lang, c.get('in', ''))
            actual = (cr.get('stdout') or '').strip()
            out['cases'].append(dict(**{'in': c.get('in', ''), 'out': c.get('out', '')}, actual=actual[:2000],
                                     ok=actual == str(c.get('out', '')).strip(),
                                     stderr=(cr.get('stderr') or '').strip()[:1000], status=cr.get('status', '')))
        return jsonify(out)
    except runner.RunnerUnavailable as e:
        return jsonify(error=str(e))
    except Exception:
        app.logger.exception('run')
        return jsonify(error='The code runner failed. Try again, or submit and a teacher will review it.')

def learn_langs():
    from .learn import LANGS; return LANGS

@app.post('/api/tasks/<int:i>/submit')
def task_submit(i):
    need(1); t = db.get_or_404(Task, i); uid = session['user_id']; old = Sub.query.filter_by(task_id=i, user_id=uid).first(); meta = db.session.get(TaskMeta, i)
    if t.exam and old: abort(409)
    if meta:
        a = Attempt.query.filter_by(task_id=i, user_id=uid).first()
        if a and (datetime.utcnow() - a.started_at).total_seconds() > meta.minutes * 60 + 30: abort(408, 'Time is up')
    if t.kind == 'paper':
        if t.start and t.start > datetime.utcnow(): abort(403, 'This test is locked until it starts')
        return paper_submit(t, request.get_json() or {}, uid)
    j = request.get_json() or {}; text = (j.get('text') or '')[:20000]
    s = Sub(task_id=i, user_id=uid, text=text, exits=clamp_exits(j.get('exits')), lang=j.get('lang')); db.session.add(s); db.session.commit()
    g = grade_detail(t, text, j.get('lang'))
    s.score, s.feedback, s.pending = g['score'], g['note'], g['pending']; db.session.commit()
    return jsonify(score=s.score, pending=s.pending, message='' if t.exam else g['note'])

@app.get('/api/tasks/<int:i>/result')
def task_result(i):
    need(); t = db.get_or_404(Task, i); s = Sub.query.filter_by(task_id=i, user_id=session['user_id']).order_by(Sub.id.desc()).first_or_404()
    if t.exam and not t.released: abort(403, 'Results are locked until your teacher releases them')
    if t.kind == 'paper':
        qs = {x.id: x for x in TQ.query.filter_by(task_id=i)}; ans = json.loads(s.text or '{}'); items = []
        for r in json.loads(s.feedback or '[]'):
            x = qs.get(r['id'])
            if not x: continue
            d = json.loads(x.data); it = dict(kind=x.kind, prompt=x.prompt, marks=x.marks, got=r['got'], note=r.get('note', ''), yours=ans.get(str(x.id)),
                                              pending=bool(r.get('pending') or r['got'] is None), provisional=bool(r.get('provisional')),
                                              teacher_feedback=r.get('teacher_feedback', ''), lang=r.get('lang'))
            if x.kind == 'mcq': it.update(options=d['options'], right=d['correct'])
            elif x.kind == 'essay': it['model'] = d['answer']
            else: it.update(cases=r.get('cases', []))
            items.append(it)
        return jsonify(paper=True, title=t.title, topic=t.topic, exam=t.exam, score=s.score, pending=bool(s.pending),
                       teacher_feedback=s.teacher_feedback or '', exits=s.exits, items=items)
    cases = json.loads(t.answer) if t.kind == 'code' else None
    return jsonify(title=t.title, topic=t.topic, kind=t.kind, exam=t.exam, prompt=t.prompt, score=s.score, pending=bool(s.pending),
                   feedback=s.feedback, teacher_feedback=s.teacher_feedback or '', yours=s.text,
                   model=None if cases else t.answer, cases=cases, exits=s.exits)

@app.post('/api/tasks/<int:i>/release')
def task_release(i): need(*STAFF); db.get_or_404(Task, i).released = True; db.session.commit(); return jsonify(ok=1)

# ---- teacher grading queue
def grading_items(s, t):
    """Normalised per-question view of a submission for the grading screen."""
    if t.kind == 'paper':
        qs = {x.id: x for x in TQ.query.filter_by(task_id=t.id)}
        try: ans = json.loads(s.text or '{}')
        except Exception: ans = {}
        items = []
        for r in json.loads(s.feedback or '[]'):
            x = qs.get(r['id'])
            if not x: continue
            d = json.loads(x.data)
            it = dict(id=x.id, kind=x.kind, prompt=x.prompt, marks=x.marks, got=r.get('got'),
                      pending=bool(r.get('pending') or r.get('got') is None), provisional=bool(r.get('provisional')),
                      note=r.get('note', ''), teacher_feedback=r.get('teacher_feedback', ''),
                      yours=ans.get(str(x.id)), lang=r.get('lang'), cases=r.get('cases', []))
            if x.kind == 'mcq': it.update(options=d['options'], right=d['correct'])
            elif x.kind == 'essay': it['model'] = d['answer']
            else: it['test_cases'] = d['cases']
            items.append(it)
        return items
    q = legacy_question(t)
    return [dict(id=None, kind=q['kind'], prompt=t.prompt, marks=100, got=s.score,
                 pending=bool(s.pending) or s.score is None, provisional=bool(s.pending) and s.score is not None,
                 note=s.feedback or '', teacher_feedback=s.teacher_feedback or '', yours=s.text, lang=s.lang,
                 cases=[], model=q.get('answer'), test_cases=q.get('cases'))]

def grading_json(s):
    t = db.get_or_404(Task, s.task_id); u = db.session.get(User_Info, s.user_id)
    names = {x.id: x.subject for x in Subject.query}
    return dict(id=s.id, task_id=t.id, title=t.title, kind=t.kind, exam=t.exam, topic=t.topic,
                subject=names.get(t.subject_id, ''), student=u.fullname if u else '?', score=s.score,
                pending=bool(s.pending), exits=s.exits, teacher_feedback=s.teacher_feedback or '',
                items=grading_items(s, t))

@app.get('/api/grading')
def grading_list():
    need(*STAFF)
    rows = Sub.query.filter((Sub.pending == True) | (Sub.score == None)).order_by(Sub.id).all()  # noqa: E712
    out = []
    for s in rows:
        g = grading_json(s); g['waiting'] = sum(1 for it in g.pop('items') if it['pending']); out.append(g)
    return jsonify(out)

@app.get('/api/grading/<int:i>')
def grading_get(i):
    need(*STAFF); return jsonify(grading_json(db.get_or_404(Sub, i)))

@app.post('/api/grading/<int:i>')
def grading_save(i):
    need(*STAFF); s = db.get_or_404(Sub, i); t = db.get_or_404(Task, s.task_id); j = request.get_json() or {}
    if 'feedback' in j: s.teacher_feedback = (j.get('feedback') or '').strip() or None
    if t.kind == 'paper':
        res = json.loads(s.feedback or '[]'); by_id = {r['id']: r for r in res}
        for it in j.get('items') or []:
            r = by_id.get(it.get('id'))
            if not r: abort(400, 'Unknown question in this submission')
            try: got = float(it['got'])
            except (KeyError, TypeError, ValueError): abort(400, 'Enter marks for every question you grade')
            if got < 0 or got > r['marks']: abort(400, f"Marks must be between 0 and {r['marks']}")
            r['got'] = int(got) if got == int(got) else got
            r['pending'] = r['provisional'] = False
            if it.get('feedback') is not None: r['teacher_feedback'] = str(it['feedback']).strip()
        s.feedback = json.dumps(res); s.score = paper_pct(res)
        s.pending = any(r.get('pending') or r.get('got') is None for r in res)
    else:
        try: score = float(j['score'])
        except (KeyError, TypeError, ValueError): abort(400, 'Enter a score between 0 and 100')
        if score < 0 or score > 100: abort(400, 'Enter a score between 0 and 100')
        s.score = int(score) if score == int(score) else round(score); s.pending = False
    db.session.commit(); return jsonify(grading_json(s))

@app.get('/api/quizzes/<int:i>/review')
def quiz_review(i):
    need(1); q = db.get_or_404(Quiz, i); uid = session['user_id']; r = QuizResult.query.filter_by(user_id=uid, quiz_id=i).first_or_404()
    ua = {a.question_id: a for a in UserAnswers.query.filter_by(user_id=uid, quiz_id=i)}; items = []
    for x in q.questions:
        a = ua.get(x.id)
        if x.question_type == 'numeric': yours, right = (a.numeric_answer if a else None), x.numeric_answer
        else: yours = next((o['t'] for o in opts(x) if a and o['k'] == a.selected_answer), None); right = next((o['t'] for o in opts(x) if o['k'] == x.correct), x.correct)
        items.append(dict(q=x.question, good=bool(a and a.is_correct), yours=yours, right=right, why=x.explanation if x.explanation != 'NA' else ''))
    return jsonify(score=r.score, total=q.totalMarks, passed=r.score >= q.passingMarks, items=items)

def sub_entry(s, t, names):
    e = dict(subject=names.get(t.subject_id, 'Other'), topic=t.topic or t.title, kind='Paper' if t.kind == 'paper' else 'Coding' if t.kind == 'code' else 'Written', pct=s.score, title=t.title, at=datetime.utcnow())
    if t.kind == 'paper':
        lab, g = {'mcq': 'MCQ', 'essay': 'Essay', 'code': 'Coding'}, {}
        for r in json.loads(s.feedback or '[]'):
            if r.get('got') is not None and not r.get('pending') and r['marks']: g.setdefault(lab[r['kind']], []).append(100 * r['got'] / r['marks'])
        e['parts'] = {k: mean(v) for k, v in g.items()}
    return e

def entries(uid):
    names = {s.id: s.subject for s in Subject.query}; out = []
    for r in QuizResult.query.filter_by(user_id=uid):
        q = r.quiz
        if q and q.totalMarks and q.chapter_ref: out.append(dict(subject=names.get(q.chapter_ref.subject_id, 'Other'), topic=q.chapter_ref.chapter, kind='Quizzes', pct=round(100 * r.score / q.totalMarks), title=q.title, at=r.date_taken))
    for s, t in db.session.query(Sub, Task).filter(Sub.task_id == Task.id, Sub.user_id == uid):
        if s.score is not None and not s.pending and (not t.exam or t.released): out.append(sub_entry(s, t, names))
    return out

def groups(rows, key):
    g = {}
    for r in rows: g.setdefault(key(r), []).append(r['pct'])
    return g

def skill_groups(rows):
    g = {}
    for r in rows:
        for k, v in (r.get('parts') or {r['kind']: r['pct']}).items(): g.setdefault(k, []).append(v)
    return g

@app.get('/api/analysis')
def api_analysis():
    need(); uid = request.args.get('user', type=int) if session['role'] in STAFF else session['user_id']; uid = uid or session['user_id']; rows = entries(uid)
    topics = sorted(({'subject': k[0], 'topic': k[1], 'pct': mean(v)} for k, v in groups(rows, lambda r: (r['subject'], r['topic'])).items()), key=lambda x: x['pct'])
    subjects = [dict(subject=k, pct=mean(v), topics=[t for t in topics if t['subject'] == k]) for k, v in groups(rows, lambda r: r['subject']).items()]
    hist = sorted(rows, key=lambda r: r['at'], reverse=True)[:8]
    return jsonify(overall=mean([r['pct'] for r in rows]), subjects=subjects, focus=[t for t in topics if t['pct'] < 60][:4], strong=[t for t in reversed(topics) if t['pct'] >= 75][:4],
                   skills=[dict(kind=k, pct=mean(v)) for k, v in skill_groups(rows).items()], history=[dict(title=h['title'], subject=h['subject'], kind=h['kind'], pct=h['pct']) for h in hist])

@app.post('/api/tasks/<int:i>/hint')
def task_hint(i):
    need(1); t = db.get_or_404(Task, i)
    if t.exam or t.kind != 'code': abort(403)
    return jsonify(text=ask('Problem: ' + t.prompt, 'Student code:\n' + (request.get_json().get('text') or '')[:8000], 'You are a coding mentor. Point out bugs and give one hint. Never write the full solution.'))

@app.delete('/api/tasks/<int:i>')
def task_del(i):
    need(*STAFF); Sub.query.filter_by(task_id=i).delete(); TaskMeta.query.filter_by(task_id=i).delete(); TQ.query.filter_by(task_id=i).delete(); Attempt.query.filter_by(task_id=i).delete(); db.session.delete(db.get_or_404(Task, i)); db.session.commit(); return jsonify(ok=1)

# ---- people
@app.get('/api/students')
def students():
    need(*STAFF); data = agg()
    return jsonify([dict(id=u.id, name=u.fullname, email=u.email, avg=overall(data.get(u.id, {})), quizzes=QuizResult.query.filter_by(user_id=u.id).count(), weak=[k for k, v in data.get(u.id, {}).items() if mean(v) < 60], demo=u.email.endswith('@demo.prepdeck')) for u in User_Info.query.filter_by(role=1)])

@app.post('/api/staff')
def staff_add():
    need(0); j = request.get_json()
    if len(j.get('password', '')) < 8 or User_Info.query.filter_by(email=j['email']).first(): abort(400, 'Use a new email and a password of 8+ characters')
    add_user(j['email'], j['password'], 0 if j.get('role') == 'admin' else 2, j['name']); return jsonify(ok=1)

def demo_users(): return User_Info.query.filter(User_Info.email.like('%@demo.prepdeck'))
@app.delete('/api/demo')
def demo_del():
    need(0)
    for u in demo_users():
        UserAnswers.query.filter_by(user_id=u.id).delete(); QuizResult.query.filter_by(user_id=u.id).delete(); Sub.query.filter_by(user_id=u.id).delete(); Attempt.query.filter_by(user_id=u.id).delete(); db.session.delete(u)
    db.session.commit(); return jsonify(ok=1)

def seed():
    if os.environ.get('DEMO_DATA') == '0' or demo_users().first() or not Quiz.query.first(): return
    rnd = random.Random(7)
    for i, n in enumerate(['Aarav Mehta', 'Diya Nair', 'Kabir Shah', 'Meera Iyer', 'Rohan Das', 'Sana Khan', 'Vikram Rao', 'Zoya Ali']):
        u = User_Info(email=f'demo{i+1}@demo.prepdeck', password=generate_password_hash(os.urandom(9).hex()), role=1, fullname=n, qualification='B.Tech', dob=date(2004, 1, 1 + i)); db.session.add(u); db.session.flush()
        for q in Quiz.query:
            if q.totalMarks: db.session.add(QuizResult(user_id=u.id, quiz_id=q.id, score=round(q.totalMarks * rnd.uniform(.3, 1)), time_taken=rnd.randint(60, 600)))
    db.session.commit()
seed()
