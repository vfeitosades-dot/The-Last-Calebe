#!/usr/bin/env python3
"""Build a real skinned GLB from the exact original FBX, with Mixamo animation tracks."""
import json, struct as S, zlib, pathlib, zipfile, sys, hashlib, io, csv
import numpy as np
from scipy.spatial.transform import Rotation as R
from scipy.ndimage import gaussian_filter1d
from PIL import Image
from rig_geometry_v7 import separate, optimize
root=pathlib.Path(sys.argv[1]); pack=pathlib.Path(sys.argv[2]); out=root/'assets/rigged.glb'
assert hashlib.sha256(pack.read_bytes()).hexdigest()=='0121e7e8875e3a56fc15d5196af68285f37ddfaab92d2e3b8a6656e31d59cf3f'
def parsefb(b):
    version=S.unpack_from('<I',b,23)[0]; fmt='<QQQB' if version>=7500 else '<IIIB'; h=S.calcsize(fmt)
    def parse(p):
        end,n,l,k=S.unpack_from(fmt,b,p)
        if not end:return None,p+h
        name=b[p+h:p+h+k].decode();p+=h+k;props=[]
        for _ in range(n):
            t=chr(b[p]);p+=1
            if t in 'YCILFD':
                f=dict(Y='h',C='?',I='i',L='q',F='f',D='d')[t];props.append(S.unpack_from('<'+f,b,p)[0]);p+=S.calcsize('<'+f)
            elif t in 'SR':
                l=S.unpack_from('<I',b,p)[0];p+=4;props.append(b[p:p+l] if t=='S' else ('raw',p,l));p+=l
            elif t in 'fdilbc':
                n,e,l=S.unpack_from('<III',b,p);p+=12;props.append(('array',t,n,e,p,l));p+=l
            else:raise ValueError(t)
        children=[]
        while p<end:
            c,p=parse(p)
            if c is None:break
            children.append(c)
        return (name,props,children),end
    nodes=[];p=27
    while True:
        n,p=parse(p)
        if n is None:break
        nodes.append(n)
    return nodes
def child(n,k):return next(x for x in n[2] if x[0]==k)
def props(n):return {x[1][0].decode():x[1][4:] for x in child(n,'Properties70')[2]}
def nm(n):return n[1][1].split(b'\0')[0].decode().split(':')[-1]
def arr(b,n):
    _,t,count,e,p,l=n[1][0]
    a=np.frombuffer(zlib.decompress(b[p:p+l]) if e else b[p:p+l],dtype={'d':'<f8','i':'<i4','f':'<f4','l':'<i8'}[t]);assert len(a)==count
    return a
