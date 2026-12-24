"""Password protection for the web app. One shared password, set with set_password.py."""
import json
import os
import secrets
import threading
import time

from flask import jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

MAX_FAILURES = 5        # wrong passwords from one address before it has to wait
WAIT_SECONDS = 60


def save_password(path: str, password: str) -> None:
    """Save a hash of the password, readable only by this user."""
    data = {
        "password_hash": generate_password_hash(password),
        # Signs the session cookies. A new one makes old sessions invalid.
        "secret_key": secrets.token_hex(32),
    }
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = f"{path}.{secrets.token_hex(4)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        os.remove(tmp)
        raise


def load_auth(path: str):
    """Get (password hash, secret key). Exits if there isn't a usable password."""
    try:
        with open(path) as f:
            data = json.load(f)
        password_hash, secret_key = data["password_hash"], data["secret_key"]
        if not (password_hash.startswith("scrypt:") and password_hash.count("$") == 2 and len(secret_key) >= 32):
            raise ValueError("unexpected contents")
        return password_hash, secret_key
    except FileNotFoundError:
        problem = f"No password has been set ({path} doesn't exist)."
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        problem = f"Could not read the password from {path}: {e!r}"
    raise SystemExit(f"{problem}\nRun this first: python set_password.py")


def init_auth(app, path: str) -> None:
    """Require a signed-in session for every route of the app except the sign-in page."""
    password_hash, secret_key = load_auth(path)
    app.secret_key = secret_key
    app.config.update(
        SESSION_COOKIE_NAME="vidsync_session",
        SESSION_COOKIE_SECURE=True,         # only sent over https
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",   # other websites can't use the session
    )

    failures = {}       # address -> (count, time of last failure)
    # One check at a time. Each uses 32 MB and a lot of CPU, and could disturb a recording.
    check_lock = threading.Lock()

    def check_password(address, password):
        """Returns an error message, or None if the password is right."""
        with check_lock:
            now = time.monotonic()
            for a in [a for a, (_, last) in failures.items() if now - last >= WAIT_SECONDS]:
                del failures[a]
            count, _ = failures.get(address, (0, 0))
            if count >= MAX_FAILURES:
                return "Too many wrong passwords. Wait a minute and try again.", 429
            if check_password_hash(password_hash, password):
                failures.pop(address, None)
                return None, 200
            failures[address] = (count + 1, now)
            return "Wrong password.", 401

    @app.before_request
    def require_sign_in():
        if session.get("signed_in") is True or request.endpoint == "login":
            return None
        # Send people to the sign-in page. The page's own background requests get an error.
        if "text/html" in request.headers.get("Accept", ""):
            return redirect(url_for("login"), 303)
        return jsonify(error="Not signed in"), 401

    @app.after_request
    def no_store(response):
        # so that the Back button doesn't show pages after signing out
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/login", methods=["GET", "POST"])
    def login():
        error, status = None, 200
        if request.method == "POST":
            error, status = check_password(request.remote_addr, request.form.get("password", ""))
            if error is None:
                session.clear()
                session["signed_in"] = True
        if session.get("signed_in") is True:
            return redirect(url_for("index"), 303)
        return render_template("login.html", error=error), status

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("login"), 303)
