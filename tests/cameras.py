"""A render of several cameras, from the button's settings to the files on the
disk, with the site's part played here."""
import http.server, json, os, sys, tempfile, threading
seen, state = [], {"round": 0}
N = 7

class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def answer(self, body, status=200):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def renders(self, status):
        out = []
        for i in range(N):
            film = i == 0
            out.append({"id": f"r{i}", "camera": f"Cam {i}", "name": f"Cam_{i}", "animation": film, "status": status, "error": None,
                        "frames_done": 0 if status == "queued" else 2 if film else 1, "frames_total": 2 if film else 1, "video": "done" if film else None})
        return out
    def group(self, status, renders):
        return {"group_id": "g", "url": "https://x/g", "status": status, "frames_done": sum(r["frames_done"] for r in renders), "frames_total": 8, "renders": renders}
    def do_PUT(self):
        self.rfile.read(int(self.headers["Content-Length"])); self.answer({})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
        path = self.path.replace("/api/v1/renders", ""); seen.append(("POST " + path, body))
        if path == "/uploads": return self.answer({"id": "u", "parts": 1, "part_size": 1 << 20, "urls": {"1": f"{BASE}/put"}}, 201)
        if path == "": return self.answer(self.group("queued", self.renders("queued")) if "shots" in body else {"id": "one", "url": "https://x/one", "status": "queued"}, 201)
        self.answer(self.group("cancelled", self.renders("cancelled")))
    def do_GET(self):
        path = self.path.replace("/api/v1/renders", "").split("?")[0]; seen.append(("GET " + path, None))
        if path == "/groups/gone": return self.answer({"error": "not_found", "message": "no"}, 404)
        if path == "/groups/g": return self.answer(self.group("completed", self.renders("completed")))
        if path == "/r3/files": return self.answer({"error": "file_gone", "message": "gone"}, 410)
        if path.endswith("/files"):
            i = path[2]
            names = ["Cam_0_0001.png", "Cam_0_0002.png"] if i == "0" else [f"Cam_{i}.png"]
            f = lambda n: {"name": n, "size": 3, "url": f"{BASE}/f"}
            return self.answer({"frames": [f(n) for n in names], "next_after": None, "video": f("Cam_0.mp4") if i == "0" else None})
        self.answer(b"abc")

server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
BASE = os.environ["PARALON_BASE_URL"] = f"http://127.0.0.1:{server.server_port}"
threading.Thread(target=server.serve_forever, daemon=True).start()
sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
from paraloncloud_t import api, work
tmp = tempfile.mkdtemp(); work.folder, work.token = tmp, "prlc_x"

def send(settings):
    d = tempfile.mkdtemp(); f = os.path.join(d, "scene.blend"); open(f, "wb").write(b"x")
    work._upload({"dir": d, "file": f, "name": "house", "out": os.path.join(tmp, "out"), "settings": settings})
    return work.jobs[0]

# One camera is a render as before
one = send({"frame": 1, "camera": "Side"})
assert seen[-1] == ("POST ", {"upload_id": "u", "frame": 1, "camera": "Side"}) and one["id"] == "one" and "views" not in one
assert work.cameras({"frame": 1}) == [] and work.cameras({"camera": "Side"}) == ["Side"]

shots = [{"camera": f"Cam {i}"} for i in range(N)]
assert work.cameras({"shots": shots}) == [s["camera"] for s in shots]
j = send({"frame": 1, "shots": shots})
assert seen[-1][1]["shots"] == shots and j["id"] == "g" and len(j["views"]) == N and not j["saved"]

# A few cameras a round, a camera with its files gone does not hold up the rest,
# and each file is fetched once
client = api.Client("prlc_x")
work._step(client, j)
assert not j["saved"] and sum(p.endswith("/files") for p, _ in seen) == work.PAGES
work._step(client, j)
assert j["saved"] and j["status"] == "completed"
assert sum(p.endswith("/files") for p, _ in seen) == N
files = sorted(os.path.relpath(os.path.join(d, f), tmp + "/out") for d, _, fs in os.walk(tmp + "/out") for f in fs)
assert files == ["Cam_0/Cam_0.mp4", "Cam_0/Cam_0_0001.png", "Cam_0/Cam_0_0002.png"] + [f"Cam_{i}.png" for i in (1, 2, 4, 5, 6)], files
assert len(j["got"]) == 8

# Kept over a restart of Blender, stopped as one, and forgotten when deleted there
work.load(tmp); assert work.jobs[0]["views"][0]["camera"] == "Cam 0"
work.cancel("g")
for _ in range(100):
    if seen[-1][0] == "POST /groups/g/cancel": break
    threading.Event().wait(0.05)
assert seen[-1][0] == "POST /groups/g/cancel"
gone = work.jobs[0]; gone.update(id="gone", saved=False); work._step(client, gone); assert gone["status"] == "deleted" and gone["saved"]
print("CAMERAS OK")
