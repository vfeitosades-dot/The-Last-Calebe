#!/usr/bin/env python3
"""Bake the FBX mesh scale into the geometry and bind matrices, then calibrate animation transfer."""
import struct as S, zlib, math, sys, pathlib, hashlib
from array import array
root=pathlib.Path(sys.argv[1])
path=root/'assets/character.fbx'
data=path.read_bytes()
assert data[:21]==b'Kaydara FBX Binary  \x00'
assert S.unpack_from('<I',data,23)[0]==7400
def prop_at(p):
    t=chr(data[p]); a=p; p+=1
    if t in 'YCILFD': p+=dict(Y=2,C=1,I=4,L=8,F=4,D=8)[t]
    elif t in 'SR': p+=4+S.unpack_from('<I',data,p)[0]
    elif t in 'fdilbc': p+=12+S.unpack_from('<III',data,p)[2]
    else: raise ValueError(t)
    return data[a:p],p
def read(p):
    end,num,plen,nlen=S.unpack_from('<IIIB',data,p)
    if not end:return None,p+13
    name=data[p+13:p+13+nlen].decode();p+=13+nlen
    props=[]
    for _ in range(num):
        q,p=prop_at(p);props.append(q)
    children=[]
    while p<end:
        n,p=read(p)
        if n is None:break
        children.append(n)
    return [name,props,children],end
def child(n,name):return next(x for x in n[2] if x[0]==name)
def children(n,name):return [x for x in n[2] if x[0]==name]
def value(p):
    if p[:1] in (b'S',b'R'):return p[5:]
    return S.unpack('<'+{b'D':'d',b'F':'f',b'I':'i',b'L':'q'}[p[:1]],p[1:])[0]
def doubles(n):
    p=n[1][0]; assert p[:1]==b'd'
    count,enc,size=S.unpack_from('<III',p,1)
    a=array('d');a.frombytes(zlib.decompress(p[13:]) if enc else p[13:])
    assert len(a)==count
    if sys.byteorder!='little':a.byteswap()
    return a
def set_array(n,vals):
    a=array('d',vals)
    if sys.byteorder!='little':a.byteswap()
    raw=zlib.compress(a.tobytes(),5)
    n[1][0]=b'd'+S.pack('<III',len(a),1,len(raw))+raw
def set_xyz(n,v):n[1][4:7]=[b'D'+S.pack('<d',x) for x in v]
nodes=[];p=27
while True:
    n,p=read(p)
    if n is None:break
    nodes.append(n)
footer=p
obj=next(n for n in nodes if n[0]=='Objects')
geo=child(obj,'Geometry')
verts=child(geo,'Vertices')
v=doubles(verts)
height=max(v[1::3])-min(v[1::3])
assert 1.0<height<1.3, height
factor=170.0/height
ratio=factor/100.0
# The old model used a 100x mesh-node transform. Bake that into the
# vertices and match bone translations to the new 170cm mesh.
set_array(verts,(x*factor for x in v))
models=children(obj,'Model')
mesh=next(n for n in models if value(n[1][2])==b'Mesh')
for n in models:
    for q in children(child(n,'Properties70'),'P'):
        name=value(q[1][0])
        if n is mesh and name==b'Lcl Scaling':set_xyz(q,[1.0]*3)
        elif n is mesh and name==b'Lcl Rotation':set_xyz(q,[0.0]*3)
        elif n is not mesh and name==b'Lcl Translation':set_xyz(q,[value(x)*ratio for x in q[1][4:7]])
identity=[1.,0.,0.,0.,0.,1.,0.,0.,0.,0.,1.,0.,0.,0.,0.,1.]
def scale_matrix(n):
    a=doubles(n)
    for i in (12,13,14):a[i]*=ratio
    set_array(n,a)
clusters=[n for n in children(obj,'Deformer') if value(n[1][2])==b'Cluster']
for n in clusters:
    set_array(child(n,'Transform'),identity)
    scale_matrix(child(n,'TransformLink'))
mesh_id=value(mesh[1][0])
for pose in children(obj,'Pose'):
    for pn in children(pose,'PoseNode'):
        m=child(pn,'Matrix')
        if value(child(pn,'Node')[1][0])==mesh_id:set_array(m,identity)
        else:scale_matrix(m)
def write(f,n):
    name=n[0].encode();start=f.tell()
    f.write(S.pack('<IIIB',0,len(n[1]),sum(map(len,n[1])),len(name)))
    f.write(name)
    for p in n[1]:f.write(p)
    for c in n[2]:write(f,c)
    if n[2]:f.write(bytes(13))
    end=f.tell();f.seek(start);f.write(S.pack('<I',end));f.seek(end)
