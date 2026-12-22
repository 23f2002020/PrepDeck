# Quiz Master Website (Prepdeck)

A multi-user study and assessment platform for exam preparation across multiple
courses. Students study notes, take quizzes, and submit assignments (MCQ, essay,
and coding questions); teachers build tests, release results, and grade work
that needs human judgement. It also includes **Pip**, an AI tutor that answers
questions from the uploaded course notes.

## Live demo

> **Live demo:** _coming soon — deploy to Railway (steps below) and replace
> this line with your public URL, e.g. `https://prepdeck.up.railway.app`._
>
> Demo accounts: create a student account from the Sign up page. Admin/teacher
> access is created from the `ADMIN_EMAIL` / `ADMIN_PASSWORD` environment
> variables on first run (see Configuration).

## Features

- **Roles:** Admin (0), Student (1), Staff/Teacher (2), enforced server-side.
- **Subjects and chapters** with uploaded notes (PDF/slides/images) and links.
- **Quizzes:** MCQ and numeric questions, timed attempts, instant marking,
  per-answer review with explanations.
- **Assignments / tests:** multi-question papers mixing MCQ, essay, and coding
  questions with public and private test cases; practice or exam mode; optional
  opening time and time limit; results can stay locked until a teacher
  releases them.
- **Coding editor:** line numbers, Tab/Shift+Tab indentation, auto-indent, a
  **Run code** button with custom input, and per-example pass/fail output
  before submitting. Private test cases are never shown to students.
- **Code marking:** Python runs out of the box with a built-in local runner;
  set `JUDGE0_URL` to mark every language on a Judge0 server (recommended for
  public deployments — the local runner is a classroom convenience, not a
  hardened sandbox).
- **Essay marking:** AI marking when `ANTHROPIC_API_KEY` is set; otherwise a
  transparent provisional rubric pre-mark that waits in the teacher grading
  queue for final marks. Submissions never fail for lack of a key.
- **Teacher grading queue:** pending coding/essay submissions in one place,
  with marks + feedback entry and automatic total recomputation.
- **Timer:** countdown for timed tests (practice and exam), elapsed time
  otherwise; start time stored server-side so refreshing does not reset it;
  late submissions are rejected by the server.
- **Exam protection:** fullscreen prompt, copy/paste/right-click blocking,
  tab-switch / window-blur / fullscreen-exit detection with warnings,
  auto-submit on the third exit, exit count shown to the teacher. This is a
  deterrent, not foolproof — treat it as one signal alongside supervision.
- **Leaderboard and progress analysis** per student, subject, and topic.
- **Legacy support:** older single-question assignments open in the new
  builder and convert in place on save, preserving existing submissions.
- **Desktop wrapper** (Electron) and PWA manifest for installable use.

## Architecture

The app is a single Flask application serving a single-page frontend and a
JSON API, backed by SQLite via SQLAlchemy. There is no separate frontend
build step.

```text
Browser (SPA: static/spa.html + static/v2.js + static/v2.css)
   |  fetch() JSON calls to /api/*, session cookie for auth
   v
Flask app (app.py, wsgi.py)
   |-- controllers/extras.py   auth guard, password hashing, AI ask() helper,
   |                           admin bootstrap, security headers
   |-- controllers/v2.py       JSON API used by the SPA (subjects, quizzes,
   |                           tasks, run, grading, analysis, students)
   |-- controllers/learn.py    assignment/test models, marking logic
   |                           (essay heuristic, code grading), legacy pages
   |-- controllers/runner.py   code execution: local Python runner and
   |                           Judge0 client
   |-- controllers/rag.py      Pip AI tutor over uploaded notes (/tutor/ask)
   |-- controllers/model.py    core SQLAlchemy models (users, subjects,
   |                           chapters, content, quizzes, results)
   v
SQLite database (SQLAlchemy)        Uploaded files (static/uploads/)
   |
   +--> Anthropic API (optional)    AI essay marking + Pip tutor
   +--> Judge0 server (optional)    multi-language code execution
```

### How the components communicate

1. **Frontend → API:** `static/v2.js` is a hash-routed SPA. Every screen
   (home, subjects, assignments, grading, leaderboard, settings) fetches JSON
   from `/api/*` endpoints in `controllers/v2.py` using `fetch()`. The server
   returns JSON; the SPA renders it. No page reloads after the first load.
