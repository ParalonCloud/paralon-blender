"""A scene with a simulation on the disk, an image sequence, an Alembic file and a
linked file whose material is only used there: sent as one ZIP."""
import os, sys, tempfile, time, zipfile
import bpy
sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
from paraloncloud_t import work

home = os.path.join(tempfile.mkdtemp(), "my film")
os.makedirs(home + "/plates")
s = bpy.context.scene


def png(path):
    im = bpy.data.images.new("made", 4, 4); im.filepath_raw, im.file_format = path, "PNG"; im.save(); bpy.data.images.remove(im)


def textured(name, image):
    m = bpy.data.materials.new(name); m.use_nodes = True
    n = m.node_tree.nodes.new("ShaderNodeTexImage"); n.image = image
    return m


# The linked file: an object, its mesh, its material and its picture have one name.
png(home + "/chair.png")
me = bpy.data.meshes.new("chair"); me.materials.append(textured("chair", bpy.data.images.load(home + "/chair.png")))
ob = bpy.data.objects.new("chair", me)
bpy.data.libraries.write(home + "/chair.blend", {ob})
bpy.data.objects.remove(ob); bpy.data.meshes.remove(me); bpy.data.materials.remove(bpy.data.materials["chair"]); bpy.data.images.remove(bpy.data.images["chair.png"])
with bpy.data.libraries.load(home + "/chair.blend", link=True) as (a, b):
    b.objects = ["chair"]
s.collection.objects.link(b.objects[0])

for f in (1, 2, 3):
    png(f"{home}/plates/fire_{f:04d}.png")
png(home + "/plates/other_0001.png")
seq = bpy.data.images.load(home + "/plates/fire_0001.png"); seq.source = "SEQUENCE"
bpy.data.objects["Cube"].data.materials[0] = textured("fire", seq)
cube = bpy.data.objects["Cube"]
for f in (1, 2):
    cube.location.x = f
    cube.keyframe_insert("location", frame=f)
bpy.ops.wm.alembic_export(filepath=home + "/moving.abc", start=1, end=2, selected=False)
cube.animation_data_clear()
bpy.ops.wm.alembic_import(filepath=home + "/moving.abc", as_background_job=False)

s.frame_end = 3
scene = home + "/shot 1.blend"
bpy.ops.wm.save_as_mainfile(filepath=scene)
cloth = bpy.data.objects["Cube"].modifiers.new("c", "CLOTH")
cloth.point_cache.frame_end = 3
cloth.point_cache.use_disk_cache = True
with bpy.context.temp_override(scene=s, point_cache=cloth.point_cache, object=bpy.data.objects["Cube"], active_object=bpy.data.objects["Cube"]):
    bpy.ops.ptcache.bake(bake=True)
bpy.ops.wm.save_mainfile()


def pack():
    """What the button does, up to the upload."""
    got = []
    copy = os.path.join(work.scratch(), "scene.blend")
    bpy.ops.wm.save_as_mainfile(filepath=copy, copy=True, check_existing=False)
    work._upload = lambda p: got.append(zipfile.ZipFile(work._project(p)))
    assert work.render(bpy.app.binary_path, bpy.app.version[:2], copy, "shot 1", home, {"frame": 1}, bpy.data.filepath)
    while work.busy:
        time.sleep(0.05)
    assert not work.error, work.error
    return got[0] if got else None


z = pack()
assert z and not work.pending, work.pending
names = z.namelist()
assert z.testzip() is None and names[0] == "shot 1.blend", names
assert any(n.startswith("blendcache_shot 1/") and n.endswith(".bphys") for n in names), names
assert sorted(os.path.basename(n) for n in names if "/plates/" in n) == [f"fire_{f:04d}.png" for f in (1, 2, 3)], names
assert any(n.startswith("files/") and n.endswith("/my film/moving.abc") for n in names), names
d = tempfile.mkdtemp(); z.extract("shot 1.blend", d)
bpy.ops.wm.open_mainfile(filepath=d + "/shot 1.blend")
assert not [x for x in (*bpy.data.materials, *bpy.data.meshes, *bpy.data.images) if x.library], "something is still linked"
assert bpy.data.images["chair.png"].packed_files

# Its simulation gone, the person is asked before anything is sent.
bpy.ops.wm.open_mainfile(filepath=scene)
for n in os.listdir(home + "/blendcache_shot 1"):
    os.remove(home + "/blendcache_shot 1/" + n)
assert pack() is None and any("File not found" in w and "Cube" in w for w in work.pending["warnings"]), work.pending
print("PROJECT OK")
