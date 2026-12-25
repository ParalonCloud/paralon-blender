import bpy
m = "bl_ext.user_default.paraloncloud"
assert m in bpy.context.preferences.addons and hasattr(bpy.types, "PARALON_PT_panel")
bpy.ops.preferences.addon_disable(module=m)
assert not hasattr(bpy.types, "PARALON_PT_panel")
bpy.ops.preferences.addon_enable(module=m)
assert hasattr(bpy.types, "PARALON_PT_panel")
print("INSTALLED OK")