2. **Authentication:** login/signup (`POST /api/login`, `/api/signup`) verify
   the password hash and store `user_id` and `role` in a signed Flask session
   cookie (HttpOnly, SameSite=Lax). A `before_request` guard in
   `controllers/extras.py` rejects unauthenticated API calls with 401 and
   enforces role rules; individual endpoints additionally check ownership
   (a student can only see their own results).
3. **Marking flow:** submitting a test (`POST /api/tasks/<id>/submit`) marks
   MCQ instantly, sends coding answers to `controllers/runner.py`, and sends
   essays to the AI marker or the provisional heuristic. Anything needing a
   human is flagged `pending` and appears in the teacher's grading queue
   (`GET/POST /api/grading/<id>`).
4. **Code execution:** `POST /api/run` (practice runs) and code marking both
   go through `runner.run_code()`. If `JUDGE0_URL` is set, code is submitted
   to Judge0 (base64 payload, then polling until finished). Otherwise Python
   runs in a local subprocess with a strict timeout, isolated temp directory,
   minimal environment, and capped output; other languages are queued for
   teacher review.
5. **AI tutor (Pip):** `POST /tutor/ask` extracts text from the chapter's
   uploaded PDFs and sends it with the question to the Anthropic API,
   returning an answer with sources. Without an API key it reports that AI
   is not set up.
6. **Files:** note uploads are stored under `static/uploads/` (or the Railway
   volume via `DATA_DIR`) and referenced by path in the `content` table.
7. **Deployment:** `start.sh` runs gunicorn with threaded workers
   (`--workers 2 --threads 4 --worker-class gthread`). All workers share one
   session secret (`SECRET_KEY` env var, or a persisted `.secret_key` file),
   and table creation / admin bootstrap are race-safe across workers.

## Database schema

SQLite via SQLAlchemy. Core tables are defined in `controllers/model.py`;
assignment/test tables in `controllers/learn.py`. Older databases are upgraded
in place (missing columns are added at boot).

### Core tables (`controllers/model.py`)

| Table | Purpose | Key columns / relationships |
|---|---|---|
| `user_info` | Accounts | `id`, `email` (unique), `password` (hash), `role` (0 admin, 1 student, 2 staff), `fullname`, `qualification`, `dob` |
| `subject` | Courses | `id`, `subject`, `description`; has many `chapter` |
| `chapter` | Chapters within a subject | `id`, `subject_id` → `subject.id`, `chapter`, `description`; has many `Quiz` and `content` |
| `content` | Uploaded notes/links | `id`, `chapter_id` → `chapter.id`, `title`, `content_type`, `file_path`, `created_at` |
| `Quiz` | A quiz in a chapter | `id`, `chapter_id` → `chapter.id`, `title`, `deadline`, `totalNoQues`, `totalMarks`, `passingMarks`, `duration` |
| `question` | Quiz questions | `id`, `quiz_id` → `Quiz.id`, `question`, `question_type` (mcq/numeric), `marks`, `option1..4`, `correct`, `numeric_answer`, `tolerance`, `explanation` |
| `QuizResult` | One student's quiz score | `id`, `user_id` → `user_info.id`, `quiz_id` → `Quiz.id`, `score`, `date_taken`, `time_taken` |
| `UserAnswers` | Per-question quiz answers | `id`, `user_id`, `quiz_id`, `question_id` (FKs), `selected_answer`, `numeric_answer`, `is_correct`, `timestamp` |

### Assignment / test tables (`controllers/learn.py`)

| Table | Purpose | Key columns |
|---|---|---|
| `task` | An assignment or test | `id`, `subject_id`, `title`, `kind` (written/code for legacy), `exam`, `prompt`, `answer` (model answer or JSON test cases for legacy), `link`, `topic`, `released`, `start`, `legacy` |
| `task_meta` | Time limit for a task | `task_id` (PK), `minutes` |
| `tq` | One question in a multi-question test | `id`, `task_id`, `pos`, `kind` (mcq/essay/code), `prompt`, `marks`, `data` (JSON: options/correct, model answer, or sample + test cases) |
| `attempt` | When a student started a task (timer) | `id`, `task_id`, `user_id`, `started_at`; unique `(task_id, user_id)` |
| `sub` | A student's submission | `id`, `task_id`, `user_id`, `score` (percent, null = ungraded), `exits`, `text` (answers JSON), `feedback`, `pending` (in grading queue), `lang`, `teacher_feedback`, `created_at` |