b=(root/'assets/character.fbx').read_bytes()
assert hashlib.sha256(b).hexdigest()=='459046a798412055f952452431a2e57cf64d6f4eb5c789c43b56eeec6092d0af'
geo=child(next(n for n in parsefb(b) if n[0]=='Objects'),'Geometry')
v=arr(b,child(geo,'Vertices')).reshape(-1,3).astype(np.float32)
raw=arr(b,child(geo,'PolygonVertexIndex')).copy();ends=np.flatnonzero(raw<0);starts=np.r_[0,ends[:-1]+1];lens=ends-starts+1;raw[ends]=-raw[ends]-1
assert max(lens)==3
corners=(starts[lens==3,None]+np.arange(3)).ravel(); pi=raw[corners]
uvnode=child(geo,'LayerElementUV'); uv=arr(b,child(uvnode,'UV')).reshape(-1,2).astype(np.float32);ui=arr(b,child(uvnode,'UVIndex'))[corners]
nn=child(geo,'LayerElementNormal'); normal=arr(b,child(nn,'Normals')).reshape(-1,3).astype(np.float32); ni=arr(b,child(nn,'NormalsIndex'))
assert len(ni)==len(v)
# Preserve every original surface triangle and every UV seam; discard 21 non-surface 2-point polygons.
keys=pi.astype(np.uint64)*np.uint64(len(uv))+ui
unique,idx=np.unique(keys,return_inverse=True)
vp=(unique//len(uv)).astype(np.int64); vt=(unique%len(uv)).astype(np.int64)
print('GEOMETRY',len(v),len(vp),len(idx)//3,flush=True)
scale=1.70/float(v[:,1].max()-v[:,1].min())
center=float((v[:,0].max()+v[:,0].min())/2)
floor=float(v[:,1].min())
def world(p):
    return (np.asarray(p,dtype=np.float32)-np.array([center,floor,0],np.float32))*scale
# Explicit anatomical joint positions measured from front and side projections of the actual mesh.
names=[]; parent=[]; point=[]
def joint(name,par,pos):
    names.append(name);parent.append(names.index(par) if par else -1);point.append(pos)
joint('Hips',None,(0,.605,.002))
joint('Spine','Hips',(0,.680,.002))
joint('Spine1','Spine',(0,.755,-.010))
joint('Spine2','Spine1',(0,.850,-.015))
joint('Neck','Spine2',(0,.947,.005))
joint('Head','Neck',(0,.995,.023))
for s,sign in [('Left',1),('Right',-1)]:
    joint(s+'Shoulder','Spine2',(sign*.047,.904,-.012))
    joint(s+'Arm',s+'Shoulder',(sign*.108,.895,-.004))
    joint(s+'ForeArm',s+'Arm',(sign*.133,.738,.003))
    joint(s+'Hand',s+'ForeArm',(sign*.143,.575,.024))
    joint(s+'UpLeg','Hips',(sign*.060,.587,.003))
    joint(s+'Leg',s+'UpLeg',(sign*.078,.356,.012))
    joint(s+'Foot',s+'Leg',(sign*.094,.074,-.006))
    joint(s+'ToeBase',s+'Foot',(sign*.100,.025,.085))
P=world(point); J=len(names); assert J==22
x,y,z=v.T; ax=np.abs(x);w=np.zeros((len(v),J),np.float32)
def smooth(a,b,x):
    t=np.clip((x-a)/(b-a),0,1);return t*t*(3-2*t)
def add(name,a):w[:,names.index(name)]+=a
# Geodesic segmentation on the original triangle graph, including fused hand repair.
arm,arm_labels,cut_faces,cap_loops=separate(v,pi.reshape(-1,3))
legs=(1-smooth(.540,.625,y))*(1-arm)
body=1-arm-legs
levels=[('Hips',.60,.66),('Spine',.68,.73),('Spine1',.76,.81),('Spine2',.91,.955),('Neck',.965,.99)]
rem=body.copy()
for name,a,c in levels:
    t=smooth(a,c,y);add(name,rem*(1-t));rem*=t
add('Head',rem)
for s,side in [('Left',smooth(-.003,.003,x)),('Right',1-smooth(-.003,.003,x))]:
    a=arm*side
    shoulder=smooth(.875,.935,y)*(1-smooth(.115,.145,ax))
    fore=1-smooth(.700,.778,y); hand=1-smooth(.550,.595,y)
    add(s+'Shoulder',a*shoulder); add(s+'Arm',a*(1-shoulder)*(1-fore))
    add(s+'ForeArm',a*(1-shoulder)*fore*(1-hand));add(s+'Hand',a*(1-shoulder)*fore*hand)
    l=legs*side
    shin=1-smooth(.315,.395,y); foot=1-smooth(.057,.113,y); toe=smooth(.045,.103,z)*(1-smooth(.026,.065,y))
    add(s+'UpLeg',l*(1-shin));add(s+'Leg',l*shin*(1-foot))
    add(s+'Foot',l*shin*foot*(1-toe));add(s+'ToeBase',l*shin*foot*toe)
# The backpack is a solid accessory, not a soft part of the spine.
back=(1-smooth(-.085,-.055,z))*smooth(.65,.70,y)*(1-smooth(.93,.97,y))
w*=1-back[:,None]
w[:,names.index('Spine2')]+=back
order=np.argsort(w,axis=1)[:,-4:][:,::-1];weights=np.take_along_axis(w,order,axis=1)
weights/=weights.sum(axis=1,keepdims=True)
assert np.isfinite(weights).all() and np.max(np.abs(weights.sum(1)-1))<1e-5
assert all(w[:,j].max()>.10 for j in range(J))
del w
# Read actual FBX pre-rotations, hierarchy and keyframes. No synthetic walk cycles.
def source(data,rest=False,feminine=False):
    ns=parsefb(data);objs=child(('root',[],ns),'Objects')[2];cs=[c[1] for c in child(('root',[],ns),'Connections')[2]]
    models={n[1][0]:n for n in objs if n[0]=='Model' and n[1][2]==b'LimbNode'}
    byid={n[1][0]:n for n in objs};byname={nm(n):k for k,n in models.items()}
    parents={c[1]:c[2] for c in cs if c[0]==b'OO' and c[1] in models and c[2] in models}
    curves={}
    for c in cs:
        if c[0]==b'OP' and c[1] in byid and c[2] in models and c[3] in (b'Lcl Rotation',b'Lcl Translation'):
            curves[c[1]]=(c[2],c[3].decode())
    tracks={}
    for c in cs:
        if c[0]==b'OP' and c[2] in curves and c[1] in byid and byid[c[1]][0]=='AnimationCurve':
            k,prop=curves[c[2]]; axis='XYZ'.index(c[3].decode()[-1]); n=byid[c[1]]
            t=arr(data,child(n,'KeyTime')).astype(np.float64)/46186158000.;val=arr(data,child(n,'KeyValueFloat')).astype(np.float64)
            tracks[k,prop,axis]=(t,val)
    if rest:
        tracks={};times=np.array([0.0])
    else:
        assert len(tracks)>50
        start=min(t[0] for t,val in tracks.values());end=max(t[-1] for t,val in tracks.values())
        times=np.linspace(start,end,max(2,round((end-start)*(60 if feminine else 30))+1))
    local={}; globalr={}; globalp={}
    def calc(k):
        if k in globalr:return
        p=props(models[k]); rot=np.tile(p.get('Lcl Rotation',[0,0,0]),(len(times),1)).astype(float)
        trans=np.tile(p.get('Lcl Translation',[0,0,0]),(len(times),1)).astype(float)
        for j in range(3):
            for prop,a in [('Lcl Rotation',rot),('Lcl Translation',trans)]:
                if (k,prop,j) in tracks:
                    t,val=tracks[k,prop,j]
                    if prop=='Lcl Rotation':val=np.rad2deg(np.unwrap(np.deg2rad(val)))
                    a[:,j]=np.interp(times,t,val)
        pre=R.from_euler('xyz',p.get('PreRotation',[0,0,0]),degrees=True).as_matrix()
        post=R.from_euler('xyz',p.get('PostRotation',[0,0,0]),degrees=True).as_matrix()
        sequence=['xyz','xzy','yzx','yxz','zxy','zyx'][int(p.get('RotationOrder',[0])[0])]
        seqidx=['xyz'.index(q) for q in sequence]
        rr=pre@R.from_euler(sequence,rot[:,seqidx],degrees=True).as_matrix()@post.T
        if k in parents:
            a=parents[k];calc(a);globalr[k]=globalr[a]@rr;globalp[k]=globalp[a]+np.einsum('tij,tj->ti',globalr[a],trans)
        else:globalr[k]=rr;globalp[k]=trans
    for k in byname.values():calc(k)
    aliases={'Spine1':'Chest','Spine2':'UpperChest'} if feminine else {}
    mapped=[byname[aliases.get(n,n)] for n in names]
    return times-times[0],np.stack([globalr[k] for k in mapped],axis=1),np.stack([globalp[k] for k in mapped],axis=1)
zipf=zipfile.ZipFile(pack)
_,rest_r,rest_p=source(zipf.read('Y Bot.fbx'),rest=True)
Srest=rest_r[0];SP=rest_p[0]
# Transfer absolute anatomical directions from the actual Mixamo T-pose.
# Each target rest basis is aligned to its own bone segment; this avoids using a posed
# idle as the bind reference and corrects the arms-down vs T-pose mismatch.
primary={'Hips':'Spine','Spine':'Spine1','Spine1':'Spine2','Spine2':'Neck','Neck':'Head'}
for side in ['Left','Right']:
    for a,c in [('Shoulder','Arm'),('Arm','ForeArm'),('ForeArm','Hand'),('UpLeg','Leg'),('Leg','Foot'),('Foot','ToeBase')]:
        primary[side+a]=side+c
B=np.empty_like(Srest);align=np.tile(np.eye(3),(J,1,1))
def unit(x):return x/max(np.linalg.norm(x),1e-12)
def align_one(a,b):
    a,b=unit(a),unit(b)
    return R.align_vectors(b[None],a[None])[0].as_matrix()
for j,name in enumerate(names):
    if name in primary:
        k=names.index(primary[name]);align[j]=align_one(SP[k]-SP[j],P[k]-P[j])
    elif parent[j]>=0:
        align[j]=align[parent[j]]
    B[j]=align[j]@Srest[j]
# A valid bind matrix stores the inverse of each target's global rest transform.
G=np.tile(np.eye(4),(J,1,1));G[:,:3,:3]=B;G[:,:3,3]=P
localrest=np.empty_like(G)
for j,p in enumerate(parent):localrest[j]=G[j] if p<0 else np.linalg.inv(G[p])@G[j]
# Build standard glTF 2.0 buffers, including normalized weights and inverse bind matrices.
doc={'asset':{'version':'2.0','generator':'Anatomical Humanoid Rig v8'},'scene':0,'scenes':[{'nodes':[0]}],'nodes':[{'name':'Character','children':[1,2]},{'name':'Body','mesh':0,'skin':0}],'meshes':[],'skins':[],'animations':[],'bufferViews':[],'accessors':[],'buffers':[{}]}
buf=bytearray()
def view(data,target=None):
    while len(buf)%4:buf.append(0)
    start=len(buf);buf.extend(data);d={'buffer':0,'byteOffset':start,'byteLength':len(data)}
    if target:d['target']=target
    doc['bufferViews'].append(d);return len(doc['bufferViews'])-1
def acc(a,typ,comp,target=None,bounds=False):
    a=np.ascontiguousarray(a);d={'bufferView':view(a.tobytes(),target),'componentType':comp,'count':len(a),'type':typ}
    if bounds:d.update(min=np.min(a,axis=0).reshape(-1).astype(float).tolist(),max=np.max(a,axis=0).reshape(-1).astype(float).tolist())
    doc['accessors'].append(d);return len(doc['accessors'])-1
for j in range(J):
    n={'name':names[j],'translation':localrest[j,:3,3].tolist(),'rotation':R.from_matrix(localrest[j,:3,:3]).as_quat().tolist()}
    kids=[k+2 for k,p in enumerate(parent) if p==j]
    if kids:n['children']=kids
    doc['nodes'].append(n)
doc['skins']=[{'name':'HumanoidSkin','joints':list(range(2,J+2)),'skeleton':2,'inverseBindMatrices':acc(np.linalg.inv(G).transpose(0,2,1).astype('<f4'),'MAT4',5126)}]
positions=world(v[vp]);norm=normal[ni[vp]];norm/=np.maximum(np.linalg.norm(norm,axis=1,keepdims=True),1e-9)
texcoords=uv[vt].copy();texcoords[:,1]=1-texcoords[:,1]
positions,norm,texcoords,joint_ids,skin_weights,idx=optimize(positions,norm,texcoords,order[vp],weights[vp],idx,vp,arm_labels,cap_loops,cut_faces)
# Geometry QA samples long enough edges to avoid dividing by sub-pixel lengths.
faces=idx.reshape(-1,3);ed=faces[::max(1,len(faces)//10000)][:,[0,1]]
ed=ed[np.linalg.norm(positions[ed[:,0]]-positions[ed[:,1]],axis=1)>.0025]
sample_ids,sample_idx=np.unique(ed,return_inverse=True);sample_idx=sample_idx.reshape(-1,2)
rest_len=np.linalg.norm(positions[ed[:,0]]-positions[ed[:,1]],axis=1)
attr={'POSITION':acc(positions.astype('<f4'),'VEC3',5126,34962,True),'NORMAL':acc(norm.astype('<f4'),'VEC3',5126,34962),'TEXCOORD_0':acc(texcoords.astype('<f4'),'VEC2',5126,34962),'JOINTS_0':acc(joint_ids.astype('u1'),'VEC4',5121,34962),'WEIGHTS_0':acc(skin_weights.astype('<f4'),'VEC4',5126,34962)}
doc['meshes']=[{'name':'OriginalCharacterMesh','primitives':[{'attributes':attr,'indices':acc(idx.astype('<u4'),'SCALAR',5125,34963),'material':0}]}]
# Use the repaired 4K color atlas and original normal/roughness/metallic maps.
td=root/'assets/original_material'
with Image.open(td/'roughness.png') as im:rough=im.convert('L').resize((1024,1024))
with Image.open(td/'metallic.png') as im:metal=im.convert('L').resize((1024,1024))
mr=Image.merge('RGB',(Image.new('L',(1024,1024),255),rough,metal));tmp=io.BytesIO();mr.save(tmp,format='PNG')
doc['images']=[{'bufferView':view((td/'albedo.png').read_bytes()),'mimeType':'image/png'},{'bufferView':view((td/'normal.png').read_bytes()),'mimeType':'image/png'},{'bufferView':view(tmp.getvalue()),'mimeType':'image/png'}]
doc['textures']=[{'source':i} for i in range(3)]
doc['materials']=[{'name':'OriginalCorrectedPBR','pbrMetallicRoughness':{'baseColorTexture':{'index':0},'metallicFactor':1,'roughnessFactor':1,'metallicRoughnessTexture':{'index':2}},'normalTexture':{'index':1,'scale':.75},'doubleSided':True}]
clips=['idle','walking','running','jump','left strafe walking','right strafe walking','left strafe','right strafe','left turn','right turn','left turn 90','right turn 90']
new_pack=pathlib.Path(sys.argv[3])
assert hashlib.sha256(new_pack.read_bytes()).hexdigest()=='09727580370a1924f8317ff2353731f70fe469b337eb7184a9f4775c85e1d3ae'
newzip=zipfile.ZipFile(new_pack)
catalog=list(csv.DictReader(io.StringIO(newzip.read('Catalogo.csv').decode('utf-8-sig'))))
assert len(catalog)==154 and len({row['nome'] for row in catalog})==154
paths={pathlib.PurePosixPath(p).stem:p for p in newzip.namelist() if p.lower().endswith('.fbx')}
assert len(paths)==154
_,Frest,Fpos=source(newzip.read(paths[catalog[0]['nome']]),rest=True,feminine=True)
Frest=Frest[0];Fpos=Fpos[0]
Ftarget=np.empty_like(B);Falign=np.tile(np.eye(3),(J,1,1))
for j,name in enumerate(names):
    if name in primary:
        k=names.index(primary[name])
        Falign[j]=align_one(P[k]-P[j],Fpos[k]-Fpos[j])
    elif parent[j]>=0:
        Falign[j]=Falign[parent[j]]
    Ftarget[j]=Falign[j]@B[j]
leg_ratio=(np.linalg.norm(P[names.index('LeftUpLeg')]-P[names.index('LeftLeg')])+np.linalg.norm(P[names.index('LeftLeg')]-P[names.index('LeftFoot')]))/(np.linalg.norm(Fpos[names.index('LeftUpLeg')]-Fpos[names.index('LeftLeg')])+np.linalg.norm(Fpos[names.index('LeftLeg')]-Fpos[names.index('LeftFoot')]))
jobs=[(clip,zipf.read(clip+'.fbx'),None) for clip in clips]
jobs.extend(('F_'+row['nome'],newzip.read(paths[row['nome']]),row) for row in catalog)
loop_map={}
for clip,data,row in jobs:
    t,src,sp=source(data,feminine=row is not None)
    if row is None:
        delta=src@Srest[None].transpose(0,1,3,2)
        yaw=np.unwrap(np.arctan2(delta[:,0,0,2],delta[:,0,2,2]))
        correction=R.from_euler('y',-yaw).as_matrix()
        g=correction[:,None]@src
    else:
        delta=src@Frest[None].transpose(0,1,3,2)
        # Preserve turn yaw for the manual preview; gameplay uses directional in-place clips.
        g=delta@Ftarget[None]
    lr=g.copy()
    for j,p in enumerate(parent):
        if p>=0:lr[:,j]=g[:,p].transpose(0,2,1)@g[:,j]
    # Floor calibration: use ankle, toe and heel proxies to prevent hovering and foot penetration.
    gp=np.zeros((len(t),J,3));gp[:,0]=P[0]
    for j,p in enumerate(parent):
        if p>=0:gp[:,j]=gp[:,p]+np.einsum('tij,j->ti',g[:,p],localrest[j,:3,3])
    soles=[]
    for side in ['Left','Right']:
        j=names.index(side+'Foot');k=names.index(side+'ToeBase')
        for a,rawpoint in [(j, (point[j][0],.006,-.040)),(k,(point[k][0],.003,.118))]:
            off=B[a].T@(world(rawpoint)-P[a]);soles.append((gp[:,a]+np.einsum('tij,j->ti',g[:,a],off))[:,1])
    lowest=np.min(soles,axis=0)
    trans=np.tile(P[0],(len(t),1));lift=np.clip(-gaussian_filter1d(lowest,1.0),-.16,.16)
    # The physics body alone provides airborne travel; no duplicate root jump.
    if clip=='jump':lift=np.clip(lift,-.10,.10)
    if row is not None:
        root_y=(sp[:,0,1]-Fpos[0,1])*leg_ratio
        # Preserve source posture height for sitting, kneeling and crouching.
        if row['nome'].startswith(('Sit','Stand_From','Kneel','Squat','Crouch','Drive_Seated')):
            lift=np.clip(root_y,-.70,.12)
        elif row['nome'].startswith('Jump'):
            lift=np.clip(lift,-.10,.10)
        else:
            lift=np.clip(lift,-.20,.20)
    trans[:,1]+=lift
    # Validate actual skinned vertices and surface stretch, not just bone matrices.
    gp[:,:,1]+=lift[:,None]
    for frame in sorted(set([0,len(t)//4,len(t)//2,3*len(t)//4,len(t)-1])):
        D=g[frame]@B.transpose(0,2,1);offset=gp[frame]-np.einsum('bij,bj->bi',D,P)
        js=joint_ids[sample_ids];ws=skin_weights[sample_ids];ps=positions[sample_ids]
        deformed=(np.einsum('nkij,nj->nki',D[js],ps)+offset[js])*ws[:,:,None]
        deformed=deformed.sum(1)
        ratio=np.linalg.norm(deformed[sample_idx[:,0]]-deformed[sample_idx[:,1]],axis=1)/rest_len
        assert np.isfinite(deformed).all() and np.max(np.abs(deformed))<3.0
        assert np.percentile(ratio,99)<4.0 and np.mean(ratio>4.0)<.015,(clip,frame,float(np.percentile(ratio,99)))
    print('DEFORMATION_QA',clip,'sampled skin edges passed',flush=True)
    # Loop only locomotion; blend the first and last samples gently for a continuous loop.
    loop=(row['loop']=='True') if row is not None else clip in ['idle','walking','running','left strafe walking','right strafe walking','left strafe','right strafe']
    loop_map[clip.replace(' ','_')]=loop
    timeidx=acc(t.astype('<f4'),'SCALAR',5126,bounds=True)
    animation={'name':clip.replace(' ','_'),'samplers':[],'channels':[]}
    def channel(node,path,values,typ):
        o=acc(values.astype('<f4'),typ,5126);k=len(animation['samplers']);animation['samplers'].append({'input':timeidx,'output':o,'interpolation':'LINEAR'});animation['channels'].append({'sampler':k,'target':{'node':node,'path':path}})
    for j in range(J):
        q=R.from_matrix(lr[:,j]).as_quat()
        for f in range(1,len(q)):
            if np.dot(q[f-1],q[f])<0:q[f]*=-1
        if loop:
            # Distribute loop closure over the last 15% rather than snap in one frame.
            endq=q[0] if np.dot(q[-1],q[0])>=0 else -q[0]
            n=max(2,min(8,len(q)//5))
            for k in range(n):
                blend=(k+1)/n; q[-n+k]=unit(q[-n+k]*(1-blend)+endq*blend)
        assert np.isfinite(q).all()
        channel(j+2,'rotation',q,'VEC4')
    if loop:
        n=max(2,min(8,len(trans)//5))
        for k in range(n):
            blend=(k+1)/n;trans[-n+k]=trans[-n+k]*(1-blend)+trans[0]*blend
    channel(2,'translation',trans,'VEC3')
    doc['animations'].append(animation);print('CLIP',clip,'frames',len(t),'seconds',round(float(t[-1]),2),flush=True)
doc['buffers'][0]['byteLength']=len(buf)
j=json.dumps(doc,separators=(',',':')).encode();j+=b' '*((-len(j))%4);buf.extend(b'\0'*((-len(buf))%4))
with out.open('wb') as f:
    f.write(S.pack('<4sII',b'glTF',2,12+8+len(j)+8+len(buf)));f.write(S.pack('<I4s',len(j),b'JSON'));f.write(j);f.write(S.pack('<I4s',len(buf),b'BIN\0'));f.write(buf)
print('RIG_OK',J,'bones',len(doc['animations']),'clips',len(positions),'vertices',out.stat().st_size,'bytes, height',float(positions[:,1].max()),flush=True)
assert abs(positions[:,1].max()-1.70)<.012 and len(doc['animations'])==166
(root/'assets/animation_loops.json').write_text(json.dumps(loop_map))
