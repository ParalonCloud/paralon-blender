"""A scene with one of each thing prepare.py has to pack or name."""
import os, sys
import bpy
d = sys.argv[sys.argv.index("--") + 1]
bpy.ops.wm.read_factory_settings(use_empty=False)
# a library with a material, linked
im = bpy.data.images.new("tex", 8, 8); im.filepath_raw = os.path.join(d, "tex.png"); im.file_format = "PNG"; im.save()
bpy.data.images.remove(im)
lib = bpy.data.meshes.new("libmesh"); ob = bpy.data.objects.new("LibOb", lib)
bpy.data.libraries.write(os.path.join(d, "lib.blend"), {ob})
bpy.data.objects.remove(ob); bpy.data.meshes.remove(lib)
with bpy.data.libraries.load(os.path.join(d, "lib.blend"), link=True) as (a, b):
    b.objects = ["LibOb"]
bpy.context.scene.collection.objects.link(b.objects[0])
def use(image):
    m = bpy.data.materials.new(image.name); m.use_nodes = True
    n = m.node_tree.nodes.new("ShaderNodeTexImage"); n.image = image; m.use_fake_user = True
use(bpy.data.images.load(os.path.join(d, "tex.png")))
if "bad" in sys.argv:
    gone = bpy.data.images.load(os.path.join(d, "tex.png"), check_existing=False); gone.name = "gone"
    use(gone); gone.filepath = os.path.join(d, "nothere.png")
    seq = bpy.data.images.load(os.path.join(d, "tex.png"), check_existing=False); seq.name = "seq"; seq.source = "SEQUENCE"; use(seq)
    bpy.data.objects["Cube"].modifiers.new("c", "CLOTH")
if "nocam" in sys.argv:
    bpy.data.objects.remove(bpy.data.objects["Camera"])
else:
    side = bpy.data.objects.new("Side", bpy.data.cameras.new("Side")); bpy.context.scene.collection.objects.link(side)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "scene.blend"))
