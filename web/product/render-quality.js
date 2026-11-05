/** View-dependent raster requests never modify the photo camera or material scale. */
export function installRenderQuality(getConcept){
 const c=getConcept();if(!c)return;let timer=0,busy=false,retry=false;
 const stage=document.getElementById('stage');
 function metadata(){const q=c.adapter.renderQualityDiagnostics?.();if(!q)return null;const box=stage.getBoundingClientRect(),v=window.__viewTransform;return {...q,css:{width:box.width,height:box.height,photoWidth:v?v.imageWidth*v.scale:0,photoHeight:v?v.imageHeight*v.scale:0},dpr:devicePixelRatio,zoom:c.state.vp.z/c.zContain(),viewTransform:v?{scale:v.scale,offsetX:v.offsetX,offsetY:v.offsetY}:null,sourceZoomLimit:c.zoomCeiling()/c.zContain()};}
 async function refine(){
  if(busy){retry=true;return;}if(!c.state.source||!c.adapter.placementResolved||c.state.applying)return;
  const q=metadata();if(!q?.css.photoWidth)return;const key=c.adapter.placementKey,intent=c.state.intent;
  const request={pixelWidth:Math.min(q.source.width,q.css.photoWidth*q.dpr),pixelHeight:Math.min(q.source.height,q.css.photoHeight*q.dpr)};
  if(request.pixelWidth<=q.render.width*1.05&&request.pixelHeight<=q.render.height*1.05)return;
  busy=true;try{const result=await c.adapter.refineResolution(request,{...c.product().renderProfile,scale:c.state.floorScale},c.state.orientationDeg);if(result&&key===c.adapter.placementKey&&intent===c.state.intent){c.paintLayer('after',result);if(c.state.compare)await c.applyCompareB();}}
  finally{busy=false;draw();if(retry){retry=false;schedule();}}
 }
 function schedule(){clearTimeout(timer);timer=setTimeout(refine,140);draw();}
 let panel=null,pre=null;
 if(c.DEV){panel=document.createElement('details');panel.id='renderQualityPanel';panel.style.cssText='position:absolute;right:8px;top:120px;z-index:20;background:#fffef5f5;color:#222;padding:8px;border-radius:10px;font:11px/1.4 monospace;max-width:300px;max-height:45%;overflow:auto';panel.innerHTML='<summary>Qualité / résolutions</summary>';pre=document.createElement('pre');pre.style.whiteSpace='pre-wrap';panel.append(pre);
  const mip=document.createElement('label');mip.innerHTML='<input type="checkbox" checked> Mipmaps';const aniso=document.createElement('select');aniso.ariaLabel='Anisotropie';for(const val of[1,4,8,16]){const o=new Option(val===16?'max':String(val),String(val));aniso.append(o);}aniso.value='16';
  const change=async()=>{c.adapter.setSampling({mipmaps:mip.querySelector('input').checked,anisotropy:Number(aniso.value)});c.state.applied={key:null,source:null};await c.applyFloor();draw();};mip.onchange=change;aniso.onchange=change;panel.append(mip,aniso);stage.append(panel);
  for(const event of['pointerdown','pointermove','pointerup','wheel','keydown'])panel.addEventListener(event,e=>e.stopPropagation());
 }
 function draw(){if(!pre||!panel.open)return;const q=metadata();pre.textContent=q?JSON.stringify(q,(k,v)=>k==='atlas'?undefined:v,2):'Ouvrez une photo.';}
 const download=document.createElement('button');download.id='exportRender';download.type='button';download.className='mi';download.textContent='Exporter';download.ariaLabel='Exporter le rendu en PNG';download.hidden=true;document.getElementById('menuRooms').after(download);
 download.onclick=async()=>{const key=c.adapter.placementKey,intent=c.state.intent;download.disabled=true;try{const result=await c.adapter.exportSource({...c.product().renderProfile,scale:c.state.floorScale},c.state.orientationDeg);if(!result||key!==c.adapter.placementKey||intent!==c.state.intent)return;const blob=await new Promise(r=>result.toBlob(r,'image/png'));const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`pose-parquet-${result.width}x${result.height}.png`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);c.paintLayer('after',result);}finally{download.disabled=false;draw();}};
 window.addEventListener('pp:view-transform',schedule);window.addEventListener('resize',schedule);
 setInterval(()=>{download.hidden=!c.state.source||!c.adapter.placementResolved;draw();},1000);
 window.__renderQuality={metadata,refine,exportSource:()=>c.adapter.exportSource({...c.product().renderProfile,scale:c.state.floorScale},c.state.orientationDeg)};
}
