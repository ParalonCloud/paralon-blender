# SPDX-License-Identifier: GPL-3.0-or-later
"""ParalonCloud Render: render the open scene on cloud GPUs."""
import os
import time

import bpy

from . import api, work

FORMATS = {"JPEG": "JPEG", "OPEN_EXR": "EXR", "OPEN_EXR_MULTILAYER": "EXR"}
STEPS = {"connect": "Waiting for your browser", "prepare": "Packing the scene", "upload": "Uploading"}


def online():
    return bpy.app.online_access


def out_folder(name):
    """Beside the .blend; in the home folder for a scene that was never saved."""
    base = os.path.dirname(bpy.data.filepath)
    if not base or not os.access(base, os.W_OK):
        base = os.path.join(os.path.expanduser("~"), "ParalonCloud")
    return os.path.join(base, "renders", f"{name} {time.strftime('%Y-%m-%d %H-%M-%S')}")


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
        else:
            settings["frame"] = scene.frame_current
        name = os.path.splitext(os.path.basename(bpy.data.filepath))[0] or "untitled"
        copy = os.path.join(work.scratch(), "scene.blend")
        # A copy with the changes not saved yet; the open file stays as it is.
        try:
            bpy.ops.wm.save_as_mainfile(filepath=copy, copy=True, check_existing=False)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        work.render(bpy.app.binary_path, bpy.app.version[:2], copy, name, out_folder(name), settings)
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


CLASSES = (PARALON_OT_connect, PARALON_OT_disconnect, PARALON_OT_render, PARALON_OT_render_anyway, PARALON_OT_stop, PARALON_OT_cancel)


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
    done = f"{j['frames_done'] or 0} of {j['frames_total']} frames" if j["animation"] else {"completed": "Done"}.get(j["status"], j["status"].capitalize())
    return done + (f", ${cost:.4f}" if cost else "")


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
            if work.busy == "upload":
                row.progress(factor=work.progress, text=f"Uploading {work.progress:.0%}")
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
            col = layout.column(align=True)
            col.scale_y = 1.3
            col.operator("paralon.render", text=f"Render Frame {scene.frame_current}", icon="RENDER_STILL")
            frames = scene.frame_end - scene.frame_start + 1
            if frames > 1:
                col.operator("paralon.render", text=f"Render Animation ({frames} frames)", icon="RENDER_ANIMATION").animation = True
        if work.account:
            col = layout.column(align=True)
            col.active = False
            col.label(text=paying(work.account))
            price = work.account.get("price_per_4090_hour")
            if price:
                col.label(text=f"${price:.2f} per hour of compute time")

        for j in list(work.jobs):
            box = layout.box()
            row = box.row(align=True)
            row.label(text=j["name"], icon={"completed": "CHECKMARK", "failed": "ERROR"}.get(j["status"], "NONE" if j["saved"] else "RENDER_ANIMATION"))
            if j["got"]:
                row.operator("wm.path_open", text="", icon="FILE_FOLDER").filepath = j["out"]
            row.operator("wm.url_open", text="", icon="URL").url = j["url"]
            if j["status"] in work.ACTIVE:
                row.operator("paralon.cancel", text="", icon="X").job = j["id"]
                box.progress(factor=(j.get("progress") or 0) / 100, text=job_line(j))
            else:
                box.label(text=job_line(j))
            if j.get("error"):
                wrapped(box, j["error"], context)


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
    bpy.app.timers.register(tick, first_interval=1, persistent=True)


def unregister():
    work.shut_down()
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    bpy.types.TOPBAR_MT_render.remove(render_menu)
    for c in reversed(CLASSES + (PARALON_PT_panel, PARALON_Preferences)):
        bpy.utils.unregister_class(c)
