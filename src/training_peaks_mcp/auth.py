"""Authentication for TrainingPeaks.

Flow:
- On server start, checks for stored credentials
- If valid credentials exist, continues immediately
- If not, opens a local auth page in the browser:
  - Already authenticated: shows success status
  - Not authenticated: shows a login form (credentials sent to localhost only)
- Programmatic login happens server-side (no browser cookie reading, no Keychain)
- Credentials persist at ~/.config/training-peaks-mcp/credentials.json
- Auto-refreshes when the cookie expires using stored username/password
"""

import json
import os
import re
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx

LOGIN_URL = "https://home.trainingpeaks.com/login"
CALLBACK_PORT = 8095
CONFIG_DIR = Path.home() / ".config" / "training-peaks-mcp"

LOGIN_FORM_HEADERS = {
    "accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
    "accept-language": "en-US,en;q=0.9",
    "cache-control": "max-age=0",
    "content-type": "application/x-www-form-urlencoded",
    "origin": "https://home.trainingpeaks.com",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "same-origin",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}


class AuthError(Exception):
    pass


# ── Credential Storage ────────────────────────────────────────────────────────


def _get_credentials_path() -> Path:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    return CONFIG_DIR / "credentials.json"


def save_credentials(cookie: str, username: str | None = None, password: str | None = None) -> None:
    path = _get_credentials_path()
    data: dict[str, Any] = {"cookie": cookie, "saved_at": time.time()}
    if username:
        data["username"] = username
    if password:
        data["password"] = password
    path.write_text(json.dumps(data, indent=2))
    if os.name != "nt":
        path.chmod(0o600)


def load_credentials() -> dict[str, Any] | None:
    path = _get_credentials_path()
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return None


def clear_credentials() -> None:
    path = _get_credentials_path()
    if path.exists():
        path.unlink()


# ── Cookie Verification ──────────────────────────────────────────────────────


def _verify_cookie(cookie: str) -> None:
    with httpx.Client(timeout=15.0) as http:
        resp = http.get(
            "https://tpapi.trainingpeaks.com/users/v3/token",
            headers={"Cookie": f"Production_tpAuth={cookie}", "Accept": "application/json"},
        )
        if resp.status_code == 401:
            raise AuthError("Cookie expired")
        if resp.status_code != 200:
            raise AuthError(f"Token exchange failed: HTTP {resp.status_code}")
        data = resp.json()
        if not data.get("success"):
            raise AuthError("Token exchange returned failure")


# ── Programmatic Login ────────────────────────────────────────────────────────


def _extract_verification_token(html: str) -> str:
    match = re.search(
        r'<input[^>]+name="__RequestVerificationToken"[^>]+value="([^"]*)"', html
    )
    if not match:
        match = re.search(
            r'<input[^>]+value="([^"]*)"[^>]+name="__RequestVerificationToken"', html
        )
    if not match:
        raise AuthError("Could not find verification token on login page")
    return match.group(1)


def _extract_cookie_from_response(response: httpx.Response) -> str:
    for hist_resp in response.history:
        for cookie_header in hist_resp.headers.get_list("set-cookie"):
            if "Production_tpAuth=" in cookie_header:
                match = re.search(r"Production_tpAuth=([^;]+)", cookie_header)
                if match:
                    return match.group(1)
    for cookie_header in response.headers.get_list("set-cookie"):
        if "Production_tpAuth=" in cookie_header:
            match = re.search(r"Production_tpAuth=([^;]+)", cookie_header)
            if match:
                return match.group(1)
    for cookie in response.cookies.jar:
        if cookie.name == "Production_tpAuth" and cookie.value:
            return cookie.value
    raise AuthError("Login succeeded but no Production_tpAuth cookie was returned.")


def login(username: str, password: str) -> str:
    """Log into TrainingPeaks with username/password, return the auth cookie."""
    with httpx.Client(follow_redirects=True, timeout=30.0) as http:
        login_page = http.get(LOGIN_URL)
        if login_page.status_code != 200:
            raise AuthError(f"Failed to load login page: HTTP {login_page.status_code}")
        token = _extract_verification_token(login_page.text)
        response = http.post(
            LOGIN_URL,
            data={"Username": username, "Password": password, "__RequestVerificationToken": token},
            headers=LOGIN_FORM_HEADERS,
        )
        if "invalid" in response.text.lower() and "password" in response.text.lower():
            raise AuthError("Invalid username or password")
        return _extract_cookie_from_response(response)


