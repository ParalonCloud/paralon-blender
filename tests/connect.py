"""Connecting, with the site's part played here: the redirect must survive the
rewrite Next.js does to the consent page's query, and only our state counts."""
import sys, threading, urllib.error, urllib.parse, urllib.request
sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
from paraloncloud_t import api, auth
seen = {}
def post(path, **kw):
    if path == "/oauth/register":
        seen["registered"] = kw["json"]["redirect_uris"][0]
        return {"client_id": "c"}
    seen["token"] = kw["data"]
    return {"access_token": "prlc_x"}
api.post_public = post
def browser(url):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url.replace("127.0.0.1", "localhost")).query))
    assert q["redirect_uri"] == seen["registered"], q
    def go():
        try:
            urllib.request.urlopen(q["redirect_uri"] + "?code=evil&state=no")
            seen["evil"] = True
        except urllib.error.HTTPError:
            pass
        urllib.request.urlopen(q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": "good", "state": q["state"]}))
    threading.Thread(target=go, daemon=True).start()
assert auth.connect(browser, lambda: False, wait=10) == "prlc_x"
assert seen["token"]["code"] == "good" and "evil" not in seen
print("CONNECT OK", seen["registered"])
