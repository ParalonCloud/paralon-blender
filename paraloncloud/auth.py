# SPDX-License-Identifier: GPL-3.0-or-later
"""Connecting an account: OAuth in the browser with PKCE, answered on this
computer (127.0.0.1). ParalonCloud makes a key for this add-on alone, with the
Rendering permission only; it is revoked in the Console or by Disconnect."""
import base64
import hashlib
import hmac
import secrets
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import api

DONE = """<!doctype html><meta charset="utf-8"><title>ParalonCloud</title>
<body style="font:16px system-ui;display:grid;place-items:center;height:90vh;text-align:center">
<div><h1 style="font-size:24px">%s</h1><p>%s</p></div>"""


def connect(open_browser, stopped, wait=300):
    """Returns the key, or None when the person cancelled."""
    got, state = {}, secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
            # Anything else on this computer, or a page in the browser, can
            # open this address: only an answer with our state counts.
            if url.path != "/callback" or not hmac.compare_digest(q.get("state", "").encode(), state.encode()):
                self.send_error(404)
                return
            got.update(q)
            ok = "code" in q
            page = DONE % (("Blender is connected", "You can close this page and go back to Blender.") if ok
                           else ("Not connected", "Go back to Blender to try again."))
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 0.5
        # "localhost", not the address: the site's framework rewrites 127.0.0.1
        # to it, and the two would no longer be the same.
        redirect = f"http://localhost:{server.server_port}/callback"
        client = api.post_public("/oauth/register", json={"client_name": "Blender add-on", "redirect_uris": [redirect]})["client_id"]
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        open_browser(api.BASE + "/oauth/authorize?" + urllib.parse.urlencode({
            "client_id": client, "redirect_uri": redirect, "response_type": "code", "scope": "render",
            "code_challenge": challenge, "code_challenge_method": "S256", "state": state}))
        end = time.monotonic() + wait
        while not got and not stopped():
            if time.monotonic() > end:
                raise api.ApiError(0, "timeout", "No answer from the browser. Press Connect to try again.")
            server.handle_request()
    if not got:
        return None
    if "code" not in got:
        raise api.ApiError(0, "denied", "The connection was not approved.")
    return api.post_public("/oauth/token", data={
        "grant_type": "authorization_code", "code": got["code"], "code_verifier": verifier,
        "redirect_uri": redirect, "client_id": client})["access_token"]


def disconnect(token):
    try:
        api.post_public("/oauth/revoke", data={"token": token})
    except (api.ApiError, api.Offline):
        pass
