# SPDX-License-Identifier: GPL-3.0-or-later
"""ParalonCloud Render: render the open scene on cloud GPUs."""
import os
import time

import bpy

from . import api, work

FORMATS = {"JPEG": "JPEG", "OPEN_EXR": "EXR", "OPEN_EXR_MULTILAYER": "EXR"}
MAX_CAMERAS = 20
TEST_FROM, TEST_FRAMES = 10, 6  # the shortest animation with a test, and what it renders
ticked = {}  # scene name: the cameras ticked in the panel. Not kept in the file
STEPS = {"connect": "Waiting for your browser", "prepare": "Packing the scene", "upload": "Uploading", "continue": "Starting"}


def online():
    return bpy.app.online_access


def out_folder(name):
    """Beside the .blend; in the home folder for a scene that was never saved."""
    base = os.path.dirname(bpy.data.filepath)
    if not base or not os.access(base, os.W_OK):
        base = os.path.join(os.path.expanduser("~"), "ParalonCloud")
    return os.path.join(base, "renders", f"{name} {time.strftime('%Y-%m-%d %H-%M-%S')}")


def cameras(scene):
    return sorted({ob.name for ob in scene.objects if ob.type == "CAMERA"}, key=str.lower)


def chosen(scene):
    """Ticked, and still in the scene. None ticked: the scene's own camera."""
    return [n for n in cameras(scene) if n in ticked.get(scene.name, ())]


@bpy.app.handlers.persistent
def forget_cameras(*_):
    ticked.clear()


class PARALON_OT_connect(bpy.types.Operator):
    bl_idname = "paralon.connect"
    bl_label = "Connect"
    bl_description = "Sign in on paraloncloud.com in your browser"

    @classmethod
    def poll(cls, context):
        return online() and not work.busy

    def execute(self, context):
        # The browser is opened from the worker: bpy.ops would need the main
        # thread, webbrowser does not.
        import webbrowser
        work.connect(webbrowser.open)
        return {"FINISHED"}


class PARALON_OT_disconnect(bpy.types.Operator):
    bl_idname = "paralon.disconnect"
    bl_label = "Disconnect"
    bl_description = "Remove this computer's access to your ParalonCloud account"

    @classmethod
    def poll(cls, context):
        return online() and bool(work.token) and not work.busy

    def execute(self, context):
        work.disconnect()
        return {"FINISHED"}


