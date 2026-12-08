from pathlib import Path
import json, html
import numpy as np
import cv2
from PIL import Image, ImageDraw
R=Path('review/render-quality-v1')
old=json.loads((R/'current.json').read_text());new=json.loads((R/'new.json').read_text())
metrics=[];sections=[]
labels={'chambre':'Piece vide profonde','thin-legs':'Table / chaises','plant':'Chambre complexe importee','sofa':'Salon / tapis','petite-piece':'Petite piece / bureau'}
objects={'chambre':(.2,.83),'thin-legs':(.57,.88),'plant':(.6,.58),'sofa':(.5,.72),'petite-piece':(.45,.83)}
edges={'chambre':(.52,.63),'thin-legs':(.94,.61),'plant':(.9,.35),'sofa':(.17,.49),'petite-piece':(.8,.7)}
def read(p):return np.array(Image.open(p).convert('RGB'))
def gray(a):return cv2.cvtColor(a,cv2.COLOR_RGB2GRAY).astype(np.float32)
def ssim(a,b,mask):
 a,b=gray(a),gray(b);ma=cv2.GaussianBlur(a,(11,11),1.5);mb=cv2.GaussianBlur(b,(11,11),1.5)
 va=cv2.GaussianBlur(a*a,(11,11),1.5)-ma*ma;vb=cv2.GaussianBlur(b*b,(11,11),1.5)-mb*mb;cov=cv2.GaussianBlur(a*b,(11,11),1.5)-ma*mb
 s=(2*ma*mb+6.5025)*(2*cov+58.5225)/((ma*ma+mb*mb+6.5025)*(va+vb+58.5225))
 m=cv2.erode(mask.astype(np.uint8),np.ones((11,11),np.uint8))>0
 return float(s[m].mean()) if m.any() else None
def crop(im,x,y,size=192):
 w,h=im.size;x=max(0,min(w-size,int(x-size/2)));y=max(0,min(h-size,int(y-size/2)))
 return im.crop((x,y,x+size,y+size))
def panel(crops,names,scale=1):
 width=max(c.width for c in crops)*scale;out=Image.new('RGB',(width*len(crops),crops[0].height*scale+26),'#f4f1e9');d=ImageDraw.Draw(out)
 for i,(c,n) in enumerate(zip(crops,names)):
  out.paste(c.resize((c.width*scale,c.height*scale),Image.Resampling.NEAREST),(i*width,26));d.text((i*width+8,6),n,fill='#222222')
 return out
