"""Topology-aware separation, skin weights and UV-preserving mesh optimization."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

def separate(v,tri):
    x,y,z=v.T;ax=np.abs(x)
    e=np.concatenate([tri[:,[0,1]],tri[:,[1,2]],tri[:,[2,0]]]);e.sort(axis=1)
    e=np.unique(e,axis=0);i,j=e.T
    d=np.linalg.norm(v[i]-v[j],axis=1).clip(1e-6)
    G=coo_matrix((np.r_[d,d],(np.r_[i,j],np.r_[j,i])),shape=(len(v),len(v))).tocsr()
    seedA=((y>.55)&(y<.72)&(ax>np.where(y<.63,.120,.122))&(z>-.045))|((y>.50)&(y<.55)&(ax>.142))
    seedB=(y<.48)|((y>.55)&(y<.72)&(ax<.095))|((y>.50)&(y<.56)&(ax<.095))|(z<-.075)|(y>.95)
    seedA|=(y>.77)&(y<.88)&(ax>.135)&(z>-.055)
    seedB|=(y>.73)&(y<.94)&(ax<.075)
    da=dijkstra(G,indices=np.flatnonzero(seedA),min_only=True)
    db=dijkstra(G,indices=np.flatnonzero(seedB),min_only=True)
    score=np.full(len(v),-1.0);finite=np.isfinite(da)&np.isfinite(db);score[finite]=db[finite]-da[finite]
    label=(score>0)&(y>.485)&(y<.93)&(z>-.072)
    cut=(y[tri].max(1)<.62)&label[tri].any(1)&(~label[tri]).any(1)
    assert 100<cut.sum()<3000,cut.sum()
    # The original scan welds the hands to the jeans. Remove those bridges.
    # Keep the removed triangle orientation for the replacement cap boundary.
    r=tri[cut]
    directed=np.concatenate([r[:,[0,1]],r[:,[1,2]],r[:,[2,0]]])
    keys=np.sort(directed,axis=1);_,inverse,count=np.unique(keys,axis=0,return_inverse=True,return_counts=True)
    boundary=directed[count[inverse]==1]
    assert np.all(label[boundary[:,0]]==label[boundary[:,1]])
    follow={int(a):int(b) for a,b in boundary}
    assert len(follow)==len(boundary) and len(set(follow.values()))==len(follow)
    loops=[]
    while follow:
        start=next(iter(follow));loop=[start];n=follow.pop(start)
        while n!=start:
            loop.append(n);n=follow.pop(n)
        assert len(loop)>=3
        loops.append(np.array(loop))
    t=np.clip((score+.025)/.05,0,1);soft=t*t*(3-2*t)
    arm=np.where(y<.65,label.astype(float),soft)
    arm*=np.clip((y-.485)/.014,0,1)*(1-np.clip((y-.925)/.03,0,1))
    arm[z<-.072]=0
    # No cross-weight on the repaired hand/jeans seams, even at fingertips.
    arm[y<.62]=label[y<.62]
    print('TOPOLOGY_REPAIR',int(cut.sum()),'bridging faces removed;',len(loops),'closed rims',flush=True)
    return arm.astype('f4'),label,cut,loops

def optimize(pos,norm,uv,joints,weights,indices,orig_ids,labels,loops,cut):
    idx=indices.reshape(-1,3)
    keep=idx[~cut].reshape(-1)
    first=np.full(int(orig_ids.max())+1,-1,dtype=np.int64)
    first[orig_ids]=np.arange(len(orig_ids))
    # Close the separated surfaces with local caps. Only hidden contact surfaces are new.
    pp=[pos];nn=[norm];tt=[uv];jj=[joints];ww=[weights];ii=[keep]
    group=[labels[orig_ids].astype(np.int32)]
    count=len(pos)
    for no,loop in enumerate(loops):
        ring=first[loop];assert (ring>=0).all()
        p=pos[ring];center=p.mean(0)
        n=np.cross(p-center,np.roll(p,-1,axis=0)-center).sum(0)
        n/=max(np.linalg.norm(n),1e-12)
        mid=ring[np.argmin(np.linalg.norm(p-center,axis=1))]
        pp.append(np.vstack([p,center]))
        nn.append(np.tile(n,(len(ring)+1,1)))
        # A small cap samples its own adjacent material, not the opposite garment.
        tt.append(np.vstack([uv[ring],uv[mid]]))
        jj.append(np.vstack([joints[ring],joints[mid]]))
        ww.append(np.vstack([weights[ring],weights[mid]]))
        k=np.arange(count,count+len(ring));ii.append(np.column_stack([k,np.roll(k,-1),np.full(len(k),count+len(ring))]).ravel())
        group.append(np.full(len(ring)+1,2+no,dtype=np.int32));count+=len(ring)+1
    p=np.concatenate(pp);n=np.concatenate(nn);t=np.concatenate(tt);j=np.concatenate(jj);w=np.concatenate(ww);f=np.concatenate(ii).reshape(-1,3);g=np.concatenate(group)
    # Quantize spatial and UV coordinates together so UV seams and detached limbs stay separate.
    # 6.7 mm cells at human scale, retaining small features via UV discontinuities.
    key=np.column_stack([np.floor(p/.0067).astype('i4'),np.floor(t*256).astype('i4'),g])
    _,iv=np.unique(key,axis=0,return_inverse=True)
    N=int(iv.max())+1;num=np.bincount(iv,minlength=N).astype('f4')
    def average(a):
        out=np.zeros((N,a.shape[1]),'f4');np.add.at(out,iv,a);return out/num[:,None]
    p=average(p);n=average(n);n/=np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1e-9);t=average(t)
    dense=np.zeros((N,22),'f4')
    for k in range(4):np.add.at(dense,(iv,j[:,k]),w[:,k])
    j=np.argsort(dense,axis=1)[:,-4:][:,::-1]
    w=np.take_along_axis(dense,j,axis=1);w/=w.sum(1,keepdims=True)
    f=iv[f];f=f[(f[:,0]!=f[:,1])&(f[:,1]!=f[:,2])&(f[:,0]!=f[:,2])]
    # Remove duplicate faces while preserving the original winding.
    _,u=np.unique(np.sort(f,axis=1),axis=0,return_index=True);f=f[np.sort(u)]
    assert len(f)<650000 and len(f)>100000
    assert np.isfinite(p).all() and np.max(np.abs(w.sum(1)-1))<1e-5
    print('OPTIMIZED_MESH',len(p),'vertices',len(f),'triangles',flush=True)
    return p,n,t,j,w,f.ravel()
