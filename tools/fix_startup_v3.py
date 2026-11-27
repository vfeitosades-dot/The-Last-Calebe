#!/usr/bin/env python3
"""Reduce GPU memory and normalize embedded FBX texture formats."""
import io, pathlib, struct, sys
from PIL import Image
root=pathlib.Path(sys.argv[1])
p=root/'assets/character.fbx'
data=p.read_bytes()
assert data.startswith(b'Kaydara FBX Binary')
assert struct.unpack_from('<I',data,23)[0]==7400

def parse(pos):
    end,count,plen,nlen=struct.unpack_from('<IIIB',data,pos)
    if not end:
        return None,pos+13
    name=data[pos+13:pos+13+nlen]
    pos+=13+nlen
    props=[]
    for _ in range(count):
        start=pos
        t=chr(data[pos]);pos+=1
        if t in 'YCILFD':
            pos+=dict(Y=2,C=1,I=4,L=8,F=4,D=8)[t]
        elif t in 'SR':
            pos+=4+struct.unpack_from('<I',data,pos)[0]
        elif t in 'fdilbc':
            pos+=12+struct.unpack_from('<III',data,pos)[2]
        else:
            raise ValueError(t)
        props.append(data[start:pos])
    children=[]
    while pos<end:
        node,pos=parse(pos)
        if node is None:break
        children.append(node)
    return [name,props,children],end

def write(f,node):
    name,props,children=node
    start=f.tell()
    f.write(struct.pack('<IIIB',0,len(props),sum(map(len,props)),len(name)))
    f.write(name)
    for prop in props:f.write(prop)
    for child in children:write(f,child)
    if children:f.write(bytes(13))
    end=f.tell()
    f.seek(start);f.write(struct.pack('<I',end));f.seek(end)

nodes=[];pos=27
while True:
    node,pos=parse(pos)
    if node is None:break
    nodes.append(node)
footer=pos
converted=0
def visit(node,video_name=b''):
    global converted
    name,props,children=node
    if name==b'Video':
        video_name=props[1][5:].lower()
    # Only the actual texture references are renamed; preserve other strings.
    if name in (b'Video',b'FileName',b'Filename',b'RelativeFilename'):
        for i,prop in enumerate(props):
            if prop[:1]==b'S' and b'.jpeg' in prop[5:].lower():
                value=prop[5:].replace(b'.jpeg',b'.png')
                props[i]=b'S'+struct.pack('<I',len(value))+value
    if name==b'Content' and video_name:
        for i,prop in enumerate(props):
            if prop[:1]!=b'R' or not prop[5:].startswith(b'\xff\xd8'):continue
            with Image.open(io.BytesIO(prop[5:])) as im:
                original=im.size
                limit=1024 if any(x in video_name for x in (b'normal',b'roughness',b'metallic')) else 2048
                im.thumbnail((limit,limit),Image.Resampling.LANCZOS)
                if im.mode not in ('L','RGB','RGBA'): im=im.convert('RGB')
                out=io.BytesIO();im.save(out,format='PNG',compress_level=4)
                raw=out.getvalue()
                assert raw.startswith(b'\x89PNG\r\n\x1a\n')
                props[i]=b'R'+struct.pack('<I',len(raw))+raw
                converted+=1
                print('TEXTURE_FIXED',video_name,original,'->',im.size)
    for ch in children:visit(ch,video_name)
for n in nodes:visit(n)
assert converted==4,converted
out=p.with_suffix('.tmp')
with out.open('wb') as f:
    f.write(data[:27])
    for node in nodes:write(f,node)
    f.write(bytes(13))
    newpos=f.tell()
    f.write(data[footer:footer+16])
    old=data[footer+16:]
    at=old.index(struct.pack('<I',7400))
    f.write(bytes(at+((footer-newpos)%16)))
    f.write(old[at:])
out.replace(p)
print('TEXTURES_OK',p.stat().st_size)
# Use OpenGL compatibility and modest startup settings.
cfg=root/'project.godot'
s=cfg.read_text()
s=s.replace('viewport_width=1280','viewport_width=960').replace('viewport_height=720','viewport_height=540')
s=s.replace('[rendering]\n','[rendering]\ntextures/vram_compression/import_s3tc_bptc=true\n')
cfg.write_text(s)
main=root/'scripts/main.gd'
s=main.read_text()
s=s.replace('sun.shadow_enabled = true','sun.shadow_enabled = false')
# Render a first frame before initializing large scene resources.
s=s.replace('func _ready() -> void:\n\tsetup_world()','func _ready() -> void:\n\tawait get_tree().process_frame\n\tsetup_world()')
# Guard input and physics callbacks while deferred initialization is incomplete.
s=s.replace('func _unhandled_input(event: InputEvent) -> void:\n','func _unhandled_input(event: InputEvent) -> void:\n\tif player == null or help == null: return\n')
main.write_text(s)
print('STARTUP_FIX_OK')
