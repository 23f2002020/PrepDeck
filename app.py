from flask import Flask
from controllers.model import db
from flask_migrate import Migrate
import os

app=None

def setup():
    global app

    app = Flask(__name__)
    # Every gunicorn worker must share one secret key, or a session cookie
    # signed by one worker is rejected by another and the user is bounced
    # back to the landing page. Use SECRET_KEY if set; otherwise persist a
    # generated key next to the database so all workers/restarts share it.
    secret = os.environ.get("SECRET_KEY")
    if not secret:
        base = os.environ.get("DATA_DIR") or app.instance_path
        os.makedirs(base, exist_ok=True)
        path = os.path.join(base, ".secret_key")
        try:
            with open(path) as f:
                secret = f.read().strip()
        except OSError:
            secret = ""
        if not secret:
            secret = os.urandom(32).hex()
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(secret)
            except FileExistsError:  # another worker created it first
                with open(path) as f:
                    secret = f.read().strip()
    app.secret_key = secret
    # Session cookie hardening. Secure is env-driven (COOKIE_SECURE=1) so
    # plain-http localhost testing still works; set it behind HTTPS
    # (e.g. on Railway) in production.
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE') == '1',
    )
    app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///QUIZ_Master.db') #+         #os.path.join(app.instance_path, 'QUIZ_Master.db')
    print('Database path:', os.path.join(app.instance_path, 'Quiz_Master.db'))
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)
    migrate = Migrate(app, db)
    app.app_context().push() #Direct access to other modules
    app.debug=os.environ.get('FLASK_DEBUG')=='1'
    print("QUIZ MASTER IS ACTIVATED")

setup()


# def home():

from controllers.controller import *

if __name__ == "__main__":
    app.run()