# ── Browser Auth Page ─────────────────────────────────────────────────────────

_AUTHENTICATED_PAGE = """<!DOCTYPE html>
<html>
<head>
    <title>TrainingPeaks MCP</title>
    <link rel="icon" href="https://www.trainingpeaks.com/favicon.ico">
</head>
<body style="margin:0; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
    background:#f5f5f5; display:flex; justify-content:center; align-items:center; min-height:100vh;">
    <div style="background:white; border-radius:12px; padding:3rem; max-width:440px; width:90%%;
        box-shadow:0 2px 12px rgba(0,0,0,0.08); text-align:center;">
        <img src="https://www.trainingpeaks.com/wp-content/uploads/2020/01/tp-logo-primary.svg"
            alt="TrainingPeaks" style="height:32px; margin-bottom:2rem;"
            onerror="this.style.display='none'">
        <div style="width:48px; height:48px; border-radius:50%%; background:#dcfce7;
            display:flex; align-items:center; justify-content:center; margin:0 auto 1rem;">
            <span style="color:#16a34a; font-size:24px;">&#10003;</span>
        </div>
        <h1 style="font-size:1.25rem; color:#1a1a1a; margin:0 0 0.5rem;">Authenticated</h1>
        <p style="color:#666; font-size:0.9rem; margin:0;">
            MCP server is connected to TrainingPeaks.<br>You can close this window.
        </p>
    </div>
</body>
</html>"""

_LOGIN_PAGE = """<!DOCTYPE html>
<html>
<head>
    <title>TrainingPeaks MCP - Sign In</title>
    <link rel="icon" href="https://www.trainingpeaks.com/favicon.ico">
</head>
<body style="margin:0; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
    background:#f5f5f5; display:flex; justify-content:center; align-items:center; min-height:100vh;">
    <div style="background:white; border-radius:12px; padding:2.5rem; max-width:400px; width:90%%;
        box-shadow:0 2px 12px rgba(0,0,0,0.08);">
        <div style="text-align:center; margin-bottom:2rem;">
            <img src="https://www.trainingpeaks.com/wp-content/uploads/2020/01/tp-logo-primary.svg"
                alt="TrainingPeaks" style="height:32px;"
                onerror="this.textContent='TrainingPeaks'; this.style.fontSize='1.5rem'; this.style.fontWeight='700';">
            <p style="color:#888; font-size:0.85rem; margin:0.75rem 0 0;">Connect your account to MCP</p>
        </div>
        <div id="error" style="display:none; background:#fef2f2; border:1px solid #fecaca;
            border-radius:8px; padding:0.75rem; margin-bottom:1rem; color:#dc2626; font-size:0.85rem;"></div>
        <form id="f" onsubmit="return go(event)">
            <label style="display:block; font-size:0.8rem; font-weight:500; color:#555; margin-bottom:4px;">Username</label>
            <input id="e" type="text" required autofocus placeholder="Your TrainingPeaks username"
                style="width:100%%; padding:10px 12px; border:1px solid #ddd; border-radius:8px;
                font-size:0.95rem; margin-bottom:1rem; outline:none; box-sizing:border-box;"
                onfocus="this.style.borderColor='#e85d04'" onblur="this.style.borderColor='#ddd'">
            <label style="display:block; font-size:0.8rem; font-weight:500; color:#555; margin-bottom:4px;">Password</label>
            <input id="p" type="password" required placeholder="Your password"
                style="width:100%%; padding:10px 12px; border:1px solid #ddd; border-radius:8px;
                font-size:0.95rem; margin-bottom:1.5rem; outline:none; box-sizing:border-box;"
                onfocus="this.style.borderColor='#e85d04'" onblur="this.style.borderColor='#ddd'">
            <button id="b" type="submit"
                style="width:100%%; padding:12px; background:#e85d04; color:white; border:none;
                border-radius:8px; font-size:0.95rem; font-weight:600; cursor:pointer;">
                Sign In
            </button>
        </form>
        <p style="color:#aaa; font-size:0.75rem; text-align:center; margin:1.5rem 0 0;">
            Credentials are sent to localhost only and saved locally.
        </p>
    </div>
    <script>
    async function go(ev) {
        ev.preventDefault();
        var b=document.getElementById('b'), err=document.getElementById('error');
        err.style.display='none';
        b.disabled=true; b.textContent='Signing in...';
        try {
            var r = await fetch('/login', {method:'POST',
                headers:{'Content-Type':'application/x-www-form-urlencoded'},
                body: new URLSearchParams({
                    email:document.getElementById('e').value,
                    password:document.getElementById('p').value})});
            var d = await r.json();
            if (d.success) {
                document.body.innerHTML = '%s';
            } else {
                err.textContent = d.error; err.style.display='block';
                b.disabled=false; b.textContent='Sign In';
            }
        } catch(x) {
            err.textContent='Connection failed'; err.style.display='block';
            b.disabled=false; b.textContent='Sign In';
        }
    }
    </script>
</body>
</html>""" % _AUTHENTICATED_PAGE.replace("'", "\\'").replace("\n", "")


