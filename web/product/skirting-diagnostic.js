/** DEV interface only: couche « Plinthe » (V2/V3) du Diagnostic DEV.
 *
 * Lit `experimental.floor.sceneProvenance.skirting` (écrit par
 * `app/services/skirting.py`, analyse PHOTO) et le dessine sur la photo :
 * bord actuel bleu, haut candidat jaune, bas candidat cyan, contour retenu
 * vert, candidat en revue orange (non appliqué), rejeté rouge. Aucune décision ici : affichage seulement.
 */
export const SKIRTING_COLORS=Object.freeze({current:'#2870ff',top:'#ffdc00',bottom:'#00e6ff',retained:'#28d246',rejected:'#eb1e1e',review:'#ff9a1f'});

export function skirtingDiagnostic(analysis){
 const s=analysis?.experimental?.floor?.sceneProvenance?.skirting;
 return s&&Array.isArray(s.segments)?s:null;
}

function poly(ctx,pts,color,width,dash=[]){
 if(pts.length<2)return;
 ctx.save();ctx.strokeStyle=color;ctx.lineWidth=width;ctx.setLineDash(dash);ctx.beginPath();
 pts.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));ctx.stroke();ctx.restore();
}

/** Dessine les traces ; rend le nombre de segments retenus / en revue / rejetés. */
export function drawSkirting(ctx,w,h,diag){
 const width=Math.max(2,w/700),out={retained:0,review:0,rejected:0};
 for(const s of diag?.segments||[]){
  const t=s.trace||[],kept=s.etat==='SKIRTING_CONFIDENT',review=s.etat==='SKIRTING_REVIEW_RECOMMENDED';
  poly(ctx,t.map(p=>[p[0]*w,p[1]*h]),SKIRTING_COLORS.current,width);
  poly(ctx,t.map(p=>[p[0]*w,p[2]*h]),SKIRTING_COLORS.top,width);
  poly(ctx,t.map(p=>[p[0]*w,p[3]*h]),SKIRTING_COLORS.bottom,width,[6,4]);
  // Retenu : contour vert au bas de plinthe. Revue : bas candidat orange (RIEN n'est appliqué).
  const color=kept?SKIRTING_COLORS.retained:review?SKIRTING_COLORS.review:SKIRTING_COLORS.rejected;
  poly(ctx,t.map(p=>[p[0]*w,(kept||review?p[3]:p[1])*h]),color,width+1,kept?[]:[2,6]);
  out[kept?'retained':review?'review':'rejected']++;
 }
 return out;
}

export function skirtingLegend(diag){
 if(!diag)return 'Plinthe : pas de diagnostic (option PPAI_SKIRTING_SEPARATION désactivée, photo de démo, ou analyse en cours).';
 const n=v=>v===null||v===undefined?'—':v;
 const lignes=[
  `Plinthe · ${diag.state}${diag.failsafe?' · FAILSAFE':''}`,
  ...(diag.fallbackMessage ? [`${diag.fallbackReason||'DECISION'} : ${diag.fallbackMessage}`] : []),
  ...(diag.algorithmVersion ? [`version ${diag.algorithmVersion} · horizon utilisable ${diag.horizonUsableForSkirting??'non évalué'} · mur/sol utilisable ${diag.wallFloorUsableForSkirting??'non évalué'}`] : []),
  `score/marge ${n(diag.margin)} · floorRemovalRisk ${n(diag.floorRemovalRisk)}`,
  `ratio géométrique r ${n(diag.ratio)} · pic ${n(diag.peak)} · hauteur ${n(diag.heightPx)} px`,
  `retirés ${diag.removedPixels||0} px · raisons : ${(diag.reasons||[]).join(', ')||'—'}`,
  'bleu bord actuel · jaune haut · cyan bas · vert retenu · orange revue (non appliqué) · rouge rejeté',
  `candidat : ${diag.reviewCandidate?'proposé en revue':'—'} · ${diag.candidateValidation||'automatic-unvalidated'}`,
 ];
 const b=k=>s=>s.bande&&s.bande[k]!==undefined?` ${k} ${s.bande[k]}`:'';
 for(const s of diag.segments)lignes.push(`  x ${s.x0}–${s.x1} ${s.etat.replace('SKIRTING_','')} conf ${s.confiance} marge ${s.marge} GEOMETRY ${s.composantes?.GEOMETRY??'—'}`
  +['DUAL_EDGE','WALL_ATTACHMENT','TEXTURE_DIFFERENCE','BAND_CONFIDENCE'].map(k=>b(k)(s)).join('')
  +(s.raisons.length?' · '+s.raisons.join(', '):''));
 return lignes.join('\n');
}
