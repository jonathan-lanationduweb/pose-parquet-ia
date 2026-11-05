"""Build review artifacts, source-resolution crops and an honest pending rubric."""
import html
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "review/visualizer-v2-benchmark"
DATA = Path(__file__).parent / "data"


def build():
    manifest = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
    sections, rubric = [], []
    for scene in manifest["scenes"]:
        sid = scene["id"]
        source = cv2.imread(str(ROOT / scene["photo"].lstrip("/")))
        browser_source = cv2.imread(str(OUT / sid / "source-browser.png"))
        if browser_source is None:
            browser_source = source
        h, w = source.shape[:2]
        dest = OUT / sid
        cv2.imwrite(str(dest / "original.png"), source)
        floor = cv2.imread(str(DATA / scene["floorMask"]), 0)
        occ = cv2.imread(str(DATA / scene["occluderMask"]), 0)
        visible = (floor > 127) & (occ < 127)
        # Positions are source coordinates, emitted beside crops. Boundary and
        # contact use mask-derived anchors; all engines use identical rectangles.
        eroded = cv2.erode(floor, np.ones((3, 3), np.uint8))
        edge = (floor > 127) & (eroded < 127)
        contacts = visible & (cv2.dilate(occ, np.ones((7, 7), np.uint8)) > 127)
        def anchor(mask, target):
            ys, xs = np.where(mask)
            if not len(xs):
                return [int(w*target[0]), int(h*target[1])], False
            distance = ((xs/w-target[0])**2 + (ys/h-target[1])**2)
            i = int(distance.argmin())
            return [int(xs[i]), int(ys[i])], True
        specs = {}
        for name, mask, target in [("foreground",visible,(.5,.94)),("middle-ground",visible,(.5,.78)),("background",visible,(.5,.60)),("wall-floor-edge",edge,(.3,.65)),("object-contact",contacts,(.55,.78)),("texture-detail",visible,(.65,.9))]:
            (x,y),found=anchor(mask,target)
            side=min(220,w,h)
            x=max(0,min(w-side,x-side//2));y=max(0,min(h-side,y-side//2))
            specs[name]={"rect":[x,y,side,side],"maskAnchorFound":found}
        (dest / "crop-regions.json").write_text(json.dumps(specs,indent=2))
        for product in manifest["products"]:
            pid=product["id"]
            for variant in ["current","new"]:
                image=cv2.imread(str(dest/f"{variant}-{pid}.png"))
                assert image.shape==source.shape
                for name,spec in specs.items():
                    x,y,cw,ch=spec["rect"];crop=image[y:y+ch,x:x+cw]
                    cv2.imwrite(str(dest/f"{variant}-{pid}-{name}-100.png"),crop)
                    cv2.imwrite(str(dest/f"{variant}-{pid}-{name}-200.png"),cv2.resize(crop,None,fx=2,fy=2,interpolation=cv2.INTER_NEAREST))
            # Exact preservation under the frozen conservative support.
            new=cv2.imread(str(dest/f"new-{pid}.png"))
            protected=(floor==0)|(occ==255)
            delta=int(np.max(np.abs(new.astype(np.int16)-browser_source.astype(np.int16))[protected]))
            row={"scene":sid,"product":pid,"protectedSourceMaxDelta":delta,"humanReviewPending":True,
                 "CURRENT":{f"S{i}":{"score":None,"status":"VISUAL_REVIEW_PENDING"} for i in range(1,9)},
                 "NEW":{f"S{i}":{"score":None,"status":"VISUAL_REVIEW_PENDING"} for i in range(1,9)}}
            rubric.append(row)
            crops="".join(f'<h4>{name} · 100 % / 200 %</h4><div class="pair"><a href="{sid}/current-{pid}-{name}-200.png"><img loading="lazy" src="{sid}/current-{pid}-{name}-100.png"></a><a href="{sid}/new-{pid}-{name}-200.png"><img loading="lazy" src="{sid}/new-{pid}-{name}-100.png"></a></div>' for name in specs)
            sections.append(f'<section><h2>{html.escape(scene["label"])} · {pid}</h2><p>Même photo, même texture source, orientation 0°, échelle 100 %, perspective héritée figée.</p><div class="pair"><figure><figcaption>CURRENT</figcaption><a href="{sid}/current-{pid}.png"><img loading="lazy" src="{sid}/current-{pid}.png"></a></figure><figure><figcaption>VISUALIZER V2</figcaption><a href="{sid}/new-{pid}.png"><img loading="lazy" src="{sid}/new-{pid}.png"></a></figure></div><details><summary>Original, grille et six détails</summary><div class="pair"><img loading="lazy" src="{sid}/original.png"><img loading="lazy" src="{sid}/grid-{pid}.png"></div>{crops}</details><div class="scores" data-scene="{sid}" data-product="{pid}"></div></section>')
    (OUT / "rubric.json").write_text(json.dumps(rubric,indent=2))
    for product in manifest["products"]:
        pid=product["id"]
        sheet=np.full((5*390,1000,3),245,np.uint8)
        for row,scene in enumerate(manifest["scenes"]):
            for col,variant in enumerate(["current","new"]):
                image=cv2.imread(str(OUT/scene["id"]/f"{variant}-{pid}.png"))
                scale=min(500/image.shape[1],355/image.shape[0])
                thumb=cv2.resize(image,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
                x=col*500+(500-thumb.shape[1])//2;y=row*390+30
                sheet[y:y+thumb.shape[0],x:x+thumb.shape[1]]=thumb
                cv2.putText(sheet,f'{scene["id"]} / {variant}',(col*500+10,row*390+21),cv2.FONT_HERSHEY_SIMPLEX,.52,(30,50,35),1,cv2.LINE_AA)
        cv2.imwrite(str(OUT/f"contact-sheet-{pid}.jpg"),sheet)
        ablation=np.full((300,4*240,3),245,np.uint8)
        spec=json.loads((OUT/"bureau-vide/crop-regions.json").read_text())["background"]["rect"]
        x,y,cw,ch=spec
        for col,level in enumerate([1,4,8,"max"]):
            image=cv2.imread(str(OUT/"bureau-vide"/f"anisotropy-{pid}-{level}.png"))
            crop=image[y:y+ch,x:x+cw]
            ablation[40:260,col*240+10:col*240+230]=cv2.resize(crop,(220,220))
            cv2.putText(ablation,'max' if level=='max' else str(level)+'x',(col*240+12,25),cv2.FONT_HERSHEY_SIMPLEX,.6,(30,50,35),1,cv2.LINE_AA)
        cv2.imwrite(str(OUT/f"anisotropy-comparison-{pid}.png"),ablation)
    page='''<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Visualizer V2 · benchmark</title><style>body{font:14px/1.5 system-ui;background:#f3f2ed;color:#27352e;max-width:1600px;padding:24px;margin:auto}section{background:white;padding:20px;margin:24px 0;border-radius:12px}.pair{display:grid;grid-template-columns:1fr 1fr;gap:14px}figure{margin:0}img{width:100%;display:block}figcaption{font-weight:700;padding:10px}details{margin-top:16px}.scores{display:flex;flex-wrap:wrap;gap:10px}label{font-size:11px;padding:7px;background:#f0f3eb}select{display:block;max-width:100%;padding:5px}button,a{color:inherit}button{padding:12px;cursor:pointer}pre{white-space:pre-wrap}.note{background:#e4eadc;padding:16px}@media(max-width:600px){body{padding:10px}section{padding:10px}.pair{gap:5px}}</style><h1>Un petit moteur neuf, à juger visuellement.</h1><p>5 scènes × 3 produits. Les images s’ouvrent à leur résolution source. Cliquer un détail ouvre le crop 200 % (pixels doublés sans filtre). Aucune accentuation.</p><p class="note">Cette page ne déclare pas V2 meilleur automatiquement. S1 perspective · S2 échelle · S3 limites · S4 occlusions · S5 lumière · S6 finition · S7 matière · S8 transitions. Les notes restent vides jusqu’à la revue humaine. CURRENT utilise son éclairage actuel ; V2 utilise un transfert linéaire basse fréquence. Cette différence est une variable du moteur, pas une amélioration manuelle d’un seul côté.</p><p><a href="../../tools/visualizer-v2.html">Ouvrir le prototype</a> · <a href="tests.json">Tests et temps mesurés</a> · <a href="REPORT.md">Rapport d’architecture</a></p><button id="save">Exporter ma revue S1–S8</button>'''+''.join(sections)+'''<script>const key='visualizer-v2-human-review',saved=JSON.parse(localStorage.getItem(key)||'{}');document.querySelectorAll('.scores').forEach(el=>{for(const engine of ['CURRENT','NEW'])for(let i=1;i<=8;i++){const id=el.dataset.scene+'/'+el.dataset.product+'/'+engine+'/S'+i,label=document.createElement('label'),select=document.createElement('select');label.textContent=engine+' S'+i;select.innerHTML='<option value="">À évaluer</option><option>N/E</option>'+[1,2,3,4,5].map(n=>'<option>'+n+'</option>').join('');select.value=saved[id]||'';select.onchange=()=>{saved[id]=select.value;localStorage.setItem(key,JSON.stringify(saved))};label.append(select);el.append(label)}});document.getElementById('save').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(saved,null,2)],{type:'application/json'}));a.download='visualizer-v2-human-review.json';a.click()};</script></html>'''
    links='<p><a href="visual-assessment.json">Évaluation visuelle provisoire de l’agent</a> · Anisotropie : '+ ' · '.join(f'<a href="anisotropy-comparison-{p["id"]}.png">{p["id"]}</a>' for p in manifest['products'])+'</p>'
    page=page.replace('<button id="save">',links+'<button id="save">')
    (OUT/"index.html").write_text(page,encoding="utf-8")
    print("15 comparison pairs; 360 crops; review rubric generated")


if __name__=="__main__":
    build()
