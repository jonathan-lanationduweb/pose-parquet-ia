/** An explicit source trace is already an authored matte, not an uncertain model mask.
 * Merge its pixel coverage once, without colour refinement, dilation or alpha thresholding.
 * Existing automatic protection stays intact, including overlaps with other objects.
 */
export function mergeSourceTracedOcclusion(protection,{traced,coverage,refined,count=1}){
 const n=coverage.length;
 if(traced.length!==n||refined.length!==n||protection.merged.length!==n)throw Error('Source trace dimensions differ');
 const confirmed=new Uint8ClampedArray(n),merged=new Uint8ClampedArray(n);
 const union=(a,b)=>Math.round(255-(255-a)*(255-b)/255);
 let confirmedArea=0,preservedArea=0,currentArea=0,uncertainArea=0,contactArea=0,tracedArea=0;
 for(let i=0;i<n;i++){
  confirmed[i]=union(protection.confirmed[i],traced[i]);
  merged[i]=union(protection.merged[i],traced[i]);
  const f=coverage[i]/255;
  confirmedArea+=f*confirmed[i]/255;
  preservedArea+=f*merged[i]/255;
  currentArea+=f*union(refined[i],traced[i])/255;
  uncertainArea+=f*(1-confirmed[i]/255)*protection.uncertain[i]/255;
  contactArea+=f*(1-confirmed[i]/255)*protection.contact[i]/255;
  tracedArea+=f*traced[i]/255;
 }
 const stats={...protection.stats,confirmedOccluderArea:confirmedArea,preservedOriginalArea:preservedArea,
  preservedOriginalRatio:preservedArea/Math.max(1,protection.stats.totalFloorArea),
  uncertainProtectedArea:uncertainArea,contactProtectedArea:contactArea,
  additionalPreservedArea:Math.max(0,preservedArea-currentArea),
  sourceTracedCount:count,sourceTracedArea:tracedArea,
  sourceTracedPolicy:'Explicit source-pixel contour; no automatic expansion or colour-based alpha refinement. Not human alpha GT.'};
 stats.additionalPreservedRatio=stats.additionalPreservedArea/Math.max(1,stats.totalFloorArea);
 stats.budgetExceeded=stats.additionalPreservedRatio>stats.budgetRatio;
 stats.occlusionSafety=stats.budgetExceeded?'UNRESOLVED':stats.additionalPreservedArea>0?'CONSERVATIVE':'SAFE';
 return {...protection,confirmed,merged,stats};
}
