"""Photo-only weighted line evidence. Geometry cues, never semantic ground truth."""
from time import perf_counter
import cv2
import numpy as np
from app.services.camera_geometry import detect_segments


def extract_constraints(rgb, polygon, occluders=()):
    start = perf_counter()
    h, w = rgb.shape[:2]
    segments = sorted(detect_segments(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)), key=lambda s: -s.length)[:320]
    floor = np.zeros((h, w), np.uint8)
    if len(polygon) >= 3:
        cv2.fillPoly(floor, [np.array([[p['x']*w, p['y']*h] for p in polygon], np.int32)], 1)
    distance = cv2.distanceTransform(floor, cv2.DIST_L2, 3)
    outside = cv2.distanceTransform(1-floor, cv2.DIST_L2, 3)
    objects = np.zeros((h,w),np.uint8)
    for poly in occluders:
        if len(poly)>=3: cv2.fillPoly(objects,[np.array([[p["x"]*w,p["y"]*h] for p in poly],np.int32)],1)
    objects=cv2.dilate(objects,np.ones((5,5),np.uint8))
    lines = []
    for s in segments:
        x, y = s.midpoint
        ix, iy = min(w-1,max(0,int(x))), min(h-1,max(0,int(y)))
        near = distance[iy,ix]+outside[iy,ix] < .018*max(w,h)
        texture = distance[iy,ix] > .025*max(w,h)
        vertical = s.angle_from_vertical_deg < 12 and not texture
        furniture = bool(objects[iy,ix])
        family = 'furniture' if furniture else 'vertical architecture' if vertical else 'texture/parquet' if texture else 'unknown'
        # Long straight edges above the floor might be furniture: no semantic claim.
        weight = .18 if furniture else .65 if vertical else .12 if texture else .85 if near else .35
        lines.append(dict(a=[s.x0/w,s.y0/h], b=[s.x1/w,s.y1/h], family=family,
                          weight=weight, boundary=bool(near), provenance='LSD + geometric position; semantic class uncertain'))
    # Weighted RANSAC: cap per-line influence and require spatially independent support.
    ids = [i for i,l in enumerate(lines) if l['family'] != 'vertical architecture']
    vps = []
    rng = np.random.default_rng(731)
    for axis in range(3):
        if len(ids)<4: break
        ss = [segments[i] for i in ids]
        mids = np.array([s.midpoint for s in ss]); dirs=np.array([s.direction for s in ss])
        weights=np.array([min(s.length,.15*w)*lines[i]['weight'] for s,i in zip(ss,ids)])
        best=None
        for _ in range(260):
            a,b=rng.choice(len(ss),2,replace=False)
            v=np.cross(ss[a].line,ss[b].line)
            if abs(v[2])<1e-7: continue
            xy=v[:2]/v[2]
            if abs(xy[0])>12*w or not -.5*h<xy[1]<.85*h: continue
            rays=xy-mids; norm=np.linalg.norm(rays,axis=1)
            err=np.abs(dirs[:,0]*rays[:,1]-dirs[:,1]*rays[:,0])/np.maximum(norm,1e-6)
            keep=err<np.sin(np.deg2rad(1.8))
            structural=keep & np.array([lines[i]['family'] not in ('texture/parquet','furniture') for i in ids])
            if structural.sum()<4: continue
            spread=np.linalg.norm(np.ptp(mids[structural],axis=0))/max(w,h)
            if spread<.16: continue
            value=float(weights[keep].sum())
            if best is None or value>best[0]: best=(value,keep,structural,spread,xy.copy())
        if best is None: break
        value,keep,structural,spread,xy=best
        mat=np.array([s.line for s,k in zip(ss,keep) if k])
        # Angular IRLS prevents an algebraic far-away intersection from winning.
        original=xy.copy()
        for _ in range(4):
            dist=np.linalg.norm(xy-mids[keep],axis=1)
            ww=weights[keep]/np.maximum(dist,10)**2
            _,_,vt=np.linalg.svd(mat*np.sqrt(ww[:,None]))
            v=vt[-1]
            if abs(v[2])<1e-7: break
            proposed=v[:2]/v[2]
            if abs(proposed[0])>12*w or not -.5*h<proposed[1]<.85*h: break
            xy=proposed
        rays=xy-mids; norm=np.linalg.norm(rays,axis=1)
        err=np.abs(dirs[:,0]*rays[:,1]-dirs[:,1]*rays[:,0])/np.maximum(norm,1e-6)
        keep=err<np.sin(np.deg2rad(1.8))
        structural=keep & np.array([lines[i]['family'] not in ('texture/parquet','furniture') for i in ids])
        if structural.sum()<4: break
        spread=np.linalg.norm(np.ptp(mids[structural],axis=0))/max(w,h)
        value=float(weights[keep].sum())
        selected=[i for i,k in zip(ids,keep) if k]
        reliable=int(structural.sum())>=4 and spread>=.16 and value>.22*w
        vps.append(dict(x=float(xy[0]/w),y=float(xy[1]/h),w=1,count=len(selected),structuralCount=int(structural.sum()),support=value/w,spread=float(spread),reliable=bool(reliable),inliers=selected))
        if axis<2 and reliable:
            for i in selected:
                if lines[i]['family']=='unknown': lines[i]['family']='horizontal room axis '+('A' if axis==0 else 'B')
        ids=[i for i,k in zip(ids,keep) if not k]
    vertical_ids=[i for i,l in enumerate(lines) if l['family']=='vertical architecture']
    vertical_vp=None
    if len(vertical_ids)>=4:
        mat=np.array([segments[i].line for i in vertical_ids])
        _,_,vt=np.linalg.svd(mat)
        v=vt[-1]; v=v/(np.linalg.norm(v[:2])+1e-12)
        vertical_vp={'homogeneous':[float(v[0]/w),float(v[1]/h),float(v[2])],'count':len(vertical_ids),'reliable':False,'reason':'vertical family only; needs angular consensus before focal inference'}
    references=[]
    # Geometric door-like rectangles are suggestions, never applied measurements.
    for a in vertical_ids:
        sa=segments[a]
        if abs(sa.y1-sa.y0)<.28*h: continue
        for b in vertical_ids:
            if b<=a: continue
            sb=segments[b]; width=abs(sa.midpoint[0]-sb.midpoint[0])
            if not .04*w<width<.24*w or abs(sb.y1-sb.y0)<.28*h: continue
            topa,topb=min(sa.y0,sa.y1),min(sb.y0,sb.y1)
            bottoma,bottomb=max(sa.y0,sa.y1),max(sb.y0,sb.y1)
            if abs(topa-topb)>.03*h or abs(bottoma-bottomb)>.04*h: continue
            x=int(np.clip((sa.midpoint[0]+sb.midpoint[0])/2,0,w-1)); y=int(np.clip((bottoma+bottomb)/2,0,h-1))
            if distance[y,x]+outside[y,x]>.04*max(w,h): continue
            references.append(dict(state='PLAUSIBLE_REFERENCE',kind='door-like vertical pair',provenance='geometric rectangle, object identity and dimensions unverified',pixelWidth=width,nominalWidthRangeM=[.7,1.1],applied=False))
            if len(references)>=4: break
        if len(references)>=4: break
    return dict(verticalVP=vertical_vp,version='photo-constraints@2',lines=lines,vanishingPoints=vps,
                counts={f:sum(l['family']==f for l in lines) for f in ['vertical architecture','horizontal room axis A','horizontal room axis B','texture/parquet','furniture','unknown']},
                semanticClassification=False,solveMs=(perf_counter()-start)*1000,
                scaleReferences=references,scaleState='ASSUMED_REFERENCE',scaleProvenance='camera height prior; no measured object dimensions')
