import bpy
print("CHECK", "libs", len(bpy.data.libraries), "local", bpy.data.objects["LibOb"].library is None,
      "packed", [i.name for i in bpy.data.images if i.packed_files])
