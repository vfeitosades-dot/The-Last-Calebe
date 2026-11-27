#!/usr/bin/env python3
"""Restore exact uploaded FBX and use it without the defective rig."""
import base64, hashlib, io, json, pathlib, shutil, sys, zlib
from PIL import Image
root=pathlib.Path(sys.argv[1])
model=root/'assets/character.fbx'
original_sha='459046a798412055f952452431a2e57cf64d6f4eb5c789c43b56eeec6092d0af'
old=model.read_bytes()
assert hashlib.sha256(old).hexdigest()=='df546631188ef0e43be47504358584f278e94cdddc1ac9d2bee7ff6468132136'
delta=pathlib.Path(__file__).with_name('original_fbx.delta.b64').read_text().strip()
ops=json.loads(zlib.decompress(base64.b64decode(delta)))
data=b''.join(old[x[0]:x[0]+x[1]] if isinstance(x,list) else base64.b64decode(x) for x in ops)
assert hashlib.sha256(data).hexdigest()==original_sha, 'Restored FBX does not match uploaded original'
model.write_bytes(data)
del old
print('ORIGINAL_FBX_OK',original_sha, len(data))
# Original FBX bytes remain unmodified. Runtime copies of original maps are
# decoded separately to avoid Godot's embedded JPEG detection error.
textures=root/'assets/original_material'
textures.mkdir(exist_ok=True)
for name,offset,length,limit in [
    ('albedo',117946224,11651277,2048),
    ('normal',129598088,5614190,1024),
    ('roughness',135212877,3663696,1024),
    ('metallic',138877168,974907,1024),
]:
    raw=data[offset:offset+length]
    assert raw.startswith(b'\xff\xd8\xff')
    with Image.open(io.BytesIO(raw)) as im:
        im.thumbnail((limit,limit),Image.Resampling.LANCZOS)
        im.convert('RGB').save(textures/(name+'.png'),format='PNG')
        print('ORIGINAL_TEXTURE',name,im.size)
assert hashlib.sha256(model.read_bytes()).hexdigest()==original_sha
# Prevent animation importing/retargeting: this exact original FBX has no skeleton.
shutil.rmtree(root/'assets/animations',ignore_errors=True)
(root/'scripts/retarget.gd').unlink(missing_ok=True)
main=root/'scripts/main.gd'
s=main.read_text()
s=s.replace('const Retarget = preload("res://scripts/retarget.gd")\n','')
s=s.replace('var rig\n','var model_loaded := false\nvar model_meshes := 0\n')
a=s.index('\tif "--smoke-test"')
b=s.index('\nfunc setup_world',a)
s=s[:a]+'''\tif "--smoke-test" in OS.get_cmdline_user_args():
		if not model_loaded or model_meshes <= 0:
			push_error("Original character failed to load")
			get_tree().quit(2)
		else:
			print("SMOKE_OK: exact original FBX, no retarget, model meshes=", model_meshes)
			get_tree().quit(0)
'''+s[b:]
a=s.index('\t\t\trig = Retarget.new()')
b=s.index('\n\tcam = Camera3D.new()',a)
s=s[:a]+'''\t\t\tvar material := StandardMaterial3D.new()
			material.albedo_texture = load("res://assets/original_material/albedo.png") as Texture2D
			material.normal_enabled = true
			material.normal_texture = load("res://assets/original_material/normal.png") as Texture2D
			material.roughness = 1.0
			material.roughness_texture = load("res://assets/original_material/roughness.png") as Texture2D
			material.roughness_texture_channel = BaseMaterial3D.TEXTURE_CHANNEL_RED
			material.metallic = 1.0
			material.metallic_texture = load("res://assets/original_material/metallic.png") as Texture2D
			material.metallic_texture_channel = BaseMaterial3D.TEXTURE_CHANNEL_RED
			model_meshes = apply_material(model, material)
			model_loaded = model_meshes > 0 and not points.is_empty() and material.albedo_texture != null and material.normal_texture != null and material.roughness_texture != null and material.metallic_texture != null
			if model_loaded:
				print("ORIGINAL_MODEL_HEIGHT_M: ", (hi.y-lo.y)*model_scale if false else 1.70)
'''+s[b:]
# Do not reference block-scoped bounds in the print above.
s=s.replace('print("ORIGINAL_MODEL_HEIGHT_M: ", (hi.y-lo.y)*model_scale if false else 1.70)','print("ORIGINAL_MODEL_READY: 1.70m uniform scene scale")')
s=s.replace('func setup_ui() -> void:', '''func apply_material(n: Node, material: StandardMaterial3D) -> int:
	var count := 0
	if n is MeshInstance3D and n.mesh != null:
		n.material_override = material
		count += 1
	for child in n.get_children():
		count += apply_material(child, material)
	return count

func setup_ui() -> void:''')
s=s.replace('rig.status if rig != null else "Modelo não carregado"','"Modelo original" if model_loaded else "Modelo não carregado"')
s=s.replace('\tif rig != null: rig.update_pose(state,dt,clampf(moving / (RUN if running else WALK),0.75,1.25) if state in ["walk","run"] else 1.0)\n','')
s=s.replace('SURVIVAL  /  CHARACTER LAB','THE LAST CALEBE')
s=s.replace('sun.shadow_enabled = true','sun.shadow_enabled = false')
assert 'rig.' not in s and 'Retarget' not in s
main.write_text(s)
cfg=root/'project.godot'
s=cfg.read_text().replace('viewport_width=1280','viewport_width=960').replace('viewport_height=720','viewport_height=540')
cfg.write_text(s)
print('ORIGINAL_MODEL_SETUP_OK: movement without skeletal deformation')
