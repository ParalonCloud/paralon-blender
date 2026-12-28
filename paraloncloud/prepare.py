# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs in a second Blender, in the background, on a copy of the scene:

    blender -b --factory-startup --disable-autoexec copy.blend -P prepare.py -- report.json [camera ...]

Puts what the scene uses into the file and writes down what cannot go in. The
scene that is open in front of the person is never touched."""
import json
import os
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
    for overrides in (True, False):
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


def simulations(scene):
    unbaked, on_disk = [], []

    def cache(owner, c):
        if c.use_disk_cache or c.use_external:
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
            elif m.type == "FLUID" and m.fluid_type == "DOMAIN":
                on_disk.append(ob.name)
            elif m.type == "NODES":
                for b in getattr(m, "bakes", []):
                    target = b.bake_target if b.bake_target != "INHERIT" else m.bake_target
                    if target == "DISK":
                        on_disk.append(ob.name)
    return unbaked, on_disk


def main(report_path, *cameras):
    errors, warnings = [], []
    scene = bpy.context.scene
    missing = [os.path.basename(l.filepath) for l in bpy.data.libraries if not l.packed_file and not exists(l.filepath)]
    if missing:
        warnings.append(f"Linked file not found: {names(missing)}")
    make_local()

    lost, moving = [], []
    for im in bpy.data.images:
        if im.source in {"SEQUENCE", "MOVIE"}:
            if im.users:
                moving.append(im.name)
        elif im.source in {"FILE", "TILED"} and im.users and not im.packed_files:
            try:
                im.pack()
            except RuntimeError:
                pass
            if not im.packed_files:
                lost.append(im.name)
    try:
        # Fonts, sounds and volumes.
        bpy.ops.file.pack_all()
    except RuntimeError:
        pass
    lost += [f.name for f in bpy.data.fonts if f.users and f.filepath != "<builtin>" and not f.packed_file]
    moving += [v.name for v in bpy.data.volumes if v.users and v.is_sequence]
    lost += [v.name for v in bpy.data.volumes if v.users and not v.is_sequence and not v.packed_file and v.filepath]
    outside = [c.name for c in bpy.data.cache_files if c.users]

    if lost:
        warnings.append(f"File not found: {names(lost)}")
    if moving:
        warnings.append(f"Image sequences and videos are not sent: {names(moving)}")
    if outside:
        warnings.append(f"Alembic and USD files are not sent: {names(outside)}")
    unbaked, on_disk = simulations(scene)
    if unbaked:
        warnings.append(f"Simulation not baked: {names(unbaked)}")
    if on_disk:
        warnings.append(f"Simulation saved outside the file: {names(on_disk)}")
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

    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_mainfile(compress=True)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump({"errors": errors, "warnings": warnings}, f)


main(*sys.argv[sys.argv.index("--") + 1:])