class _AuthHandler(BaseHTTPRequestHandler):
    """Local HTTP handler for auth flow."""

    login_complete: bool = False
    is_authenticated: bool = False

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()
        if _AuthHandler.is_authenticated:
            self.wfile.write(_AUTHENTICATED_PAGE.encode())
        else:
            self.wfile.write(_LOGIN_PAGE.encode())

    def do_POST(self) -> None:
        if self.path != "/login":
            self.send_response(404)
            self.end_headers()
            return

        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length).decode()
        params = parse_qs(body)
        email = params.get("email", [""])[0].strip()
        password = params.get("password", [""])[0].strip()

        self.send_response(200)
        self.send_header("Content-type", "application/json")
        self.end_headers()

        if not email or not password:
            self.wfile.write(json.dumps({"success": False, "error": "Email and password required"}).encode())
            return

        try:
            cookie = login(email, password)
            save_credentials(cookie, username=email, password=password)
            os.environ["TP_AUTH_COOKIE"] = cookie
            _AuthHandler.login_complete = True
            self.wfile.write(json.dumps({"success": True}).encode())
        except AuthError as e:
            self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode())

    def log_message(self, format: str, *args: Any) -> None:
        pass


def browser_login(timeout: int = 300) -> str:
    """Open a local auth page. If already authenticated, show status. Otherwise show login form."""
    _AuthHandler.login_complete = False
    _AuthHandler.is_authenticated = False

    try:
        server = HTTPServer(("localhost", CALLBACK_PORT), _AuthHandler)
    except OSError as e:
        if "Address already in use" in str(e):
            raise AuthError(f"Port {CALLBACK_PORT} is in use. Stop any service on that port and retry.")
        raise AuthError(f"Failed to start auth server: {e}")

    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    url = f"http://localhost:{CALLBACK_PORT}"
    print(f"Opening auth page at {url}", file=sys.stderr)
    webbrowser.open(url)
    print("Waiting for authentication...", file=sys.stderr)

    start = time.time()
    while time.time() - start < timeout:
        if _AuthHandler.login_complete:
            server.shutdown()
            print("Authentication successful!", file=sys.stderr)
            return os.environ["TP_AUTH_COOKIE"]
        time.sleep(0.2)

    server.shutdown()
    raise AuthError("Authentication timed out")


# ── Credential Resolution ─────────────────────────────────────────────────────


def get_cookie() -> str:
    """Resolve auth cookie. Opens browser login if needed.

    Priority:
    1. TP_AUTH_COOKIE env var
    2. Stored credentials with valid cookie
    3. Auto-refresh via stored username/password
    4. Open browser auth page
    """
    # 1. Env var override
    env_cookie = os.environ.get("TP_AUTH_COOKIE")
    if env_cookie:
        return env_cookie

    # 2. Stored credentials
    creds = load_credentials()
    if creds:
        cookie = creds.get("cookie")
        if cookie:
            try:
                _verify_cookie(cookie)
                return cookie
            except AuthError:
                pass

        # 3. Auto-refresh with stored username/password
        username = creds.get("username")
        password = creds.get("password")
        if username and password:
            try:
                cookie = login(username, password)
                save_credentials(cookie, username=username, password=password)
                os.environ["TP_AUTH_COOKIE"] = cookie
                return cookie
            except AuthError:
                pass

    # 4. Open browser auth page
    cookie = browser_login()
    return cookie
