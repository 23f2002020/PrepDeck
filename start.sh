#!/bin/sh
# Keeps database and uploads on the Railway volume
if [ -n "$DATA_DIR" ]; then
  [ -d "$DATA_DIR/uploads" ] || cp -r static/uploads "$DATA_DIR/uploads"
  rm -rf static/uploads && ln -s "$DATA_DIR/uploads" static/uploads
  export DATABASE_URL="sqlite:///$DATA_DIR/quiz.db"
fi
exec gunicorn -b 0.0.0.0:${PORT:-8000} --workers 2 --threads 4 --worker-class gthread --timeout 120 wsgi:application
