#!/usr/bin/env python3
"""Repair bright seam artifacts in the original character's front jeans atlas only."""
import io, pathlib, struct, sys, zlib
import cv2
import numpy as np
from PIL import Image
root=pathlib.Path(sys.argv[1])
b=(root/'assets/character.fbx').read_bytes()
assert b.startswith(b'Kaydara FBX Binary') and struct.unpack_from('<I',b,23)[0]==7400

def parse(p):
    end,n,_,k=struct.unpack_from('<IIIB',b,p)
    if not end:return None,p+13
    name=b[p+13:p+13+k].decode();p+=13+k;props=[]
    for _ in range(n):
        t=chr(b[p]);p+=1
        if t in 'YCILFD':p+=dict(Y=2,C=1,I=4,L=8,F=4,D=8)[t];props.append(None)
        elif t in 'SR':
            l=struct.unpack_from('<I',b,p)[0];p+=4;props.append((p,l));p+=l
        elif t in 'fdilbc':
            n,e,l=struct.unpack_from('<III',b,p);p+=12;props.append((t,n,e,p,l));p+=l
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
def child(n,k):return next(x for x in n[2] if x[0]==k)
def array(n):
    t,count,enc,p,l=n[1][0]
    a=np.frombuffer(zlib.decompress(b[p:p+l]) if enc else b[p:p+l],dtype={'d':'<f8','i':'<i4'}[t]);assert len(a)==count
    return a
geo=child(next(n for n in nodes if n[0]=='Objects'),'Geometry')
v=array(child(geo,'Vertices')).reshape(-1,3)
raw=array(child(geo,'PolygonVertexIndex')).copy();ends=np.flatnonzero(raw<0);starts=np.r_[0,ends[:-1]+1];lens=ends-starts+1;raw[ends]=-raw[ends]-1
starts=starts[lens==3];corners=starts[:,None]+np.arange(3);idx=raw[corners]
# The original character is Y-up, with its front toward +Z. Exclude hands, shirt and boots.
centers=v[idx].mean(axis=1)
sel=(centers[:,1]>.080)&(centers[:,1]<.610)&(np.abs(centers[:,0])<.125)&(centers[:,2]>-.045)
uvnode=child(geo,'LayerElementUV');uv=array(child(uvnode,'UV')).reshape(-1,2);uvix=array(child(uvnode,'UVIndex'))
N=4096
tri=uv[uvix[corners[sel]]];tri[:,:,1]=1-tri[:,:,1];tri=np.clip(np.rint(tri*(N-1)),0,N-1).astype(np.int32)
area=np.zeros((N,N),np.uint8)
for i in range(0,len(tri),20000):cv2.fillPoly(area,list(tri[i:i+20000]),255)
area=cv2.dilate(area,np.ones((9,9),np.uint8))
# Work from original 8K atlas rather than upscaling the previous 2K texture.
with Image.open(io.BytesIO(b[117946224:117946224+11651277])) as src:
    rgb=np.array(src.convert('RGB').resize((N,N),Image.Resampling.LANCZOS))
lo=rgb.min(axis=2);hi=rgb.max(axis=2)
strong=((lo>=150)&((hi-lo)<=65)&(area>0)).astype(np.uint8)*255
near=cv2.dilate(strong,np.ones((5,5),np.uint8))
weak=((lo>=90)&((hi-lo)<=75)&(near>0)&(area>0)).astype(np.uint8)*255
mask=cv2.dilate(cv2.bitwise_or(strong,weak),np.ones((3,3),np.uint8))
mask=cv2.bitwise_and(mask,area)
assert 1000<cv2.countNonZero(mask)<N*N*.12, cv2.countNonZero(mask)
fixed=cv2.inpaint(rgb,mask,4,cv2.INPAINT_TELEA)
out=root/'assets/original_material/albedo.png';out.parent.mkdir(parents=True,exist_ok=True)
Image.fromarray(fixed).save(out,compress_level=4)
print('PANTS_TEXTURE_FIXED: repaired pixels=',cv2.countNonZero(mask),'resolution=',N, 'original mesh untouched')