### Relationships at a glance

```text
subject 1───* chapter 1───* Quiz 1───* question
                  │             │
                  │             └───* QuizResult *───1 user_info
                  └───* content             UserAnswers links user+quiz+question

subject 1───* task 1───* tq            (questions in a test)
                │  └───1 task_meta     (time limit)
                ├───* attempt *───1 user_info   (timer start)
                └───* sub     *───1 user_info   (submission + grade)
```

```mermaid
erDiagram
    user_info ||--o{ QuizResult : takes
    user_info ||--o{ UserAnswers : answers
    user_info ||--o{ attempt : starts
    user_info ||--o{ sub : submits
    subject ||--o{ chapter : contains
    subject ||--o{ task : contains
    chapter ||--o{ Quiz : contains
    chapter ||--o{ content : contains
    Quiz ||--o{ question : contains
    Quiz ||--o{ QuizResult : scored_in
    question ||--o{ UserAnswers : answered_in
    task ||--o{ tq : contains
    task ||--o| task_meta : timed_by
    task ||--o{ attempt : attempted_as
    task ||--o{ sub : submitted_as
```

Note: `task.subject_id`, `tq.task_id`, `attempt.*`, and `sub.*` are plain
integer references resolved in application code rather than database foreign
keys, which keeps legacy-data conversion simple.

## Run locally

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export ADMIN_EMAIL="you@example.com"
export ADMIN_PASSWORD="choose-a-strong-password"
python app.py
# open http://127.0.0.1:5000 and log in as the admin
```

Or with gunicorn (as in production):

```sh
sh start.sh
# open http://127.0.0.1:8000
```

The admin account is created (or promoted) on first run from
`ADMIN_EMAIL`/`ADMIN_PASSWORD`. Nothing else is required: Python coding and
essay pre-marking work with no optional configuration.

## Configuration (environment variables)

| Variable | Required | Purpose |
|---|---|---|
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | First run | Creates/promotes the admin account |
| `SECRET_KEY` | Recommended | Flask session secret; if unset, a key is generated and persisted next to the database |
| `ANTHROPIC_API_KEY` | No | AI essay marking and the Pip tutor |
| `AI_MODEL` | No | Override the AI model name |
| `JUDGE0_URL` | No | Judge0 server for multi-language code marking |
| `JUDGE0_API_KEY` / `JUDGE0_RAPIDAPI_HOST` | No | Judge0 authentication |
| `DATABASE_URL` | No | SQLAlchemy database URL (defaults to local SQLite) |
| `DATA_DIR` | No | Persistent volume path for database + uploads (Railway) |
| `COOKIE_SECURE=1` | Production | Mark session cookie Secure (HTTPS only) |
| `PORT` | No | Port for `start.sh` (default 8000) |

Never commit real keys or passwords. See [DEPLOY.md](DEPLOY.md) for Railway
and desktop deployment.

## API overview

All endpoints are JSON and require a logged-in session cookie unless noted.

| Area | Endpoints |
|---|---|
| Auth | `POST /api/login`, `POST /api/signup`, `POST /api/logout`, `GET/PUT /api/me` |
| Dashboard | `GET /api/home`, `GET /api/board` (leaderboard), `GET /api/analysis` |
| Subjects | `GET/POST /api/subjects`, `DELETE /api/subjects/<id>`, `POST /api/chapters`, `GET/DELETE /api/chapters/<id>`, `POST /api/chapters/<id>/content` |
| Quizzes | `POST /api/quizzes`, `GET/DELETE /api/quizzes/<id>`, `POST /api/quizzes/<id>/questions`, `DELETE /api/questions/<id>`, `POST /api/quizzes/<id>/submit`, `GET /api/quizzes/<id>/review` |
| Assignments | `GET/POST /api/tasks`, `GET/PUT/DELETE /api/tasks/<id>`, `POST /api/tasks/<id>/submit`, `GET /api/tasks/<id>/result`, `POST /api/tasks/<id>/release`, `POST /api/tasks/<id>/convert`, `POST /api/tasks/<id>/hint` |
| Code running | `POST /api/run` (practice run; never submits or affects marks) |
| Grading | `GET /api/grading`, `GET/POST /api/grading/<id>` (staff/admin only) |
| People | `GET /api/students`, `POST /api/staff`, `DELETE /api/demo` |
| AI tutor | `POST /tutor/ask` |

### Request lifecycle (example: student submits a coding test)

```text
1. Student opens #/task/<id> in the SPA
   -> GET /api/tasks/<id>          (questions, timer data; private cases hidden)
   -> server records attempt start in `attempt` table on first open
