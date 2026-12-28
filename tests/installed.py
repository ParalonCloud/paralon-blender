import bpy
m = "bl_ext.user_default.paraloncloud"
assert m in bpy.context.preferences.addons and hasattr(bpy.types, "PARALON_PT_panel")
# The cameras ticked in the panel: of this scene, still there, forgotten with the file
import sys
ui, scene = sys.modules[m], bpy.context.scene
def camera(name):
    scene.collection.objects.link(bpy.data.objects.new(name, bpy.data.cameras.new(name)))
camera("side"); camera("Top")
assert ui.cameras(scene) == ["Camera", "side", "Top"] and ui.chosen(scene) == []
bpy.ops.paralon.camera(camera="Top"); assert ui.chosen(scene) == ["Top"]
bpy.ops.paralon.camera(camera="Top"); assert ui.chosen(scene) == []
bpy.ops.paralon.cameras(); assert len(ui.chosen(scene)) == 3
bpy.data.objects.remove(bpy.data.objects["side"]); assert ui.chosen(scene) == ["Camera", "Top"]
bpy.ops.paralon.cameras(); assert ui.chosen(scene) == []
bpy.ops.paralon.cameras(); bpy.ops.wm.read_factory_settings(use_empty=False)
if m in bpy.context.preferences.addons:
    assert ui.ticked == {}
else:
    bpy.ops.preferences.addon_enable(module=m)
bpy.ops.preferences.addon_disable(module=m)
assert not hasattr(bpy.types, "PARALON_PT_panel")
bpy.ops.preferences.addon_enable(module=m)
assert hasattr(bpy.types, "PARALON_PT_panel")
print("INSTALLED OK")
