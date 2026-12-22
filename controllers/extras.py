import os, json, urllib.request
from datetime import date
from urllib.parse import urlparse
from flask import current_app as app, request, session, abort, redirect, render_template_string
from werkzeug.security import generate_password_hash, check_password_hash
from .model import db, User_Info, Chapter, QuizResult, content, create_all_safe

def verify(u, pw):
    if u.password.startswith(('scrypt:', 'pbkdf2:')):
        return check_password_hash(u.password, pw or '')
    if u.password != pw: return False
    u.password = generate_password_hash(pw); db.session.commit()  # upgrade old plain text
    return True

PUBLIC = {'index', 'api_login', 'api_signup'}
STAFF = {'adding_subject','subject_adding','admin_dashboard','add_chapter','add_quiz','add_questions',
 'save_question','edit_questions','edit_quiz','delete_content','delete_quiz','delete_chapter',
 'students_details','new_task','overall_performance'}

@app.before_request
def guard():
    origin = request.headers.get('Origin')
    if request.method not in ('GET','HEAD','OPTIONS') and origin and urlparse(origin).netloc != request.host:
        abort(403)
    ep, args, role = request.endpoint, request.view_args or {}, session.get('role')
    if ep == 'static' and not os.path.normpath(args['filename']).startswith('uploads'): return
    if ep in PUBLIC: return
    if not request.path.startswith(('/api', '/static', '/tutor/ask')) and request.path != '/': return redirect('/')
    if 'user_id' not in session: abort(401) if request.path.startswith(('/api', '/tutor')) else redirect('/')
    if ep in STAFF:
        if role not in (0, 2): abort(403)
    if ep in ('delete_subject', 'new_staff') and role != 0: abort(403)
    if role == 1:
        owner = args.get('user_id', args.get('id') if ep == 'user_interface' else None)
        if 'result_id' in args: owner = db.get_or_404(QuizResult, args['result_id']).user_id
        if owner is not None and str(owner) != str(session['user_id']): abort(403)

def notes(chapter_id):
    from pypdf import PdfReader
    out = []
    for c in content.query.filter_by(chapter_id=chapter_id):
        path = os.path.join(app.root_path, 'static/uploads', c.file_path)
        if path.lower().endswith('.pdf') and os.path.isfile(path):
            out.append(f'[{c.title}]\n' + '\n'.join(p.extract_text() or '' for p in PdfReader(path).pages))
    return '\n\n'.join(out)[:150000]

def ask(text, question, system=None):
    key = os.environ.get('ANTHROPIC_API_KEY')
    if not key: return 'AI is not set up yet. Add ANTHROPIC_API_KEY on the server.'
    body = {'model': os.environ.get('AI_MODEL', 'claude-sonnet-5-5'), 'max_tokens': 4000,
      'system': system or 'You are a study tutor. Answer only from the notes and name the file used. Say if the notes do not cover it.',
      'messages': [{'role':'user','content': f'<notes>\n{text}\n</notes>\n\n{question}'}]}
    req = urllib.request.Request('https://api.anthropic.com/v1/messages', json.dumps(body).encode(),
      {'x-api-key': key, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return ''.join(b.get('text','') for b in json.load(r)['content'])
    except Exception:
        app.logger.exception('AI request failed'); return 'The AI request failed. Try again shortly.'

SHELL = '''<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><title>{{title}}</title>
<style>body{font:16px/1.6 system-ui;max-width:44rem;margin:2rem auto;padding:0 1rem}input,select,button{font:inherit;padding:.6rem;margin:.3rem 0;width:100%;box-sizing:border-box}pre{white-space:pre-wrap;font:inherit}</style><h1>{{title}}</h1>'''

@app.route('/ai', methods=['GET','POST'])
def study_desk():
    answer = ''
    if request.method == 'POST':
        text = notes(request.form.get('chapter', type=int))
        answer = ask(text, request.form.get('q') or 'Summarise these notes with key points and 5 revision questions.') if text else 'This chapter has no readable PDF notes yet.'
    return render_template_string(SHELL + '''<form method=post><select name=chapter>{% for c in chapters %}<option value={{c.id}}>{{c.subject_ref.subject}}: {{c.chapter}}</option>{% endfor %}</select>
<input name=q placeholder="Ask about the notes, or leave empty for a summary"><button>Ask</button></form><pre>{{answer}}</pre><a href="javascript:history.back()">Back</a>''',
      title='Study desk', chapters=Chapter.query.all(), answer=answer)

@app.route('/staff/new', methods=['GET','POST'])
def new_staff():
    msg = ''
    if request.method == 'POST':
        email, pw = request.form['email'], request.form['password']
        if len(pw) < 8 or User_Info.query.filter_by(email=email).first(): msg = 'Use a new email and 8+ characters.'
        else: add_user(email, pw, 2, request.form['name']); msg = 'Staff account created.'
    return render_template_string(SHELL + '<form method=post><input name=name placeholder=Name required><input name=email type=email placeholder=Email required><input name=password type=password placeholder=Password required><button>Create staff account</button></form><p>{{msg}}', title='Add staff', msg=msg)

def add_user(email, pw, role, name):
    db.session.add(User_Info(email=email, password=generate_password_hash(pw), role=role, fullname=name, qualification='-', dob=date(2000,1,1)))
    db.session.commit()

@app.after_request
def chrome(r):
    # Basic security headers on every response. frame-ancestors only (no
    # full CSP) so Google Fonts and the mermaid CDN keep working.
    r.headers.setdefault('X-Content-Type-Options', 'nosniff')
    r.headers.setdefault('X-Frame-Options', 'DENY')
    r.headers.setdefault('Content-Security-Policy', "frame-ancestors 'none'")
    r.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    r.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
    if r.mimetype == 'text/html' and not r.direct_passthrough:
        html = r.get_data(as_text=True)
        extra = '<link rel=manifest href=/static/manifest.json>'
        if 'user_id' in session and 'data-shell' not in html:
            extra += '<link rel=stylesheet href=/static/app.css><a class=homebtn href=/home>Prepdeck home</a>'
        r.set_data(html.replace('</body>', extra + '</body>'))
    return r

create_all_safe()
e, p = os.environ.get('ADMIN_EMAIL'), os.environ.get('ADMIN_PASSWORD')
if e and p:
    # With multiple gunicorn workers, several processes run this at once;
    # losing the race to create the admin must not crash a worker.
    from sqlalchemy.exc import IntegrityError
    try:
        u = User_Info.query.filter_by(email=e).first()
        if not u:
            add_user(e, p, 0, 'Admin')
        elif u.role != 0:
            # The admin email was registered earlier as a student/staff
            # account; whoever controls the server env vars owns this
            # account, so promote it instead of silently leaving the
            # admin on a student dashboard.
            u.role = 0; db.session.commit()
    except IntegrityError:
        db.session.rollback()