class PARALON_OT_render(bpy.types.Operator):
    bl_idname = "paralon.render"
    bl_label = "Render on ParalonCloud"
    bl_description = "Send a copy of the scene to cloud GPUs and save the result beside your file. Uses your free minutes, then your credits"
    animation: bpy.props.BoolProperty(options={"SKIP_SAVE"})
    test: bpy.props.BoolProperty(options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        if properties.test:
            return f"Render {TEST_FRAMES} frames across the animation at final quality, and see what the rest costs. They count toward the full render"
        return cls.bl_description

    @classmethod
    def poll(cls, context):
        return online() and bool(work.token) and not work.busy

    def execute(self, context):
        scene = context.scene
        settings = {"format": FORMATS.get(scene.render.image_settings.file_format, "PNG")}
        if self.animation:
            if scene.frame_end <= scene.frame_start:
                self.report({"ERROR"}, "The frame range has only one frame")
                return {"CANCELLED"}
            settings.update(frame_start=scene.frame_start, frame_end=scene.frame_end)
            if settings["format"] != "EXR":
                settings["video"] = True
            if self.test and scene.frame_end - scene.frame_start + 1 >= TEST_FROM:
                settings["test"] = True
        else:
            settings["frame"] = scene.frame_current
        views = chosen(scene)
        if len(views) > MAX_CAMERAS:
            self.report({"ERROR"}, f"Up to {MAX_CAMERAS} cameras in one render")
            return {"CANCELLED"}
        if len(views) > 1:
            settings["shots"] = [{"camera": n} for n in views]
        elif views:
            settings["camera"] = views[0]
        name = os.path.splitext(os.path.basename(bpy.data.filepath))[0] or "untitled"
        copy = os.path.join(work.scratch(), "scene.blend")
        # A copy with the changes not saved yet; the open file stays as it is.
        try:
            bpy.ops.wm.save_as_mainfile(filepath=copy, copy=True, check_existing=False)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        work.render(bpy.app.binary_path, bpy.app.version[:2], copy, name, out_folder(name), settings, bpy.data.filepath)
        return {"FINISHED"}


class PARALON_OT_camera(bpy.types.Operator):
    bl_idname = "paralon.camera"
    bl_label = "Render This Camera"
    bl_description = "Render the scene from the cameras ticked here. With none ticked, from the scene's own"
    camera: bpy.props.StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        ticked.setdefault(context.scene.name, set()).symmetric_difference_update({self.camera})
        return {"FINISHED"}


class PARALON_OT_cameras(bpy.types.Operator):
    bl_idname = "paralon.cameras"
    bl_label = "All Cameras"
    bl_description = "Tick every camera of the scene, or none"

    def execute(self, context):
        names = cameras(context.scene)
        ticked[context.scene.name] = set() if len(chosen(context.scene)) == len(names) else set(names)
        return {"FINISHED"}


class PARALON_OT_render_anyway(bpy.types.Operator):
    bl_idname = "paralon.render_anyway"
    bl_label = "Render Anyway"
    bl_description = "Render the scene without what is listed above"

    @classmethod
    def poll(cls, context):
        return online() and bool(work.pending) and not work.busy

    def execute(self, context):
        work.render_anyway()
        return {"FINISHED"}


class PARALON_OT_stop(bpy.types.Operator):
    bl_idname = "paralon.stop"
    bl_label = "Cancel"
    bl_description = "Stop what the add-on is doing"

    def execute(self, context):
        work.stop()
        work.drop_pending()
        return {"FINISHED"}


class PARALON_OT_cancel(bpy.types.Operator):
    bl_idname = "paralon.cancel"
    bl_label = "Stop this render?"
    bl_description = "Stop this render. The finished frames are kept"
    job: bpy.props.StringProperty(options={"SKIP_SAVE"})

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        work.cancel(self.job)
        return {"FINISHED"}


class PARALON_OT_go_on(bpy.types.Operator):
    bl_idname = "paralon.go_on"
    bl_label = "Render the Rest"
    bl_description = "Render the frames that are missing, in the same render. Uses your free minutes, then your credits"
    job: bpy.props.StringProperty(options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return online() and bool(work.token) and not work.busy

    def execute(self, context):
        work.go_on(self.job)
        return {"FINISHED"}


CLASSES = (PARALON_OT_connect, PARALON_OT_disconnect, PARALON_OT_render, PARALON_OT_camera, PARALON_OT_cameras, PARALON_OT_render_anyway, PARALON_OT_stop, PARALON_OT_cancel, PARALON_OT_go_on)


# --- the panel ---

def wrapped(layout, text, context, icon="NONE"):
    """Blender does not break lines in a label."""
    width = max(20, int(context.region.width / (7 * context.preferences.system.ui_scale)) - 6)
    col, line = layout.column(align=True), ""
    lines = []
    for word in text.split():
        if line and len(line) + len(word) + 1 > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    for i, l in enumerate(lines + [line]):
        col.label(text=l, icon=icon if i == 0 else ("BLANK1" if icon != "NONE" else "NONE"))


def paying(a):
    parts = []
    left = a.get("free_minutes_left")
    if left:
        parts.append(f"{left:g} free minutes")
    parts.append(f"${a.get('credits_available') or 0:.2f} credits")
    return ", ".join(parts)


def minutes(m):
    return f"{m * 60:.0f} s" if m < 1 else f"{m:.1f} min" if m < 10 else f"{m:.0f} min"


def rest_line(rest, a):
    """What the rest comes to, and in dollars when the free minutes do not cover it."""
    low, high = minutes(rest["minutes_low"]), minutes(rest["minutes_high"])
    if low.split()[1] == high.split()[1] and low != high:
        low = low.split()[0]
    text = "The rest: about " + (low if low == high else f"{low} to {high}") + " of compute time"
    if (a.get("free_minutes_left") or 0) >= rest["minutes_high"]:
        return text + ", covered by your free minutes"
    low, high = f"${rest['credits_low']:.2f}", f"${rest['credits_high']:.2f}"
    return text + ", " + (low if low == high else f"{low} to {high}")


def job_line(j):
    if j["status"] == "queued":
        n = j.get("queue_position")
        return f"In the queue, position {n}" if n else "In the queue"
    if j["status"] == "starting":
        return "Starting"
    if j["status"] == "running":
        text = f"{j['frames_done'] or 0} of {j['frames_total']} frames" if j["animation"] else "Rendering"
        eta = j.get("eta_seconds")
        return text + (f", about {max(1, round(eta / 60))} min left" if eta else "")
    if j["status"] == "completed" and not j["saved"]:
        return "Saving the files"
    cost = j.get("credits_used") or 0
    if work.tested(j):
        return f"Test ready, {j['frames_done'] or 0} frames" + (f", ${cost:.4f}" if cost else "")
    done = f"{j['frames_done'] or 0} of {j['frames_total']} frames" if j["animation"] else {"completed": "Done"}.get(j["status"], j["status"].capitalize())
    return done + (f", ${cost:.4f}" if cost else "")


def group_line(j):
    """A render of several cameras; each one's own line is under it."""
    if j["status"] == "queued":
        return "In the queue"
    if j["status"] in work.ACTIVE:
        return f"{j['frames_done'] or 0} of {j['frames_total']} frames"
    if not j["saved"] and j["status"] in {"completed", "partial"}:
        return "Saving the files"
    cost = j.get("credits_used") or 0
    if work.tested(j):
        return f"Test ready, {j['frames_done'] or 0} frames, {len(j['views'])} cameras" + (f", ${cost:.4f}" if cost else "")
    return f"{j['frames_done'] or 0} of {j['frames_total']} frames, {len(j['views'])} cameras" + (f", ${cost:.4f}" if cost else "")


def draw_cameras(layout, scene, context):
    names, views = cameras(scene), chosen(scene)
    if len(names) < 2:
        return views
    header, body = layout.panel("PARALON_cameras")
    header.label(text=f"Cameras ({len(views)} of {len(names)})" if views else "Cameras")
    if not body:
        return views
    row = body.row()
    if len(views) > MAX_CAMERAS:
        row.label(text=f"Up to {MAX_CAMERAS} in one render", icon="ERROR")
    else:
        row.label(text="" if views else "None ticked: the scene's own")
    row.operator("paralon.cameras", text="None" if len(views) == len(names) else "All")
    col = body.column(align=True)
    for n in names:
        row = col.row()
        row.alignment = "LEFT"
        row.operator("paralon.camera", text=n, translate=False, emboss=False, icon="CHECKBOX_HLT" if n in views else "CHECKBOX_DEHLT").camera = n
    return views


class PARALON_PT_panel(bpy.types.Panel):
    bl_label = "ParalonCloud"
    bl_idname = "PARALON_PT_panel"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "render"
    bl_order = 0

    def draw(self, context):
        layout, scene = self.layout, context.scene
        if not online():
            wrapped(layout, "Needs internet: turn on Allow Online Access.", context, "INTERNET_OFFLINE")
            layout.prop(context.preferences.system, "use_online_access")
            return
        if work.error:
            wrapped(layout.box(), work.error, context, "ERROR")
        if work.busy:
            row = layout.row(align=True)
            if work.busy in {"pack", "upload"}:
                row.progress(factor=work.progress, text=f"{'Packing' if work.busy == 'pack' else 'Uploading'} {work.progress:.0%}")
            else:
                row.label(text=STEPS[work.busy] + "...", icon="SORTTIME")
            row.operator("paralon.stop", text="", icon="X")
        if not work.token:
            if not work.busy:
                wrapped(layout, "Render on cloud GPUs. Free trial, no credit card.", context)
                layout.operator("paralon.connect", icon="URL")
            return

        if work.pending:
            box = layout.box()
            box.label(text="Will be missing from the render:", icon="ERROR")
            for w in work.pending["warnings"]:
                wrapped(box, w, context)
            row = box.row(align=True)
            row.operator("paralon.render_anyway")
            row.operator("paralon.stop")
        else:
            views = draw_cameras(layout, scene, context)
            which = f"{len(views)} cameras" if len(views) > 1 else views[0] if views else ""
            col = layout.column(align=True)
            col.scale_y = 1.3
            col.enabled = len(views) <= MAX_CAMERAS
            col.operator("paralon.render", text=f"Render Frame {scene.frame_current}" + (f" ({which})" if which else ""), icon="RENDER_STILL")
            frames = scene.frame_end - scene.frame_start + 1
            if frames > 1:
                col.operator("paralon.render", text=f"Render Animation ({frames} frames{which and ', ' + which})", icon="RENDER_ANIMATION").animation = True
            if frames >= TEST_FROM:
                op = col.operator("paralon.render", text=f"Test First ({TEST_FRAMES} frames{which and ', ' + which})", icon="VIEWZOOM")
                op.animation = op.test = True
        if work.account:
            col = layout.column(align=True)
            col.active = False
            col.label(text=paying(work.account))
            price = work.account.get("price_per_4090_hour")
            if price:
                col.label(text=f"${price:.2f} per hour of compute time")

        for j in list(work.jobs):
            box = layout.box()
            views = j.get("views")
            line = job_line(j) if views is None else group_line(j)
            row = box.row(align=True)
            row.label(text=j["name"], icon={"completed": "CHECKMARK", "failed": "ERROR", "partial": "ERROR"}.get(j["status"], "NONE" if j["saved"] else "RENDER_ANIMATION"))
            if j["got"]:
                row.operator("wm.path_open", text="", icon="FILE_FOLDER").filepath = j["out"]
            row.operator("wm.url_open", text="", icon="URL").url = j["url"]
            if j["status"] in work.ACTIVE:
                row.operator("paralon.cancel", text="", icon="X").job = j["id"]
                box.progress(factor=(j.get("progress") or 0) / 100, text=line)
            else:
                box.label(text=line)
            # Each camera while it renders; after that only what went wrong.
            col = box.column(align=True)
            for v in views or []:
                if not j["saved"]:
                    col.label(text=f"{v['camera']}: {job_line(v)}", translate=False)
                if v.get("error"):
                    wrapped(col, f"{v['camera']}: {v['error']}", context)
            if j.get("error"):
                wrapped(box, j["error"], context)
            if j.get("can_continue") and j["status"] not in work.ACTIVE:
                rest = j.get("rest") if work.tested(j) else None
                if rest:
                    wrapped(box, rest_line(rest, work.account), context)
                text = "Render the Rest" + (f" ({rest['frames']} frames)" if rest else "")
                box.operator("paralon.go_on", text=text if work.tested(j) else "Render the Missing Frames", icon="PLAY").job = j["id"]


class PARALON_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    def draw(self, context):
        row = self.layout.row()
        row.label(text="Connected. The panel is in Properties > Render." if work.token else "Connect in Properties > Render.")
        if work.token:
            row.operator("paralon.disconnect")
        row.operator("wm.url_open", text="Help", icon="HELP").url = api.BASE + "/docs/render#blender-add-on"


def render_menu(self, context):
    self.layout.separator()
    self.layout.operator("paralon.render", text="Render Frame on ParalonCloud").animation = False
    self.layout.operator("paralon.render", text="Render Animation on ParalonCloud").animation = True


_drawn = None


def tick():
    """The panel is redrawn when something it shows has changed. Nothing is
    sent while Blender is set to stay offline."""
    global _drawn
    if online():
        work.start_following()
    else:
        work.pause()
    now = repr((work.busy, round(work.progress, 2), work.error, bool(work.token), work.account, work.pending, work.jobs))
    if now != _drawn:
        _drawn = now
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type in {"PROPERTIES", "PREFERENCES"}:
                    area.tag_redraw()
    return 0.5


def register():
    work.load(bpy.utils.extension_path_user(__package__, create=True))
    for c in CLASSES + (PARALON_PT_panel, PARALON_Preferences):
        bpy.utils.register_class(c)
    bpy.types.TOPBAR_MT_render.append(render_menu)
    bpy.app.handlers.load_post.append(forget_cameras)
    bpy.app.timers.register(tick, first_interval=1, persistent=True)


def unregister():
    work.shut_down()
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    bpy.types.TOPBAR_MT_render.remove(render_menu)
    bpy.app.handlers.load_post.remove(forget_cameras)
    ticked.clear()
    for c in reversed(CLASSES + (PARALON_PT_panel, PARALON_Preferences)):
        bpy.utils.unregister_class(c)
