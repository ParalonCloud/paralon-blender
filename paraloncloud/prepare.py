# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs in a second Blender, in the background, on a copy of the scene:

    blender -b --factory-startup --disable-autoexec copy.blend -P prepare.py -- report.json [camera ...]

Puts what the scene uses into the file. What a .blend cannot hold (simulation
caches, Alembic, USD, image sequences) is listed with its place in the project's
ZIP, which work.py makes. The scene that is open in front of the person is never
touched."""
import json
import os
import re
import sys

import bpy

ENGINES = {"CYCLES", "BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH"}


def names(items, limit=3):
    items = sorted(set(items))
    return ", ".join(items[:limit]) + (f" and {len(items) - limit} more" if len(items) > limit else "")


def every_id():
    for prop in bpy.data.bl_rna.properties:
        if prop.type == "COLLECTION" and prop.identifier != "libraries":
            yield from list(getattr(bpy.data, prop.identifier))


def make_local():
    """Linked .blend files become part of this one. Overrides first: they stand
    on the linked data that is made local after them."""
    # A linked material stays linked while only linked things use it, so what a
    # linked object holds follows in the next rounds.
    left = -1
    for overrides in (True, *[False] * 10):
        linked = sum(1 for x in every_id() if x.library is not None)
        if not overrides and linked in (0, left):
            break
        left = left if overrides else linked
        for item in every_id():
            try:
                if overrides and item.library is None and item.override_library:
                    item.make_local(clear_liboverride=True)
                elif not overrides and item.library is not None:
                    item.make_local()
            except (ReferenceError, RuntimeError):
                pass


def exists(path, library=None):
    return bool(path) and os.path.exists(bpy.path.abspath(path, library=library))


# The scene as the person has it: "//" in it starts there, not at this copy.
ORIGIN = os.environ.get("PARALON_ORIGIN", "")


class Project:
    """The files that go beside the .blend, under the path they have here: the
    machine finds them by the end of it."""

    def __init__(self):
        self.files, self.lost = {}, []

    def place(self, path):
        if not path:
            return ""
        full = bpy.path.abspath(path)
        if not os.path.exists(full) and path.startswith("//") and ORIGIN:
            full = os.path.join(os.path.dirname(ORIGIN), path[2:])
        return os.path.abspath(full)

    def add(self, full, inside=None):
        drive, rest = os.path.splitdrive(full)
        inside = inside or "/".join(["files", *re.sub(r"[^A-Za-z0-9]", "", drive).split(), *rest.replace("\\", "/").strip("/").split("/")])
        self.files.setdefault(full, inside)

    def folder(self, full, inside=None):
        found = False
        for at, _, names in os.walk(full):
            for n in names:
                found = True
                path = os.path.join(at, n)
                self.add(path, inside and "/".join([inside, *os.path.relpath(path, full).split(os.sep)]))
        return found

    def take(self, owner, x, attr, sequence=False, folder=False):
        """The file, folder or sequence that x has in attr."""
        full = self.place(getattr(x, attr))
        ok = False
        if full and folder:
            ok = self.folder(full)
        elif full and sequence:
            at, name = os.path.split(full)
            like = re.compile(r"\d+".join(re.escape(p) for p in re.split(r"\d+(?=\D*$)", name, maxsplit=1)) + "$")
            for n in sorted(os.listdir(at)) if os.path.isdir(at) else []:
                if like.match(n):
                    ok = True
                    self.add(os.path.join(at, n))
        elif full and os.path.isfile(full):
            ok = True
            self.add(full)
        if not ok:
            self.lost.append(owner)
        elif bpy.path.abspath(getattr(x, attr)) != full:
            setattr(x, attr, full)
        return ok


def simulations(scene, project):
    unbaked, on_disk = [], []
    stem = os.path.splitext(os.path.basename(ORIGIN))[0]
    beside = os.path.join(os.path.dirname(ORIGIN), "blendcache_" + stem) if ORIGIN else ""

    def cache(owner, c):
        if c.use_external:
            project.take(owner, c, "filepath", folder=True)
        elif c.use_disk_cache:
            on_disk.append(owner)
        elif not c.is_baked:
            unbaked.append(owner)

    if scene.rigidbody_world and scene.rigidbody_world.enabled and scene.rigidbody_world.point_cache:
        cache("Rigid Body World", scene.rigidbody_world.point_cache)
    for ob in scene.objects:
        for m in ob.modifiers:
            if not m.show_render:
                continue
            if m.type in {"CLOTH", "SOFT_BODY"}:
                cache(ob.name, m.point_cache)
            elif m.type == "DYNAMIC_PAINT" and m.canvas_settings:
                for s in m.canvas_settings.canvas_surfaces:
                    cache(ob.name, s.point_cache)
            elif m.type == "PARTICLE_SYSTEM" and m.particle_system.settings.physics_type != "NO":
                if m.particle_system.settings.type == "EMITTER" or m.particle_system.use_hair_dynamics:
                    cache(ob.name, m.particle_system.point_cache)
            elif m.type == "FLUID" and m.fluid_type == "DOMAIN" and m.domain_settings:
                project.take(ob.name, m.domain_settings, "cache_directory", folder=True)
            elif m.type == "MESH_CACHE":
                project.take(ob.name, m, "filepath")
            elif m.type == "OCEAN" and m.is_cached:
                project.take(ob.name, m, "filepath", folder=True)
            elif m.type == "NODES":
                for b in getattr(m, "bakes", []):
                    target = b.bake_target if b.bake_target != "INHERIT" else m.bake_target
                    if target == "DISK":
                        if b.use_custom_path:
                            project.take(ob.name, b, "directory", folder=True)
                        elif m.bake_directory:
                            project.take(ob.name, m, "bake_directory", folder=True)
    # Blender keeps these beside the scene, in a folder with its name.
    if on_disk and not (beside and project.folder(beside, "blendcache_" + stem)):
        project.lost += on_disk
    return unbaked


def linked_caches(scene):
    """Simulations of a linked file are beside that file: once its objects are
    part of this one, Blender looks for them here."""
    out = []
    for ob in scene.objects:
        if ob.library or ob.data and ob.data.library:
            for m in ob.modifiers:
                c = m.point_cache if m.type in {"CLOTH", "SOFT_BODY"} else m.particle_system.point_cache if m.type == "PARTICLE_SYSTEM" else None
                if c and c.use_disk_cache:
                    out.append(ob.name)
    return out


def main(report_path, *cameras):
    errors, warnings = [], []
    scene = bpy.context.scene
    missing = [os.path.basename(l.filepath) for l in bpy.data.libraries if not l.packed_file and not exists(l.filepath)]
    if missing:
        warnings.append(f"Linked file not found: {names(missing)}")
    project = Project()
    elsewhere = linked_caches(scene)
    make_local()

    lost = project.lost
    for im in bpy.data.images:
        if im.source in {"SEQUENCE", "MOVIE"}:
            if im.users:
                project.take(im.name, im, "filepath", sequence=im.source == "SEQUENCE")
        elif im.source in {"FILE", "TILED"} and im.users and not im.packed_files:
            try:
                im.pack()
            except RuntimeError:
                pass
            if not im.packed_files:
                lost.append(im.name)
    # Of a sequence of volumes Blender would pack one frame, and show it in all.
    many = [(v, v.filepath) for v in bpy.data.volumes if v.is_sequence]
    for v, _ in many:
        v.filepath = ""
    try:
        # Fonts, sounds and volumes.
        bpy.ops.file.pack_all()
    except RuntimeError:
        pass
    for v, path in many:
        v.filepath = path
    lost += [f.name for f in bpy.data.fonts if f.users and f.filepath != "<builtin>" and not f.packed_file]
    for v in bpy.data.volumes:
        if v.users and v.is_sequence:
            project.take(v.name, v, "filepath", sequence=True)
    for x in bpy.data.movieclips:
        if x.users:
            project.take(x.name, x, "filepath", sequence=x.source == "SEQUENCE")
    for x in bpy.data.cache_files:
        if x.users:
            project.take(x.name, x, "filepath", sequence=x.is_sequence)
    lost += [v.name for v in bpy.data.volumes if v.users and not v.is_sequence and not v.packed_file and v.filepath]
    unbaked = simulations(scene, project)

    if lost:
        warnings.append(f"File not found: {names(lost)}")
    if unbaked:
        warnings.append(f"Simulation not baked: {names(unbaked)}")
    if elsewhere:
        warnings.append(f"Simulation saved beside a linked file: {names(elsewhere)}")
    scripts = [t.name for t in bpy.data.texts if t.use_module]
    if scripts:
        warnings.append(f"Scripts do not run in the cloud: {names(scripts)}")
    if scene.frame_step != 1:
        warnings.append("Frame Step is ignored: every frame is rendered")

    # Asked for by name in the cloud, so the names must have survived make_local.
    gone = [n for n in cameras if n not in scene.objects or scene.objects[n].type != "CAMERA"]
    if gone:
        errors.append(f"The scene has no camera called {names(gone)}.")
    elif not cameras and not scene.camera:
        errors.append("The scene has no camera.")
    if scene.render.engine not in ENGINES:
        errors.append("The render engine is not supported. Use Cycles, EEVEE or Workbench.")

    if project.files:
        bpy.ops.file.make_paths_absolute()
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_mainfile(compress=True)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump({"errors": errors, "warnings": warnings, "files": [[a, b] for a, b in project.files.items()]}, f)


main(*sys.argv[sys.argv.index("--") + 1:])