out=path.with_suffix('.tmp')
with out.open('wb') as f:
    f.write(data[:27])
    for n in nodes:write(f,n)
    f.write(bytes(13))
    pos=f.tell()
    f.write(data[footer:footer+16])
    old=data[footer+16:]
    at=old.index(S.pack('<I',7400))
    f.write(bytes(at+((footer-pos)%16)));f.write(old[at:])
out.replace(path)
print('SCALE_FIX_OK height=1.70m; mesh and bind transforms normalized; clusters='+str(len(clusters)))
# Replace absolute source orientations with motion relative to a common idle pose.
ret=root/'scripts/retarget.gd'
s=ret.read_text()
s=s.replace('var pose_from: Array[Quaternion] = []','var pose_from: Array[Quaternion] = []\nvar idle_reference: Dictionary = {}')
needle='var paths := {"idle":"idle", "walk":"walk", "run":"run", "jump":"jump", "run_jump":"run_jump"}'
assert needle in s
s=s.replace(needle,needle)
needle='status = "%d ossos | %d de 5 animações carregadas"'
i=s.index('\t'+needle)
s=s[:i]+'''\tif clips.has("idle"):
		var c: Dictionary = clips["idle"]
		var a: AnimationPlayer = c.ap
		var sk: Skeleton3D = c.s
		a.play(c.name)
		a.seek(0.0, true)
		a.advance(0.0)
		sk.force_update_all_bone_transforms()
		for j in sk.get_bone_count():
			idle_reference[canonical(sk.get_bone_name(j))] = (c.frame * sk.get_bone_global_pose(j).basis).orthonormalized()
'''+s[i:]
start=s.index('\t\tif by_target.has(i):')
end=s.index('\t\tglobals.append(parent_basis * local)',start)
s=s[:start]+'''\t\tvar bone_name := canonical(target.get_bone_name(i))
		var is_finger := bone_name.contains("hand") and not bone_name.ends_with("hand")
		if by_target.has(i) and idle_reference.has(bone_name) and not is_finger and not bone_name.ends_with("end"):
			var item: Array = by_target[i]
			var sb: Basis = (c.frame * s.get_bone_global_pose(item[1]).basis).orthonormalized()
			var baseline: Basis = idle_reference[bone_name]
			var delta_world: Basis = sb * baseline.inverse()
			var rest_world: Basis = (target_frame * target_rest[i].basis).orthonormalized()
			var gb: Basis = target_frame.inverse() * delta_world * rest_world
			var proposed: Basis = (parent_basis.inverse() * gb).orthonormalized()
			# Cap anomalous local rotation, preserving proportions and avoiding twists.
			var neutral := local.get_rotation_quaternion()
			var desired_q := proposed.get_rotation_quaternion()
			var angle := neutral.angle_to(desired_q)
			var limit := deg_to_rad(120.0 if bone_name.ends_with("leg") or bone_name.ends_with("arm") else 65.0)
			local = Basis(neutral.slerp(desired_q, minf(1.0, limit / maxf(angle, 0.0001))))
'''+s[end:]
start=s.index('\t# Horizontal root motion is discarded;')
s=s[:start]+'''\t\ttarget.set_bone_pose_scale(i, target.get_bone_rest(i).basis.get_scale())
	# The physics body owns translation. Do not copy foreign hip offsets/scales.
	target.force_update_all_bone_transforms()
'''
ret.write_text(s)
main=root/'scripts/main.gd';s=main.read_text()
s=s.replace('var model_scale := 1.0','var model_scale := 1.0\nvar measured_model_height := 0.0')
s=s.replace('model_scale = 1.70 / maxf(hi.y-lo.y,0.001)','measured_model_height = hi.y-lo.y\n\t\t\t\tprint("MODEL_RAW_HEIGHT_M: ", measured_model_height)\n\t\t\t\tmodel_scale = 1.70 / maxf(measured_model_height,0.001)')
s=s.replace('if rig == null or rig.target == null or rig.clips.size() != 5:','if rig == null or rig.target == null or rig.clips.size() != 5 or measured_model_height < 1.60 or measured_model_height > 1.80:')
s=s.replace('player.position = Vector3(0,0.04,0)','player.position = Vector3(0,0.02,0)')
s=s.replace('SURVIVAL  /  CHARACTER LAB','THE LAST CALEBE  /  CHARACTER LAB')
main.write_text(s)
print('POSE_FIX_OK: idle reference, original bone lengths/scales, safe joint rotation limits')
