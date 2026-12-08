/** Assisted photo calibration. Only source coordinates enter the camera solver. */
import {manualPlacement} from '../scene/auto-calibration.js';
import {placementGuides} from '../scene/placement-state.js';
import {buildDiagnosticLayers} from './diagnostic-layers.js';
const clamp=(x,a=.04,b=.96)=>Math.max(a,Math.min(b,x));
export function installPlacementControls(getConcept){
  const c=getConcept(),stage=document.getElementById('stage');if(!c||!stage)return;
  const style=document.createElement('style');style.textContent=`
    #placementAdjust{position:absolute;left:12px;top:80px;z-index:12;min-height:44px;padding:8px 12px;border:1px solid #ddd;border-radius:12px;background:white;color:#26251f}
    #placementControlPanel{position:absolute;left:12px;right:12px;top:8px;z-index:17;padding:12px;background:#fffffff5;color:#26251f;border-radius:16px;max-width:530px;box-shadow:0 3px 20px #0002;font:14px/1.35 system-ui}
    #placementControlPanel h2{font-size:18px;margin:0 0 4px}#placementControlPanel p{margin:4px 0}
    #placementControlPanel button{min-height:44px;padding:8px 12px;border:1px solid #d8d4cb;border-radius:10px;background:white;color:#26251f}
    #placementControlPanel [data-apply]{background:#292820;color:white;border-color:#292820;width:100%;font-weight:600}
    #placementControlPanel [data-cancel]{border:0;padding:4px;background:transparent;min-height:38px}
    #placementControlPanel details{margin:6px 0}#placementControlPanel summary{cursor:pointer;padding:4px 0}#placementControlPanel input{width:100%;min-height:32px}
    #placementControlPanel [role=status]{font-size:12px;color:#655d50;min-height:16px}
    /* A10 : en mobile la pastille d’état est à top:64px (visualizer.css) ; le bouton passe dessous. V4 : seulement avec le moteur V1 (flags OFF = base). */@media(max-width:700px){body.pp-placement-v1 #placementAdjust{top:102px}}
    @media(max-width:600px){#placementControlPanel{top:auto;bottom:12px;left:8px;right:8px;padding:10px;font-size:12px}#placementControlPanel h2{font-size:16px}#placementControlPanel p{margin:2px 0}}
  `;document.head.append(style);
  const button=document.createElement('button');button.id='placementAdjust';button.type='button';button.textContent='Ajuster la perspective';button.hidden=true;stage.append(button);
  const group=document.createElement('div');group.id='placementControlOverlay';group.className='vp';group.dataset.vp='';group.style.cssText='z-index:15;display:none;pointer-events:none';stage.append(group);
  const photo=document.createElement('canvas'),grid=document.createElement('canvas');group.append(photo,grid);
  const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');svg.style.cssText='position:absolute;inset:0;width:100%;height:100%;overflow:visible;pointer-events:none;touch-action:none';group.append(svg);
  const panel=document.createElement('section');panel.id='placementControlPanel';panel.hidden=true;panel.setAttribute('aria-label','Ajustement de la perspective');
  panel.innerHTML='<h2>Ajustement de la perspective</h2><p>Alignez les lignes avec les directions de la pièce.</p><p role="status">La grille doit suivre le sol.</p><button data-snap hidden>Aligner sur les repères</button><details><summary>Taille des lames</summary><label>Plus petites <input aria-label="Taille des lames" type="range" min="65" max="150" step="5" value="100"> Plus grandes</label></details><button data-apply>La perspective est correcte</button><button data-cancel>Choisir une autre photo</button>';stage.append(panel);
  for(const el of[panel,button])for(const type of['pointerdown','pointermove','pointerup','wheel'])el.addEventListener(type,e=>e.stopPropagation());
  const apply=panel.querySelector('[data-apply]'),cancel=panel.querySelector('[data-cancel]'),snapButton=panel.querySelector('[data-snap]'),status=panel.querySelector('[role=status]');
  let snapshot=null,previewSnapshot=null,options=null,edited=false,key=null,sourceGeneration=null,wasResolved=false,queued=0,suggestion=null,suppressed=null;
  const current=()=>snapshot&&key===c.adapter.placementKey&&sourceGeneration===c.state.photoGeneration;
  // V3 (N2): after a new photo the engine may still hold the PREVIOUS photo's scene. Only a scene posed for the photo on screen can be adjusted.
  const sceneOfShownPhoto=()=>c.state.source!=='uploaded'||Boolean(c.state.photoScene&&c.state.photoScene.posee&&!(c.state.photoScene.vierge&&!c.state.photoScene.traceAjoute));
  function close(){if(queued)cancelAnimationFrame(queued);queued=0;group.style.display='none';panel.hidden=true;snapshot=null;previewSnapshot=null;suggestion=null;svg.replaceChildren();}
  function sourcePoint(e){const box=svg.getBoundingClientRect();return {x:(e.clientX-box.left)/box.width,y:(e.clientY-box.top)/box.height};}
  function line(a,b,color,dash=''){
    const el=document.createElementNS(ns,'line'),w=snapshot.scene.image.width,h=snapshot.scene.image.height;
    for(const[k,v]of Object.entries({x1:a.x*w,y1:a.y*h,x2:b.x*w,y2:b.y*h,stroke:color,'stroke-width':2,'vector-effect':'non-scaling-stroke','stroke-dasharray':dash}))el.setAttribute(k,v);
    svg.append(el);return el;
  }
  function toward(anchor,vp){
    let dx=vp.x-anchor.x*(vp.w??1),dy=vp.y-anchor.y*(vp.w??1),n=Math.hypot(dx,dy)||1;dx/=n;dy/=n;
    if(dy>0){dx=-dx;dy=-dy;}let t=.22;
    for(const [a,d]of[[anchor.x,dx],[anchor.y,dy]]){if(d>0)t=Math.min(t,(.94-a)/d);if(d<0)t=Math.min(t,(.06-a)/d);}
    return {x:anchor.x+t*dx,y:anchor.y+t*dy};
  }
  function suggest(axis){
    suggestion=null;const d=options.directions[axis],w=snapshot.scene.image.width,h=snapshot.scene.image.height;
    const dx=(d.tip.x-d.anchor.x)*w,dy=(d.tip.y-d.anchor.y)*h;
    let best=4*Math.PI/180;
    for(const vp of snapshot.scene.placementQuality?.evidence?.vanishingPoints||[]){
      if(!vp.reliable||vp.structuralCount<4)continue;
      const vx=(vp.x-d.anchor.x*(vp.w??1))*w,vy=(vp.y-d.anchor.y*(vp.w??1))*h;
      const angle=Math.atan2(Math.abs(dx*vy-dy*vx),Math.abs(dx*vx+dy*vy));
      if(angle<best&&angle>.002){best=angle;suggestion={axis,vp};}
    }
    snapButton.hidden=!suggestion;
  }
  function draw(){
    if(!current())return;svg.replaceChildren();const w=snapshot.scene.image.width,h=snapshot.scene.image.height;svg.setAttribute('viewBox',`0 0 ${w} ${h}`);c.applyTransform();
    const screenScale=Math.max(.05,svg.getBoundingClientRect().width/w);
    function handle(p,color,label,move,axis=null){
      const el=document.createElementNS(ns,'circle');el.dataset.guide=label;el.setAttribute('aria-label',label);
      for(const[k,v]of Object.entries({cx:p.x*w,cy:p.y*h,r:22/screenScale,fill:color,stroke:'#24231e','stroke-width':1/screenScale}))el.setAttribute(k,v);
      el.style.cssText='pointer-events:auto;cursor:grab;touch-action:none';svg.append(el);
      el.onpointerdown=e=>{e.stopPropagation();e.preventDefault();el.setPointerCapture(e.pointerId);const start=sourcePoint(e);const original=structuredClone(options);
        el.onpointermove=ev=>{ev.stopPropagation();ev.preventDefault();if(!current())return;const q=sourcePoint(ev);move(q,start,original);edited=true;if(axis!==null)suggest(axis);
          el.setAttribute('cx',clamp(q.x)*w);el.setAttribute('cy',clamp(q.y)*h);
          if(!queued)queued=requestAnimationFrame(()=>{queued=0;if(current())refresh(false);});};
        const finish=ev=>{ev.stopPropagation();el.onpointermove=null;if(queued){cancelAnimationFrame(queued);queued=0;}if(current())refresh();};el.onpointerup=finish;el.onpointercancel=finish;
      };
    }
    const shown=clamp(options.horizon,.04,.93),s=options.horizonSlope||0;
    line({x:0,y:shown-s*.5},{x:1,y:shown+s*.5},'#ffce18');
    handle({x:.8,y:clamp(shown+s*.3,.04,.93)},'#ffce18','horizon',(q,start,old)=>{options.horizon=clamp(old.horizon+q.y-start.y,-.5,.85);});
    options.directions.forEach((d,i)=>{const color=i?'#ea73cf':'#25cbea';line(d.anchor,d.tip,color);handle(d.tip,color,i?'direction-secondary':'direction-main',q=>{d.tip={x:clamp(q.x),y:clamp(q.y)};},i);});
    if(suggestion){const d=options.directions[suggestion.axis];line(d.anchor,toward(d.anchor,suggestion.vp),'#ffa42b','6 5');}
  }
  function refresh(redraw=true){
    if(!current())return;
    const t=performance.now();try{
      const scene={...snapshot.scene,camera:{...snapshot.scene.camera},floorZones:snapshot.scene.floorZones.map(z=>({...z,plane:{...z.plane}}))};if(edited)manualPlacement(scene,options);
      const diagnostic=buildDiagnosticLayers({...previewSnapshot,scene},['debugGrid']).layers.debugGrid;
      grid.width=diagnostic.width;grid.height=diagnostic.height;grid.getContext('2d').drawImage(diagnostic,0,0);
      status.textContent='La grille doit suivre le sol.';apply.disabled=false;
    }catch(error){grid.getContext('2d').clearRect(0,0,grid.width,grid.height);status.textContent=error.message;apply.disabled=true;}
    group.dataset.lastGridMs=String(performance.now()-t);if(redraw)draw();
  }
  function open(){
    if(!sceneOfShownPhoto())return false;
    if(c.adapter.scene!==c.room()?.id)return false;const next=c.adapter.placementSnapshot();if(!next?.scene.floorZones[0]?.plane.projection?.cameraModel)return false;
    if(snapshot&&key===c.adapter.placementKey)return true;
    close();snapshot=next;key=c.adapter.placementKey;sourceGeneration=c.state.photoGeneration;wasResolved=c.adapter.placementResolved;
    options=next.scene.manualAdjustment?.guides?structuredClone(next.scene.manualAdjustment.guides):placementGuides(next.scene);edited=false;
    c.adapter.beginPlacement();document.getElementById('clipA').classList.add('hidden');c.state.applied={key:null,source:null};
    photo.width=next.photo.width;photo.height=next.photo.height;photo.getContext('2d').drawImage(next.photo,0,0);
    // Preview resolution affects raster cost only, never the source-space camera.
    const ratio=Math.min(1,720/Math.max(next.size.width,next.size.height)),pw=Math.round(next.size.width*ratio),ph=Math.round(next.size.height*ratio),small={};
    for(const name of ['labels','effectiveCoverage','coverage','occlusion']){
      const source=next.masks[name];if(!source)continue;const data=new Uint8Array(pw*ph);
      for(let y=0;y<ph;y++){const sy=Math.min(next.size.height-1,Math.floor((y+.5)*next.size.height/ph));for(let x=0;x<pw;x++){const sx=Math.min(next.size.width-1,Math.floor((x+.5)*next.size.width/pw));data[y*pw+x]=source[sy*next.size.width+sx];}}small[name]=data;
    }
    previewSnapshot={...next,size:{width:pw,height:ph},masks:small};

    panel.querySelector('input').value=Math.round((next.scene.placementScale||1)*100);cancel.textContent=wasResolved?'Annuler':'Choisir une autre photo';
    snapButton.hidden=true;panel.hidden=false;button.hidden=true;group.style.display='';c.fitAll();refresh();return true;
  }
  button.onclick=()=>{suppressed=null;open();};
  snapButton.onclick=()=>{if(!current()||!suggestion)return;const d=options.directions[suggestion.axis];d.tip=toward(d.anchor,suggestion.vp);edited=true;suggestion=null;snapButton.hidden=true;refresh();};
  cancel.onclick=async()=>{const prior=wasResolved;if(current())c.adapter.cancelPlacement();suppressed=key;close();if(prior){await c.applyFloor();}else c.openRooms();};
  apply.onclick=async()=>{
    if(!current()||apply.disabled)return;const approvedKey=key;apply.disabled=true;
    try{c.adapter.confirmPlacement({guides:options,edited,scale:Number(panel.querySelector('input').value)/100});close();c.state.applied={key:null,source:null};c.state.intent+=1;c.retainCalibrationView();
      if(c.adapter.placementKey===approvedKey){await c.applyFloor();c.paintChrome();}}
    catch(error){if(current()){status.textContent=error.message;apply.disabled=false;}}
  };
  function update(){
    if(snapshot&&!current())close();button.hidden=Boolean(snapshot)||!c.adapter.placementQuality||!c.state.source||!sceneOfShownPhoto();
    // Adjustment is optional: only the explicit button opens the editor.
  }
  window.addEventListener('placement-source-change',()=>{close();suppressed=null;button.hidden=true;});
  window.addEventListener('placement-required',()=>update());window.addEventListener('resize',()=>{if(current())draw();});setInterval(update,800);update();
  if(c.DEV)window.__placementAssisted={open,close,get active(){return !!snapshot;},get guides(){return options?structuredClone(options):null;}};
}
