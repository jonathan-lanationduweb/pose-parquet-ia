// node tools/skirting-diagnostic.check.mjs — couche DEV « Plinthe V2 », sans navigateur.
import assert from 'node:assert/strict';
import {SKIRTING_COLORS,drawSkirting,skirtingDiagnostic,skirtingLegend} from '../web/product/skirting-diagnostic.js';
const strokes=[];let cur={pts:[]},dash=[];
const ctx={save(){},restore(){},setLineDash(d){dash=d;},beginPath(){cur={pts:[],dash};},moveTo(x,y){cur.pts.push([x,y]);},lineTo(x,y){cur.pts.push([x,y]);},stroke(){strokes.push({...cur,color:this.strokeStyle});}};
const seg=(etat)=>({x0:0,x1:100,etat,confiance:.7,marge:.4,raisons:etat==='SKIRTING_CONFIDENT'?[]:['decision_margin(0.10<0.25)'],trace:[[.1,.5,.48,.52],[.2,.51,.49,.53]]});
const rev={...seg('SKIRTING_REVIEW_RECOMMENDED'),bande:{DUAL_EDGE:.62,WALL_ATTACHMENT:1,TEXTURE_DIFFERENCE:.9,BAND_CONFIDENCE:.62},composantes:{GEOMETRY:.94}};
const diag={state:'SKIRTING_CONFIDENT',margin:.4,floorRemovalRisk:.1,ratio:.05,peak:1.3,heightPx:12,removedPixels:900,reasons:[],failsafe:false,segments:[seg('SKIRTING_CONFIDENT'),seg('SKIRTING_AMBIGUOUS'),rev]};
assert.equal(skirtingDiagnostic({experimental:{floor:{sceneProvenance:{skirting:diag}}}}),diag);
assert.equal(skirtingDiagnostic({}),null);
assert.deepEqual(drawSkirting(ctx,1000,800,diag),{retained:1,review:1,rejected:1});
const colors=strokes.map(s=>s.color);
for(const k of ['current','top','bottom','retained','rejected','review'])assert.ok(colors.includes(SKIRTING_COLORS[k]),k);
assert.deepEqual(strokes[1].pts[0],[100,384]);  // haut candidat en pixels
assert.match(skirtingLegend(diag),/floorRemovalRisk 0.1/);
assert.match(skirtingLegend(diag),/decision_margin/);
assert.match(skirtingLegend(null),/pas de diagnostic/);
assert.match(skirtingLegend(diag),/DUAL_EDGE 0.62 WALL_ATTACHMENT 1/);
assert.match(skirtingLegend(diag),/automatic-unvalidated/);
console.log('skirting-diagnostic: ok');
