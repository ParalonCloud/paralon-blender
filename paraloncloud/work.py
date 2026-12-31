# SPDX-License-Identifier: GPL-3.0-or-later
"""What the add-on is doing. The network and the second Blender run in worker
threads, which never touch bpy; the panel reads this state."""
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile

from . import api, auth

PREPARE = os.path.join(os.path.dirname(__file__), "prepare.py")
ACTIVE = {"queued", "starting", "running"}
PACKED = (".blend", ".png", ".jpg", ".jpeg", ".exr", ".webp", ".mp4", ".mov", ".mkv", ".vdb", ".abc")  # smaller in no ZIP
MOST = 40 << 30  # bytes the machines unpack
KEEP = 8  # renders shown in the panel
PAGES = 5  # cameras asked for their files in one round: the key has a limit per minute

lock = threading.RLock()
wake = threading.Event()
folder = ""          # where the key and the list of renders are kept
token = ""
account = {}         # /renders/options
jobs = []            # newest first
busy = ""            # the one thing being done now: connect, prepare, upload
progress = 0.0
error = ""
pending = None       # a packed scene waiting for "Render anyway"
_stop = threading.Event()
_quit = threading.Event()
_follower = None


def load(path):
    global folder, token, jobs
    folder = path
    token = api.load_json(os.path.join(path, "account.json"), {}).get("key", "")
    jobs = api.load_json(os.path.join(path, "renders.json"), [])


def _save_jobs():
    with lock:
        api.save_json(os.path.join(folder, "renders.json"), jobs)


def _set(**kw):
    with lock:
        globals().update(kw)


def _forget_key():
    with lock:
        _set(token="", account={})
        try:
            os.remove(os.path.join(folder, "account.json"))
        except OSError:
            pass


def _run(name, fn, *args):
    """One thing at a time; its failure ends up in the panel."""
    with lock:
        if busy:
            return False
        _stop.clear()
        _set(busy=name, progress=0.0, error="")

    def body():
        try:
            fn(*args)
        except api.ApiError as e:
            if e.status == 401:
                _forget_key()
                _set(error="This connection was removed. Connect again.")
            else:
                _set(error=str(e))
        except api.Offline as e:
            _set(error=str(e))
        except Exception as e:  # shown, not lost in a thread
            _set(error=f"{type(e).__name__}: {e}")
        finally:
            _set(busy="")
            wake.set()

    threading.Thread(target=body, daemon=True).start()
    return True


def stop():
    _stop.set()


# --- account ---

def connect(open_browser):
    def go():
        key = auth.connect(open_browser, _stop.is_set)
        if key:
            api.save_json(os.path.join(folder, "account.json"), {"key": key})
            _set(token=key)
            _set(account=api.Client(key).options())
    return _run("connect", go)


def disconnect():
    key = token
    _forget_key()
    threading.Thread(target=auth.disconnect, args=(key,), daemon=True).start()


# --- a render ---

def scratch():
    return tempfile.mkdtemp(prefix="paraloncloud-")


def drop_pending():
    global pending
    with lock:
        if pending:
            shutil.rmtree(pending["dir"], ignore_errors=True)
        pending = None


def render(blender, version, copy, name, out, settings, origin=""):
    """copy: the open scene, saved into a folder of its own by the caller.
    origin: where the scene itself is saved, "" when it never was."""
    drop_pending()
    ok = _run("prepare", _prepare, blender, {"dir": os.path.dirname(copy), "file": copy, "name": name, "out": out, "settings": settings, "version": version, "origin": origin})
    if not ok:
        shutil.rmtree(os.path.dirname(copy), ignore_errors=True)
    return ok


def render_anyway():
    global pending
    with lock:
        if busy or not pending:
            return False
        p, pending = pending, None
    return _run("upload", _upload, p)


def cameras(settings):
    """The cameras chosen in the panel; none is the scene's own."""
    return [s["camera"] for s in settings.get("shots", [settings]) if s.get("camera")]


def _prepare(blender, p):
    global pending
    keep = False
    try:
        report = os.path.join(p["dir"], "report.json")
        log = os.path.join(p["dir"], "log.txt")
        env = {**os.environ, "PARALON_ORIGIN": p.get("origin", "")}
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        with open(log, "wb") as out:
            proc = subprocess.Popen([blender, "-b", "--factory-startup", "--disable-autoexec", p["file"], "-P", PREPARE, "--", report, *cameras(p["settings"])],
                                    stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env, **flags)
            while proc.poll() is None:
                if _stop.is_set() or _quit.is_set():
                    proc.kill()
                    proc.wait()
                    return
                time.sleep(0.1)
        found = api.load_json(report, None)
        if not found:
            raise api.ApiError(0, "prepare", "The scene could not be packed. Pack it with File > External Data > Pack Resources and try again.")
        if found["errors"]:
            raise api.ApiError(0, "scene", " ".join(found["errors"]))
        p["files"] = found.get("files") or []
        newest = newest_blender()
        if newest and p["version"] > newest:
            found["warnings"].append("What only Blender {}.{} has: the render uses {}.{}".format(*p["version"], *newest))
        if found["warnings"]:
            # The person decides: these would cost money and look wrong.
            with lock:
                pending = {**p, "warnings": found["warnings"]}
            keep = True
            return
        keep = True
        _set(busy="upload")
        _upload(p)
    finally:
        if not keep:
            shutil.rmtree(p["dir"], ignore_errors=True)


