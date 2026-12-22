# Deploy and install
**Railway (web):** push to GitHub, New Project > Deploy from repo. Add a volume mounted at `/data`.
Set variables `DATA_DIR=/data`, `SECRET_KEY` (long random), `ADMIN_EMAIL`, `ADMIN_PASSWORD`. Generate a domain.
This starts with an empty database. To keep old data, copy `instance/QUIZ_Master.db` to `/data/quiz.db`.
Existing databases are upgraded in place on startup (new columns are added automatically); no migration step is needed.

Vercel is not supported: its filesystem would lose the SQLite database and uploaded notes.

**Desktop (Mac, Windows):** put your Railway URL in `desktop/config.json`, push, then run the `desktop` workflow in GitHub Actions and download the installers.
They are unsigned, so macOS and Windows will warn on first launch. Chrome and Edge can also install the site as an app.

**Local:** `pip install -r requirements.txt`, then `python app.py` and open http://127.0.0.1:5000.
Set `ADMIN_EMAIL` and `ADMIN_PASSWORD` before the first run to create the admin account.
Tests: `python tests/test_app.py` and `python tests/test_v8.py`.

## Environment variables
Everything works with none of the optional variables set; they only upgrade marking.

| Variable | Required | What it does |
|---|---|---|
| `SECRET_KEY` | Recommended | Flask session secret (long random string). |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | First run | Creates the admin account if it does not exist. |
| `DATA_DIR` | Railway | Persistent volume for the database and uploads (see `start.sh`). |
| `DATABASE_URL` | No | SQLAlchemy database URL. Defaults to a local SQLite file. |
| `JUDGE0_URL` | No | Judge0 CE server for coding questions, e.g. `https://judge0.example.com`. Recommended for public/untrusted use. |
| `JUDGE0_API_KEY` | No | Judge0 auth: sent as `X-Auth-Token` to a self-hosted Judge0, or as `X-RapidAPI-Key` when `JUDGE0_RAPIDAPI_HOST` is set (RapidAPI Judge0). `JUDGE0_KEY` is accepted as an old alias. |
| `JUDGE0_RAPIDAPI_HOST` | No | e.g. `judge0-ce.p.rapidapi.com`, when using Judge0 through RapidAPI. |
| `JUDGE0_TIMEOUT` | No | Seconds to wait per test case on Judge0 (default 30). |
| `LOCAL_RUN_TIMEOUT` | No | Seconds per test case for the built-in Python runner (default 5). |
| `ANTHROPIC_API_KEY` | No | Enables AI essay marking (and the Pip tutor). Without it, essays get a provisional rubric pre-mark and wait for a teacher. |
| `AI_MODEL` | No | Model name for AI marking/tutor. |
| `COOKIE_SECURE` | Production HTTPS | Set to `1` behind HTTPS (e.g. Railway) so the session cookie is Secure-only. Leave unset for plain-http localhost testing. |

## What works without Judge0 or an AI key
- **Coding questions:** Python answers are marked by a built-in local runner (subprocess with a strict
  timeout, isolated temp directory, capped output, and resource limits where available), with per-test-case
  pass/fail shown to the student. It is a convenience for a trusted classroom deployment, **not a hardened
  sandbox** — set `JUDGE0_URL` if students are untrusted or the site is public. Coding answers in other
  languages (Java, C++, ...) wait in the teacher grading queue instead of failing.
- **Essays:** without `ANTHROPIC_API_KEY` (or if the AI call fails), the essay gets a transparent provisional
  pre-mark based on key-concept coverage of the model answer, length, and structure. It is clearly labelled
  provisional and queued for a teacher to set final marks. Submission always succeeds.
- **Teacher grading screen:** staff/admin see a **Grading** tab listing every submission waiting for marks.
  Open one to see each question, the student's answer/code, test-case results or the provisional pre-mark,
  then enter marks and feedback per answer. Totals update immediately and the student sees the final marks
  and feedback. Students cannot access the grading screen or its API.
- **Older assignments:** single-question assignments from earlier versions open in the new builder for staff.
  Saving converts them to the multi-question format in place, preserving the question, model answer/test
  cases, subject, topic, exam settings, and every existing submission and result.
## Timer, editor, and exam protection
- Time limits apply to practice and exam assignments alike. The attempt start is stored
  server-side; refreshing does not reset the countdown and late submissions get HTTP 408.
- Students get a code editor with a Run button (custom input + public examples only;
  private cases are never exposed, and running does not submit).
- Exam mode records tab switches / window blur / fullscreen exits, blocks
  copy/paste/right-click, and auto-submits on the third exit. This is a deterrent, not
  foolproof proctoring.
- Security headers (nosniff, frame denial, referrer policy) are sent on every response,
  and the session cookie is HttpOnly + SameSite=Lax (Secure when `COOKIE_SECURE=1`).
  `http://localhost` showing "Not secure" is normal for local testing; production needs
  HTTPS, which Railway provides.