for a,b in zip(old,new):
 assert (a['scene'],a['product'])==(b['scene'],b['product'])
 assert a['geometry']==b['geometry'],'Camera changed'
 sid,pid=b['scene'],b['product'];p=R/sid/pid
 src=read(p/'new-source.png');cur=read(p/'current-frame.png');nxt=read(p/'new-frame.png');h,w=src.shape[:2]
 assert nxt.shape==src.shape
 cur=cv2.resize(cur,(w,h),interpolation=cv2.INTER_LINEAR)
 floor=np.array(Image.open(p/'new-floor.png').convert('L'));occ=np.array(Image.open(p/'new-occlusion.png').convert('L'));eff=np.array(Image.open(p/'new-effective.png').convert('L'))
 protected=floor==0;diff=np.abs(nxt.astype(float)-src);prevdiff=np.abs(cur.astype(float)-src)
 previousfloor=cv2.resize(np.array(Image.open(p/'current-floor.png').convert('L')),(w,h),interpolation=cv2.INTER_NEAREST)
 boundary=lambda m:cv2.morphologyEx((m>127).astype(np.uint8),cv2.MORPH_GRADIENT,np.ones((3,3),np.uint8))>0
 be,bn=boundary(previousfloor),boundary(floor);dt=cv2.distanceTransform((~be).astype(np.uint8),cv2.DIST_L2,3)
 row={'scene':sid,'product':pid,'oldRaster':a['render'],'newRaster':b['render'],'cameraIdentical':True,'outsideFloorPixels':int(protected.sum()),'outsideFloorMaxDiff':float(diff[protected].max()),'outsideFloorMAE':float(diff[protected].mean()),'outsideFloorSSIM':ssim(nxt,src,protected),'currentOutsideFloorMAE':float(prevdiff[protected].mean()),'currentOutsideFloorSSIM':ssim(cur,src,protected),'boundaryDisplacementMeanPx':float(dt[bn].mean()),'boundaryDisplacementP95Px':float(np.quantile(dt[bn],.95)),'fidelity':b['material']['fidelity'],'frequencyDiagnostics':[]}
 current=Image.fromarray(cur);after=Image.fromarray(nxt);original=Image.fromarray(src)
 original.save(p/'01-source.png');current.resize((800,round(h*800/w)),Image.Resampling.LANCZOS).save(p/'02-current-fit.png');after.resize((800,round(h*800/w)),Image.Resampling.LANCZOS).save(p/'03-new-fit.png')
 ys,xs=np.where(eff>225);rois=[]
 for quantile in [.9,.55,.1]:
  y=int(np.quantile(ys,quantile));xx=np.where(eff[y]>225)[0];x=int(np.median(xx)) if len(xx) else int(np.median(xs));rois.append((x,y))
 names=['Foreground','Middle ground','Background']
 for im,name in [(current,'current'),(after,'new')]:
  crops=[crop(im,x,y) for x,y in rois];panel(crops,names).save(p/('04-current-100.png' if name=='current' else '05-new-100.png'));panel([crop(im,x,y,128) for x,y in rois],names,2).save(p/('06-current-200.png' if name=='current' else '07-new-200.png'))
 for point,name in [(edges[sid],'08-floor-edge'),(objects[sid],'09-object-edge')]:
  x,y=point[0]*w,point[1]*h;panel([crop(current,x,y,128),crop(after,x,y,128)],['Current','New'],2).save(p/(name+'.png'))
 x,y=rois[-1];panel([crop(current,x,y,128),crop(after,x,y,128)],['Current background','New background'],2).save(p/'10-background-detail.png')
 # Raster views; live pinch and zoom behavior is covered by the separate browser test.
 after.save(p/'11-zoom-1x.png');crop(after,*rois[1],320).resize((640,640),Image.Resampling.NEAREST).save(p/'12-zoom-2x.png')
 for (x,y),name in zip(rois,names):
  vals=[]
  for im in [current,after]:
   g=gray(np.array(crop(im,x,y)));dx=cv2.Sobel(g,cv2.CV_32F,1,0);dy=cv2.Sobel(g,cv2.CV_32F,0,1);hp=g-cv2.GaussianBlur(g,(0,0),1.2)
   vals.append({'sobelEnergy':float(np.mean(dx*dx+dy*dy)),'localContrast':float(g.std()),'highFrequencyRMS':float(np.sqrt(np.mean(hp*hp)))})
  row['frequencyDiagnostics'].append({'region':name,'current':vals[0],'new':vals[1],'highFrequencyRatio':vals[1]['highFrequencyRMS']/max(vals[0]['highFrequencyRMS'],1e-9),'interpretation':'Energy is diagnostic, not sharpness ground truth; aliasing can increase energy.'})
 (p/'quality.json').write_text(json.dumps(row,indent=2),encoding='utf-8');metrics.append(row)
 url=f'{sid}/{pid}'
 sections.append(f'''<section><h2>{labels[sid]} / {pid} <small>{row['fidelity']}</small></h2><p>Current {a['render']['width']} x {a['render']['height']} - New {w} x {h}. Camera unchanged. Outside-floor SSIM {row['outsideFloorSSIM']:.6f}.</p><div class="compare"><img loading="lazy" src="{url}/02-current-fit.png"><div class="new"><img loading="lazy" src="{url}/03-new-fit.png"></div><input type="range" value="50" aria-label="Before after" oninput="this.previousElementSibling.style.clipPath='inset(0 '+(100-this.value)+'% 0 0)'"></div><p>Current right / New left - drag the slider.</p><details><summary>100%, 200%, edges and source</summary>{''.join(f'<figure><figcaption>{name}</figcaption><img loading="lazy" src="{url}/{name}.png"></figure>' for name in ['04-current-100','05-new-100','06-current-200','07-new-200','08-floor-edge','09-object-edge','10-background-detail'])}<a href="{url}/01-source.png">Original</a> - <a href="{url}/11-zoom-1x.png">Native raster 1x</a> - <a href="{url}/12-zoom-2x.png">Raster detail 2x (not UI screenshot)</a> - <a href="{url}/quality.json">Metrics</a></details></section>''')
(R/'metrics.json').write_text(json.dumps(metrics,indent=2),encoding='utf-8')
(R/'index.html').write_text('''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Render quality V1</title><style>body{margin:30px auto;padding:16px;max-width:1100px;background:#eeeae2;color:#24231e;font:16px/1.5 system-ui}section{padding:20px;background:white;border-radius:20px;margin:20px 0}img{display:block;max-width:100%;height:auto}small{font-size:13px}.compare{position:relative}.compare>img{width:100%}.compare .new{position:absolute;inset:0;clip-path:inset(0 50% 0 0)}.compare .new img{width:100%}.compare input{position:absolute;bottom:8px;width:95%;left:2%}summary{cursor:pointer;padding:12px;background:#eee}figure{margin:16px 0}</style><h1>Render quality V1</h1><b>RENDER_QUALITY_IMPROVED_PARTIAL</b><p>Five photos x three products. Private local review. Frozen placement for both variants. No source photo sent to an external service.</p><p>Two exact materials and one representative chevron: the chevron measures pattern quality only, not exact product fidelity. No matched Roomvo capture provided or verified locally, so no Roomvo quality score is claimed.</p><p>Baseline is resampled once with bilinear interpolation into native source coordinates for aligned crop comparison. New images are native. Native crops: one source pixel per output pixel. 200%: nearest-neighbor magnification, no sharpening. Higher frequency energy is not proof of correctness.</p><p>Zoom views 11/12 are raster inspection views, not simulated gesture screenshots. See zoom-export-tests.json for browser gesture/export checks.</p><a href="metrics.json">All metrics</a><p><a href="theme-dark-390.png">Dark mobile UI</a> - <a href="theme-dark-1440.png">Dark desktop UI</a></p>'''+''.join(sections),encoding='utf-8')
print(json.dumps({'frames':len(metrics),'cameraIdentical':all(m['cameraIdentical'] for m in metrics),'outsideFloorMaxDiff':max(m['outsideFloorMaxDiff'] for m in metrics),'outsideFloorSSIMMin':min(m['outsideFloorSSIM'] for m in metrics),'baselineSSIMMean':float(np.mean([m['currentOutsideFloorSSIM'] for m in metrics]))},indent=2))