def newest_blender():
    try:
        return max(tuple(int(x) for x in v["version"].split(".")[:2]) for v in account.get("blender_versions") or [])
    except ValueError:
        return None


def _project(p):
    """The ZIP of the scene and the files beside it; None when stopped."""
    files = [[p["file"], p["name"] + ".blend"], *p["files"]]
    try:
        total = sum(os.path.getsize(path) for path, _ in files)
    except OSError as e:
        raise api.ApiError(0, "file", f"A file of the scene cannot be read: {os.path.basename(e.filename or '')}") from e
    if total > MOST:
        raise api.ApiError(0, "size", f"The project is {total / (1 << 30):.0f} GB. The limit is {MOST >> 30} GB.")
    if total > shutil.disk_usage(p["dir"]).free:
        raise api.ApiError(0, "disk", f"Not enough free disk space to pack the project: it needs {total / (1 << 30):.1f} GB.")
    out, done = os.path.join(p["dir"], "project.zip"), 0
    with zipfile.ZipFile(out, "w") as z:
        for path, inside in files:
            info = zipfile.ZipInfo(inside, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED if path.lower().endswith(PACKED) else zipfile.ZIP_DEFLATED
            info._compresslevel = 1  # a large cache should not take minutes
            info.external_attr = 0o644 << 16
            size = os.path.getsize(path)
            with open(path, "rb") as src, z.open(info, "w", force_zip64=size > 1 << 30) as to:
                while chunk := src.read(1 << 20):
                    if _stop.is_set() or _quit.is_set():
                        return None
                    to.write(chunk)
                    done += len(chunk)
                    _set(progress=done / max(total, 1))
    return out


def _upload(p):
    try:
        client = api.Client(token)
        _set(progress=0.0)
        file, kind = p["file"], ".blend"
        if p.get("files"):
            _set(busy="pack")
            file, kind = _project(p), ".zip"
            if not file:
                return
            _set(busy="upload", progress=0.0)
        up = client.upload(file, p["name"] + kind, lambda x: _set(progress=x), lambda: _stop.is_set() or _quit.is_set())
        if not up:
            return
        job = client.start(up, p["settings"])
        new = {"id": job.get("group_id") if "shots" in p["settings"] else job["id"], "url": job["url"], "name": p["name"], "out": p["out"], "got": [], "saved": False}
        if "shots" in p["settings"]:
            new["views"] = []
            _update_group(new, job)
        else:
            new.update(_shown(job))
        with lock:
            jobs.insert(0, new)
            # A render still going stays, however old.
            old = [j for i, j in enumerate(jobs) if i >= KEEP and j["saved"]]
            jobs[:] = [j for j in jobs if j not in old]
        _save_jobs()
    finally:
        shutil.rmtree(p["dir"], ignore_errors=True)


def _shown(job):
    keys = ("status", "error", "frames_done", "frames_total", "progress", "eta_seconds", "queue_position", "animation",
            "credits_used", "credits_estimate", "free_minutes_used", "can_continue", "test_frames", "rest")
    return {k: job.get(k) for k in keys}


def _update_group(j, group):
    """A render of several cameras: one entry in the panel, with a view for
    each camera that is followed and saved as a render of its own."""
    known = {v["id"]: v for v in j["views"]}
    views = []
    # Right after the start the answer may come without its list.
    for r in group.get("renders") or []:
        v = known.get(r["id"]) or {"id": r["id"], "camera": r.get("camera") or "", "got": [], "seen": 0, "saved": False}
        # The camera is cleared by the site when the file has none of that name.
        name = safe(r.get("name") or v["camera"] or r["id"][:8])
        v["out"] = os.path.join(j["out"], name) if r.get("animation") else j["out"]
        v.update(_shown(r), video=r.get("video"))
        views.append(v)
    done, total = group.get("frames_done") or 0, group.get("frames_total") or 0
    with lock:
        if views:
            j["views"] = views
        j.update(_shown(group), progress=100 * done / total if total else 0, animation=True)


def cancel(job_id):
    group = any(j["id"] == job_id and "views" in j for j in list(jobs))

    def go():
        try:
            client = api.Client(token)
            (client.cancel_group if group else client.cancel)(job_id)
        except (api.ApiError, api.Offline) as e:
            _set(error=str(e))
        wake.set()
    threading.Thread(target=go, daemon=True).start()


def tested(j):
    """Its test frames are done, and the rest waits for a word."""
    return bool(j.get("can_continue")) and any(v["status"] == "completed" and v.get("test_frames") for v in j.get("views") or [j])


def go_on(job_id):
    """Render the rest: after a test, or where the render stopped."""
    j = next((j for j in list(jobs) if j["id"] == job_id), None)
    return bool(j) and _run("continue", _go_on, j)


def _go_on(j):
    group = "views" in j
    client = api.Client(token)
    try:
        job = client.go_on(j["id"], group)
    except api.ApiError as e:
        # Continued on the site already: follow it here.
        if e.code != "job_active":
            if e.status in (404, 409, 410):
                with lock:
                    j["can_continue"] = False
                _save_jobs()
            raise
        job = (client.group if group else client.get)(j["id"])
    with lock:
        for v in j["views"] if group else [j]:
            if v.get("can_continue") or v is j:
                # The MP4 of what there was is made again, with every frame.
                v.update(saved=False, got=[n for n in v["got"] if not n.lower().endswith(".mp4")])
        j["saved"] = False
        if group:
            _update_group(j, job)
        else:
            j.update(_shown(job))
    _save_jobs()


# --- following and downloading ---

def start_following():
    global _follower
    if not (_follower and _follower.is_alive()):
        _quit.clear()
        _follower = threading.Thread(target=_follow, daemon=True)
        _follower.start()


def pause():
    """Offline by the person's choice: whatever is going on stops."""
    if _follower and _follower.is_alive():
        _quit.set()
        _stop.set()
        wake.set()


def shut_down():
    _quit.set()
    _stop.set()
    wake.set()
    drop_pending()


def _follow():
    next_account = 0.0
    while not _quit.is_set():
        wake.clear()
        key = token
        open_jobs = [j for j in list(jobs) if not j["saved"]] if key else []
        try:
            if key and (open_jobs or time.monotonic() > next_account):
                got = api.Client(key).options()
                if key == token:
                    _set(account=got)
                next_account = time.monotonic() + 300
            for j in open_jobs:
                _step(api.Client(key), j)
        except api.ApiError as e:
            if e.status == 401 and key == token:
                _forget_key()
                _set(error="This connection was removed. Connect again.")
        except api.Offline:
            pass  # the next round tries again
        except OSError as e:
            _set(error=f"The files cannot be saved: {e.strerror or e}")
        wake.wait(10 if open_jobs else 60)


def _step(client, j):
    try:
        job = (client.group if "views" in j else client.get)(j["id"])
    except api.ApiError as e:
        if e.status == 404:  # deleted on the site
            with lock:
                j.update(saved=True, status="deleted")
            _save_jobs()
            return
        raise
    if "views" in j:
        return _step_group(client, j, job)
    with lock:
        j.update(_shown(job))
    ended = job["status"] not in ACTIVE
    if job.get("frames_done"):
        _download(client, j)
    # The MP4 is made after the last frame.
    if ended and job.get("video") != "pending":
        with lock:
            j["saved"] = True
    _save_jobs()


def _step_group(client, j, group):
    _update_group(j, group)
    asked = 0
    # Those with the most to fetch first, so that none waits for good.
    for v in sorted(j["views"], key=lambda v: v["seen"] - (v["frames_done"] or 0)):
        done = v["frames_done"] or 0
        ended = v["status"] not in ACTIVE and v["video"] != "pending"
        if v["saved"] or _quit.is_set():
            continue
        if done and (ended or done > v["seen"]):
            if asked == PAGES:
                break
            asked += 1
            try:
                _download(client, v)
            except api.ApiError as e:
                # One camera's files gone must not hold up the others.
                if e.status in (401, 429):
                    raise
            if _quit.is_set():
                break
        with lock:
            v["seen"], v["saved"] = done, ended
    with lock:
        j["got"] = [n for v in j["views"] for n in v["got"]]
        j["saved"] = bool(j["views"]) and all(v["saved"] for v in j["views"])
    _save_jobs()


def _download(client, j):
    after = None
    while not _quit.is_set():
        page = client.files(j["id"], after)
        for item in page["frames"] + ([page["video"]] if page.get("video") else []):
            name = safe(item["name"])
            if name in j["got"]:
                continue
            os.makedirs(j["out"], exist_ok=True)
            api.download(item["url"], os.path.join(j["out"], name), item.get("size"))
            with lock:
                j["got"].append(name)
            if _quit.is_set():
                return
        after = page.get("next_after")
        if after is None:
            return


def safe(name):
    """A file name from the network, as a plain name in our folder."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.basename(name)).strip(". ") or "file"