2. Student clicks Run code
   -> POST /api/run                (code + custom input)
   -> runner.py executes via local Python subprocess or Judge0
   -> JSON back: stdout, stderr, public-example pass/fail
3. Student submits
   -> POST /api/tasks/<id>/submit  (answers + exam exit count)
   -> server checks deadline from `attempt.started_at` + time limit
   -> MCQ marked instantly; code graded per test case via runner.py;
      essays marked by AI or provisional heuristic
   -> row written to `sub` (score, feedback, pending flag)
4. If anything needs a human, `sub.pending = true`
   -> teacher sees it in GET /api/grading, posts marks/feedback
   -> total recomputed; student sees final result (once released, for exams)
```

## Deployment

### Railway (recommended)

Railway runs the full Flask app with a persistent volume, which this app
needs for its SQLite database and uploaded notes.

1. Push this repo to GitHub.
2. On [railway.app](https://railway.app): **New Project → Deploy from GitHub
   repo** and select this repository. Railway detects Python and uses
   `railway.json` / `start.sh` to run gunicorn.
3. Add a **Volume** to the service, mounted at `/data`.
4. Set environment variables (service → Variables):
   - `DATA_DIR=/data`
   - `SECRET_KEY=` a long random string
   - `ADMIN_EMAIL=` your admin email
   - `ADMIN_PASSWORD=` a strong password
   - `COOKIE_SECURE=1`
   - Optional: `ANTHROPIC_API_KEY`, `JUDGE0_URL`, `JUDGE0_API_KEY`
5. **Settings → Networking → Generate Domain** to get your public URL.
6. Open the URL, log in as admin, and add subjects/chapters. Put the URL in
   the Live demo section above.

To keep existing local data, copy your local `instance/QUIZ_Master.db` to
`/data/quiz.db` on the volume; otherwise the app starts with an empty
database and creates the admin from the env vars.

### Vercel (not recommended for this app as-is)

Vercel is serverless: the filesystem is ephemeral and read-only outside
`/tmp`, so the SQLite database and uploaded notes would be lost between
invocations, and long-running code execution does not fit the model. Options
if you specifically want Vercel:

- **Hybrid:** deploy the backend on Railway (above) and only a static
  frontend/landing page on Vercel that links to it.
- **Full migration:** move the database to hosted Postgres (set
  `DATABASE_URL`), uploads to object storage (S3/Cloudinary), code execution
  to Judge0, and add a Vercel Python entry point (`api/index.py` exposing the
  Flask `app`, plus `vercel.json` rewrites). This is a bigger change and is
  not included in this repo.

For a college demo or classroom deployment, Railway alone is the simplest
path to a shareable live link.

## Tests

```sh
python tests/test_app.py   # core flows
python tests/test_v8.py    # code runner (mock Judge0 + local), grading queue,
                           # essay fallback, legacy conversion
python tests/test_v9.py    # run endpoint, timer, exam exits, security headers
```

## Project layout

```text
app.py                  Flask app setup, session secret handling
wsgi.py                 WSGI entry point for gunicorn
start.sh                Production start (threaded gunicorn, volume handling)
controllers/
  model.py              Core models + race-safe table creation
  extras.py             Auth guard, admin bootstrap, AI helper, headers
  v2.py                 JSON API for the SPA
  learn.py              Task/test models and marking logic
  runner.py             Local Python runner + Judge0 client
  rag.py                Pip AI tutor over uploaded notes
  controller.py         Imports all controller modules (registers routes)
static/
  spa.html              SPA shell
  v2.js / v2.css        Frontend application and styles
  uploads/              Uploaded notes (runtime data, not in git)
desktop/                Electron wrapper configuration
tests/                  Test suites (see above)
DEPLOY.md               Deployment guide
```
