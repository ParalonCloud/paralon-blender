"""Test first, then the rest: one render and one of two cameras, with the
site's part played here."""
import http.server, json, os, sys, tempfile, threading
state = {"stage": "test", "code": None}
seen = []
REST = {"frames": 4, "minutes_low": 0.4, "minutes_high": 1.5, "credits_low": 0.01, "credits_high": 0.05}


def render(rid, film=True):
    stage = state["stage"]
    r = {"id": rid, "url": "https://x/" + rid, "camera": rid, "name": rid, "animation": film, "error": None, "status": "completed", "video": None,
         "test_frames": None, "rest": None, "can_continue": False, "frames_done": 1, "frames_total": 1}
    if film and stage == "test":
        r.update(test_frames=[1, 2, 3, 5, 8, 10], rest=REST, can_continue=True, frames_done=6, frames_total=6)
    elif film and stage == "going":
        r.update(status="running", frames_done=7, frames_total=10, video="pending")
    elif film:
        r.update(frames_done=10, frames_total=10, video="done")
    return r


def group():
    rs = [render("A"), render("B", film=False)]
    return {"group_id": "g", "url": "https://x/g", "status": "running" if state["stage"] == "going" else "completed", "renders": rs,
            "can_continue": state["stage"] == "test", "rest": REST if state["stage"] == "test" else None,
            "frames_done": sum(r["frames_done"] for r in rs), "frames_total": sum(r["frames_total"] for r in rs)}


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def answer(self, body, status=200):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def do_PUT(self):
        self.rfile.read(int(self.headers["Content-Length"])); self.answer({})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
        path = self.path.replace("/api/v1/renders", ""); seen.append((path, body))
        if path == "/uploads": return self.answer({"id": "u", "parts": 1, "part_size": 1 << 20, "urls": {"1": f"{BASE}/put"}}, 201)
        if path.endswith("/continue"):
            if state["code"]: return self.answer({"error": state["code"][1], "message": "why not"}, state["code"][0])
            state["stage"] = "going"
        self.answer(group() if "groups" in path or "shots" in (body or {}) else render("one"))
    def do_GET(self):
        path = self.path.replace("/api/v1/renders", "").split("?")[0]
        if path == "/groups/g": return self.answer(group())
        if path.endswith("/files"):
            rid = path.split("/")[1]
            f = lambda n: {"name": n, "size": 3, "url": f"{BASE}/f"}
            if rid == "B": return self.answer({"frames": [f("B.png")], "next_after": None, "video": None})
            n = render(rid)["frames_done"]
            return self.answer({"frames": [f(f"{rid}_{i:02d}.png") for i in range(n)], "next_after": None, "video": f(rid + ".mp4") if state["stage"] == "done" else None})
        self.answer(render(path[1:]) if path in ("/one", "/A") else b"abc")


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
BASE = os.environ["PARALON_BASE_URL"] = f"http://127.0.0.1:{server.server_port}"
threading.Thread(target=server.serve_forever, daemon=True).start()
sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
from paraloncloud_t import api, work
tmp = tempfile.mkdtemp(); work.folder, work.token = tmp, "prlc_x"
client = api.Client("prlc_x")


def go_on(j):
    assert work.go_on(j["id"])
    for _ in range(200):
        if not work.busy: return
        threading.Event().wait(0.02)
    raise AssertionError("still busy")


for settings in ({"frame_start": 1, "frame_end": 10, "video": True, "test": True},
                 {"frame_start": 1, "frame_end": 10, "video": True, "test": True, "shots": [{"camera": "A"}, {"camera": "B"}]}):
    state.update(stage="test", code=None)
    d = tempfile.mkdtemp(); f = os.path.join(d, "scene.blend"); open(f, "wb").write(b"x")
    out = os.path.join(tmp, "out" + str(len(settings)))
    work._upload({"dir": d, "file": f, "name": "house", "out": out, "settings": settings})
    j = work.jobs[0]
    assert seen[-1][1]["test"] is True
    many = "views" in j
    work._step(client, j)
    assert j["saved"] and work.tested(j) and j["rest"] == REST and len(j["got"]) == 6 + many, j

    # No credits: said, and it can be tried again. Too late: the button goes.
    state["code"] = (402, "credits_used"); go_on(j)
    assert work.error == "why not" and j["can_continue"] and j["saved"]
    state["code"] = (409, "nothing_left"); go_on(j)
    assert not j["can_continue"] and not work.tested(j)

    # Continued on the site already: followed from here.
    j["can_continue"] = True
    if many: j["views"][0]["got"].append("A.mp4")
    else: j["got"].append("one.mp4")  # of what there was: made again
    state.update(code=(409, "job_active") if many else None, stage="going"); go_on(j)
    assert seen[-1] == ("/groups/g/continue" if many else "/one/continue", {}), seen[-1]
    assert not work.error and not j["saved"] and j["status"] == "running" and not work.tested(j), (work.error, j)
    work._step(client, j); assert not j["saved"]
    state["stage"] = "done"; work._step(client, j)
    names = sorted(n for _, _, fs in os.walk(out) for n in fs)
    assert j["saved"] and len(names) == 11 + many and any(n.endswith(".mp4") for n in names), names
print("TEST FIRST OK")
