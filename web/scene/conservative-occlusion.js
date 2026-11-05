/** Photo-dependent, bounded source-pixel protection. No semantic inference or camera input. */
export const CONSERVATIVE_POLICY=Object.freeze({thinRadius:1,complexRadius:2,rugRadius:2,maxExtraFloorRatio:.03});
const clamp=(x,a=0,b=1)=>Math.max(a,Math.min(b,x));
export function buildConservativeOcclusion({coarse,refined,rug,lowConfidence,coverage,rgba,width,height,sourceWidth=width,sourceHeight=height,policy=CONSERVATIVE_POLICY}){
 const start=performance.now(),n=width*height,sx=width/sourceWidth,sy=height/sourceHeight;
 if(coarse.length!==n||refined.length!==n||coverage.length!==n)throw Error('Occlusion dimensions differ');
 const confirmed=new Uint8ClampedArray(n),uncertain=new Uint8ClampedArray(n),contact=new Uint8ClampedArray(n),complexity=new Uint8ClampedArray(n),merged=new Uint8ClampedArray(n);
 // Never erase existing foreground. Recover confident polygon interiors which
 // the colour refiner may have classified as old floor. Partial AA remains local.
 for(let i=0;i<n;i++)confirmed[i]=Math.max(refined[i],coarse[i]>=224?255:coarse[i],rug?.[i]>=128?255:0);
 const get=(a,x,y)=>a[Math.max(0,Math.min(height-1,y))*width+Math.max(0,Math.min(width-1,x))];
 const lum=i=>rgba?(.2126*rgba[4*i]+.7152*rgba[4*i+1]+.0722*rgba[4*i+2]):0;
 const rings=new Map();
 function ring(radius){if(rings.has(radius))return rings.get(radius);const offsets=[];for(let y=-Math.ceil((radius+.5)*sy);y<=Math.ceil((radius+.5)*sy);y++)for(let x=-Math.ceil((radius+.5)*sx);x<=Math.ceil((radius+.5)*sx);x++){const dist=Math.hypot(x/sx,y/sy),alpha=Math.round(255*clamp(radius+.5-dist));if(alpha)offsets.push([x,y,alpha]);}rings.set(radius,offsets);return offsets;}
 const paint=(target,x,y,radius,strength=255)=>{for(const[dx,dy,a]of ring(radius)){const xx=x+dx,yy=y+dy;if(xx<0||yy<0||xx>=width||yy>=height)continue;const j=yy*width+xx;if(!coverage[j]||confirmed[j]===255)continue;target[j]=Math.max(target[j],Math.round(a*strength/255));}};
 let boundaryCount=0,thinCount=0,complexCount=0;
 const stepX=Math.max(1,Math.round(sx)),stepY=Math.max(1,Math.round(sy));
 for(let y=0;y<height;y++)for(let x=0;x<width;x++){
  const i=y*width+x;if(confirmed[i]<32)continue;
  const left=get(confirmed,x-1,y),right=get(confirmed,x+1,y),up=get(confirmed,x,y-1),down=get(confirmed,x,y+1);
  if(Math.min(left,right,up,down)>=224&&confirmed[i]>=224)continue;
  boundaryCount++;
  const thin=(get(confirmed,x-stepX,y)<128&&get(confirmed,x+stepX,y)<128)||(get(confirmed,x,y-stepY)<128&&get(confirmed,x,y+stepY)<128);
  // Density and disagreement are local evidence only, never new object labels.
  let transitions=0,edgeHits=0;const center=lum(i);
  for(let dy=-1;dy<=1;dy++)for(let dx=-1;dx<=1;dx++){if(!dx&&!dy)continue;const xx=Math.max(0,Math.min(width-1,x+dx*stepX)),yy=Math.max(0,Math.min(height-1,y+dy*stepY)),j=yy*width+xx;transitions+=(coarse[j]>=128)!==(coarse[i]>=128)?1:0;edgeHits+=Math.abs(lum(j)-center)>28?1:0;}
  const disagreement=Math.abs(coarse[i]-refined[i])/255,score=clamp(disagreement*.65+(thin?.55:0)+(transitions>=5?.25:0)+(edgeHits>=4?.25:0)+(lowConfidence?.[i]? .25:0));
  complexity[i]=Math.round(score*255);if(thin)thinCount++;if(score>=.5)complexCount++;
  // One source pixel at ordinary silhouettes; two only for supported complexity.
  paint(uncertain,x,y,score>=.5?policy.complexRadius:policy.thinRadius);
  if(coverage[i]&&down<128){paint(contact,x,y,policy.thinRadius);}
  if(rug?.[i]>=128)paint(uncertain,x,y,policy.rugRadius);
 }
 let totalFloorArea=0,confirmedOccluderArea=0,uncertainProtectedArea=0,contactProtectedArea=0,preservedOriginalArea=0,currentPreservedArea=0,maxSupportRadius=policy.rugRadius;
 for(let i=0;i<n;i++){
  const extra=Math.max(uncertain[i],contact[i]);uncertain[i]=extra;
  merged[i]=Math.round(255-(255-confirmed[i])*(255-extra)/255);
  const f=coverage[i]/255;totalFloorArea+=f;confirmedOccluderArea+=f*confirmed[i]/255;uncertainProtectedArea+=f*(1-confirmed[i]/255)*extra/255;contactProtectedArea+=f*(1-confirmed[i]/255)*contact[i]/255;preservedOriginalArea+=f*merged[i]/255;currentPreservedArea+=f*refined[i]/255;
 }
 const additionalPreservedArea=Math.max(0,preservedOriginalArea-currentPreservedArea),additionalPreservedRatio=additionalPreservedArea/Math.max(1,totalFloorArea),budgetExceeded=additionalPreservedRatio>policy.maxExtraFloorRatio;
 const stats={confirmedOccluderArea,uncertainProtectedArea,contactProtectedArea,totalFloorArea,preservedOriginalArea,preservedOriginalRatio:preservedOriginalArea/Math.max(1,totalFloorArea),additionalPreservedArea,additionalPreservedRatio,sourceEquivalentAdditionalArea:additionalPreservedArea/(sx*sy),boundaryCount,thinCount,complexCount,maxSupportRadiusSourcePx:Math.max(policy.thinRadius,policy.complexRadius,maxSupportRadius),budgetRatio:policy.maxExtraFloorRatio,budgetExceeded,occlusionSafety:budgetExceeded?'UNRESOLVED':additionalPreservedArea>0?'CONSERVATIVE':'SAFE',ms:performance.now()-start,meaning:'Heuristic coverage diagnostics, not calibrated confidence; SAFE does not prove all objects were detected.'};
 return {confirmed,uncertain,contact,complexity,merged,stats};
}
