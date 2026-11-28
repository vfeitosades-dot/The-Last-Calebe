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
    """Keep every original surface face except the verified hand/jeans bridges.
    No voxel clustering, face deduplication, UV quantization or vertex averaging."""
    idx=indices.reshape(-1,3)
    keep=idx[~cut].copy()
    first=np.full(int(orig_ids.max())+1,-1,dtype=np.int64)
    first[orig_ids]=np.arange(len(orig_ids))
    pp=[pos];nn=[norm];tt=[uv];jj=[joints];ww=[weights];ii=[keep]
    # Audit geometric edge topology independently of UV splits.
    original=orig_ids[idx]
    repaired=[original[~cut]]
    count=len(pos);next_id=int(orig_ids.max())+1
    for loop in loops:
        ring=first[loop];assert (ring>=0).all()
        p=pos[ring];center=p.mean(0)
        n=np.cross(p-center,np.roll(p,-1,axis=0)-center).sum(0)
        n/=max(np.linalg.norm(n),1e-12)
        mid=ring[np.argmin(np.linalg.norm(p-center,axis=1))]
        pp.append(np.vstack([p,center]))
        nn.append(np.tile(n,(len(ring)+1,1)))
        tt.append(np.vstack([uv[ring],uv[mid]]))
        jj.append(np.vstack([joints[ring],joints[mid]]))
        ww.append(np.vstack([weights[ring],weights[mid]]))
        k=np.arange(count,count+len(ring))
        ii.append(np.column_stack([k,np.roll(k,-1),np.full(len(k),count+len(ring))]))
        repaired.append(np.column_stack([loop,np.roll(loop,-1),np.full(len(loop),next_id)]))
        count+=len(ring)+1;next_id+=1
    def open_edges(faces):
        stride=np.uint64(next_id+1)
        edges=[]
        for a,b in [(0,1),(1,2),(2,0)]:
            x=faces[:,a].astype(np.uint64);y=faces[:,b].astype(np.uint64)
            edges.append(np.minimum(x,y)*stride+np.maximum(x,y))
        keys,counts=np.unique(np.concatenate(edges),return_counts=True)
        return keys[counts==1]
    before=open_edges(original);after=open_edges(np.concatenate(repaired))
    added=np.setdiff1d(after,before,assume_unique=True)
    assert len(added)==0,('new open edges',len(added))
    p=np.concatenate(pp);n=np.concatenate(nn);t=np.concatenate(tt)
    j=np.concatenate(jj);w=np.concatenate(ww);faces=np.concatenate(ii)
    # Verify full-resolution original geometry and UVs are byte-for-byte unchanged.
    assert np.array_equal(p[:len(pos)],pos) and np.array_equal(t[:len(uv)],uv)
    assert np.array_equal(faces[:len(keep)],keep)
    assert len(faces)==len(idx)-int(cut.sum())+sum(map(len,loops))
    assert np.isfinite(p).all() and np.max(np.abs(w.sum(1)-1))<1e-5
    print('SURFACE_QA original_faces=',len(idx),'retained=',len(keep),
          'cap_faces=',sum(map(len,loops)),'original_open_edges=',len(before),
          'repaired_open_edges=',len(after),'new_open_edges=',len(added),flush=True)
    print('FULL_RES_MESH',len(p),'vertices',len(faces),'triangles',flush=True)
    return p,n,t,j,w,faces.ravel()
