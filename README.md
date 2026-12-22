# Quiz_Master_website (Prepdeck)
This is a multi-user webpage designed to help you prepare for exams across multiple courses. Study and practice with quizzes tailored to your subjects!

Features: subjects/chapters with notes, quizzes (MCQ + numeric), multi-question assignments
(MCQ, essay, and coding questions with public/private test cases), exam mode with timed,
locked results, a teacher grading queue, leaderboards, per-student progress analysis, and
Pip, an AI tutor that answers from the uploaded notes.

## Run locally
```sh
pip install -r requirements.txt
ADMIN_EMAIL=you@example.com ADMIN_PASSWORD=choose-a-password python app.py
# open http://127.0.0.1:5000 and log in as the admin
```

## Marking: what needs configuration?
Nothing is required. Out of the box:
- Python coding answers are marked by a built-in local runner with per-test-case results.
  Other languages wait in the teacher grading queue. Set `JUDGE0_URL` (plus `JUDGE0_API_KEY`
  if your Judge0 needs auth) to mark every language on a real Judge0 server — recommended
  for public/untrusted deployments, since the local runner is not a hardened sandbox.
- Essays get a provisional rubric pre-mark and wait in the **Grading** tab for a teacher to
  set final marks. Set `ANTHROPIC_API_KEY` to have essays marked by AI instead.
- Older single-question assignments can be opened and edited in the new builder; saving
  converts them in place and keeps all existing submissions.

See [DEPLOY.md](DEPLOY.md) for deployment and the full environment-variable list.

## Tests
```sh
python tests/test_app.py   # core flows
python tests/test_v8.py    # code runner (mock Judge0 + local), grading queue, essay fallback, legacy conversion
```

## Coding editor, timer, and exam protection
- Coding questions open in a proper code editor (Tab/Shift+Tab indentation, auto-indent,
  line numbers) with a **Run code** button: run against your own custom input plus the
  public examples and see output/errors before submitting. Running never submits or
  affects marks, and private test cases are never shown. Python runs locally out of the
  box; other languages need `JUDGE0_URL`.
- Every assignment shows a timer: a countdown when a time limit is set (practice or exam),
  otherwise elapsed time with "No time limit". The start time is stored server-side, so
  refreshing does not reset it, and late submissions are rejected by the server.
- Exam mode asks for full screen, blocks copy/paste/right-click, records tab switches,
  window blur, and leaving full screen, warns the student, and auto-submits on the third
  exit; the exit count is shown to the teacher. Browser-side protection is a deterrent,
  not foolproof — a determined student with a second device can still cheat, so treat it
  as one signal alongside question design and supervision.
- The browser "Not secure" warning on `http://localhost` is expected and fine for local
  testing. In production serve over HTTPS (Railway provides it) and set `COOKIE_SECURE=1`.
