/**
 * Masques d'une scène.
 *
 * Une scène peut compter plusieurs zones de sol : la pièce du premier plan,
 * celle que l'on aperçoit derrière une ouverture, un couloir. Chacune a son
 * propre plan de perspective, mais elles ne se recouvrent pas — ce sont des
 * morceaux de sol distincts.
 *
 * On en tire donc deux cartes seulement, quel que soit le nombre de zones :
 *
 *   labels    quelle zone possède ce pixel (0 = aucune, 1..n = index + 1)
 *   coverage  couverture antialiasée du sol (0 → 255)
 *
 * et une troisième pour ce qui doit rester devant :
 *
 *   occlusion  255 = restituer la photo d'origine (meuble, tapis, plinthe)
 *
 * Deux cartes plutôt qu'un masque par zone : la mémoire ne dépend plus du
 * nombre de zones, et le moteur de rendu fait un seul passage sur l'image.
 *
 * Le tracé se fait sur un canevas hors écran, en une passe par zone puis une
 * lecture unique — lire un canevas est de loin l'opération la plus coûteuse.
 */
import {buildConservativeOcclusion} from './conservative-occlusion.js';
import {mergeSourceTracedOcclusion} from './source-traced-occlusion.js';
import {buildFineOcclusion,fineOcclusionEnabled,occlusionHaloEnabled,HALO_POLICY,seedDecontaminationEnabled,DECON_POLICY} from './fine-occlusion.js';
import {recoverSeed,seedRecoveryEnabled} from './seed-recovery.js';
import { zonePolygon } from './schema.js';
import { refineOcclusion } from './occlusion-refiner.js';

const MAX_HISTORY = 60;

const trace = (ctx, points, width, height) => {
  points.forEach((p, i) => {
    const x = p.x * width;
    const y = p.y * height;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.closePath();
};

export function createSceneMasks(scene, width, height, source = null, sourceSize = null) {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });

  const labels = new Uint8Array(width * height);
  const coverage = new Uint8ClampedArray(width * height);
  const visibleCoverage = new Uint8ClampedArray(width * height);
  const occlusion = new Uint8ClampedArray(width * height);
  const baseOcclusion = new Uint8ClampedArray(width * height);

  /** Contours courants, par zone : l'édition ne touche pas la scène d'origine. */
  const polygons = new Map(scene.floorZones.map((zone) => [zone.id, zonePolygon(zone).map((p) => ({ ...p }))]));
  /** @type {{zoneId:string, mode:'add'|'remove', radius:number, points:{x:number,y:number}[]}[]} */
  let strokes = [];
  let redoStack = [];

  let boxes = new Map();
  let unionBox = null;
  let hasOcclusion = false;
  let occlusionSignature = null;
  let dirty = true;
  let compositeSource = source;
  let refinement = {changed:0,boundaryPixels:0,ms:0};
  let protection=null,protectionBuilds=0,occlusionInputs=null;
  // Fine Occlusion V1 (flag): lighting keeps the Conservative masks, only compositing changes.
  const fineMode=fineOcclusionEnabled(scene);
  // Occlusion Halo V1 (flag): minimal source band around thin structures; null = current policies, unchanged.
  const halo=occlusionHaloEnabled(scene)?HALO_POLICY:null;
  // Foreground Seed Decontamination V1 (flag): inner-band seed classification before the Fine edge solve.
  const deconPolicy=seedDecontaminationEnabled(scene)?DECON_POLICY:null;
  let fine=null;
  // Foreground Seed Recovery V1 (flag): continues thin structures of the seed before any occlusion policy.
  const recoveryMode=seedRecoveryEnabled(scene);let recovery=null,baseSeed=null;const lightOcclusion=fineMode||halo?new Uint8ClampedArray(width*height):null,baseLightOcclusion=fineMode||halo?new Uint8ClampedArray(width*height):null;
  // Lighting stays frozen on the current Conservative policy: Fine and Occlusion Halo V1 only change the edge/alpha.
  const separateLight=fineMode||Boolean(halo);
  const confirmedMask=new Uint8ClampedArray(width*height),uncertainMask=new Uint8ClampedArray(width*height),contactMask=new Uint8ClampedArray(width*height);

  /* ---------------- Tracé ---------------- */

  const paintStroke = (stroke, only) => {
    ctx.save();
    ctx.globalCompositeOperation = stroke.mode === 'remove' ? 'destination-out' : 'source-over';
    ctx.strokeStyle = '#fff';
    ctx.fillStyle = '#fff';
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.lineWidth = stroke.radius * 2;
    const points = only || stroke.points;
    if (points.length === 1) {
      ctx.beginPath();
      ctx.arc(points[0].x * width, points[0].y * height, stroke.radius, 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.beginPath();
      points.forEach((p, i) => {
        const x = p.x * width;
        const y = p.y * height;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    }
    ctx.restore();
  };

  /**
   * Dessine une zone : contour, moins ses trous, plus ses retouches.
   * Renvoie la boîte englobante lue sur le canevas, pour que le rendu ne
   * parcoure jamais l'image entière.
   */
  function drawZone(zone) {
    ctx.clearRect(0, 0, width, height);
    const polygon = polygons.get(zone.id);
    if (!polygon || polygon.length < 3) return null;

    ctx.fillStyle = '#fff';
    ctx.beginPath();
    trace(ctx, polygon, width, height);
    zone.mask.holes.forEach((hole) => trace(ctx, hole, width, height));
    ctx.fill('evenodd');

    strokes.filter((stroke) => stroke.zoneId === zone.id).forEach((stroke) => paintStroke(stroke));
    return true;
  }

  function rebuild() {
    labels.fill(0);
    coverage.fill(0);
    boxes = new Map();

    scene.floorZones.forEach((zone, index) => {
      if (!drawZone(zone)) return;
      const data = ctx.getImageData(0, 0, width, height).data;
      const label = index + 1;
      let x0 = width;
      let y0 = height;
      let x1 = 0;
      let y1 = 0;
      for (let i = 0, p = 3; i < labels.length; i += 1, p += 4) {
        const a = data[p];
        if (a <= 2) continue;
        // Les zones ne se recouvrent pas ; en cas de chevauchement résiduel,
        // la plus proche (index le plus élevé) gagne — c'est ce que l'œil
        // attend d'un sol vu par-dessus un autre.
        labels[i] = label;
        if (a > coverage[i]) coverage[i] = a;
        const x = i % width;
        const y = (i - x) / width;
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
      }
      if (x1 > x0 && y1 > y0) {
        boxes.set(zone.id, {
          x0: Math.max(0, x0 - 1),
          y0: Math.max(0, y0 - 1),
          x1: Math.min(width, x1 + 2),
          y1: Math.min(height, y1 + 2),
        });
      }
    });

    unionBox = null;
    boxes.forEach((box) => {
      unionBox = unionBox
        ? {
            x0: Math.min(unionBox.x0, box.x0),
            y0: Math.min(unionBox.y0, box.y0),
            x1: Math.max(unionBox.x1, box.x1),
            y1: Math.max(unionBox.y1, box.y1),
          }
        : { ...box };
    });

    /* Occlusions : données de scène, valables pour toutes les zones. */
    // Keep automatic protection cached; explicit Add strokes can override it.
    // Detect actual occluder edits so other editors still invalidate correctly.
    const nextOcclusionSignature = JSON.stringify(scene.occluders);
    if (nextOcclusionSignature !== occlusionSignature) {
      const occlusionStarted=performance.now();
      refinement = {changed:0,boundaryPixels:0,ms:0};
      occlusion.fill(0);
      hasOcclusion = false;
      if (scene.occluders.length) {
        ctx.clearRect(0, 0, width, height);
        ctx.fillStyle = '#fff';
        scene.occluders.filter(o => o.contourPolicy !== 'source-traced').forEach((occluder) => {
          // Backend contours are image-refined. Canvas polygon AA provides a
          // subpixel transition; outward blur would restore old floor around objects.
          ctx.save();
          ctx.beginPath();
          trace(ctx, occluder.polygon, width, height);
          (occluder.holes || []).forEach(hole => trace(ctx, hole, width, height));
          ctx.fill('evenodd');
          ctx.restore();
        });
        const data = ctx.getImageData(0, 0, width, height).data;
        for (let i = 0, p = 3; i < occlusion.length; i += 1, p += 4) {
          if (data[p] > 2) {
            occlusion[i] = data[p];
            hasOcclusion = true;
          }
        }
      }
      const coarse=new Uint8ClampedArray(occlusion);
      if (hasOcclusion && source && scene.occluders.some(o => ['furniture','rug','mask-opening'].includes(o.kind))) {
        refinement = refineOcclusion(occlusion, source.data, width, height);
        occlusion.set(refinement.alpha);
        delete refinement.backgrounds;
        delete refinement.alpha;
      }
      const rasterGroup=(items,fillRug=false)=>{
        ctx.clearRect(0,0,width,height);ctx.fillStyle='#fff';
        for(const o of items){ctx.beginPath();trace(ctx,o.polygon,width,height);if(!fillRug)for(const hole of o.holes||[])trace(ctx,hole,width,height);ctx.fill('evenodd');}
        const bytes=ctx.getImageData(0,0,width,height).data,out=new Uint8ClampedArray(width*height);for(let i=0;i<out.length;i++)out[i]=bytes[i*4+3];return out;
      };
      recovery=null;baseSeed=null;
      // Seed provenance (renderer-side): 1 colour matte, 2 polygon raster only (possible overhang), 3 recovered.
      const matteBeforeRecovery=deconPolicy?new Uint8ClampedArray(occlusion):null;
      if(recoveryMode&&source&&hasOcclusion){
        // Seed = what Conservative/Fine already treat as foreground; authored mattes only guide the geometry.
        baseSeed=new Uint8ClampedArray(occlusion.length);for(let i=0;i<baseSeed.length;i++)baseSeed[i]=Math.max(occlusion[i],coarse[i]>=224?255:0);
        const traced=scene.occluders.some(o=>o.contourPolicy==='source-traced')?rasterGroup(scene.occluders.filter(o=>o.contourPolicy==='source-traced')):null;
        recovery=recoverSeed({seed:baseSeed,coverage,rgba:source.data,width,height,sourceWidth:sourceSize?.width||scene.image.width||width,sourceHeight:sourceSize?.height||scene.image.height||height,existing:traced});
        // HIGH -> 255 (seed), MEDIUM -> 127 (half protection, below the seed threshold). Nothing else changes.
        for(let i=0;i<occlusion.length;i++)if(recovery.added[i])occlusion[i]=Math.max(occlusion[i],recovery.added[i]);
      }
      // A rug is an opaque source-RGB patch, including internal segmentation
      // holes. This is a conservative policy, not a claimed confidence estimate.
      // The existing outer contour is retained: no bounding box or convex hull.
      const rugs=scene.occluders.filter(o=>o.kind==='rug'&&o.contourPolicy!=='source-traced');
      const rug=rasterGroup(rugs,true);
      const lowConfidence=rasterGroup(scene.occluders.filter(o=>o.contourPolicy!=='source-traced'&&(o.confidence==null||o.confidence<.6)));
      // Halo gate: only an EXPLICIT occluder confidence < .6 is low (automatic occluders carry none).
      const haloLowConfidence=halo?rasterGroup(scene.occluders.filter(o=>o.contourPolicy!=='source-traced'&&o.confidence!=null&&o.confidence<.6)):null;
      const conservativeArgs={coarse,refined:occlusion,rug,lowConfidence,coverage,rgba:source?.data,width,height,sourceWidth:sourceSize?.width||scene.image.width||width,sourceHeight:sourceSize?.height||scene.image.height||height};
      protection=buildConservativeOcclusion(conservativeArgs);
      const sourceTraced=scene.occluders.filter(o=>o.contourPolicy==='source-traced');
      const tracedRaster=sourceTraced.length?rasterGroup(sourceTraced):null;
      if(sourceTraced.length){
        protection=mergeSourceTracedOcclusion(protection,{traced:tracedRaster,coverage,refined:occlusion,count:sourceTraced.length});
        hasOcclusion=hasOcclusion||protection.merged.some(v=>v>0);
      }
      if(halo&&!fineMode){
        // Conservative + Occlusion Halo V1: lighting keeps the current Conservative mask, only the alpha changes.
        baseLightOcclusion.set(protection.merged);
        protection=buildConservativeOcclusion({...conservativeArgs,halo,haloLowConfidence});
        if(sourceTraced.length)protection=mergeSourceTracedOcclusion(protection,{traced:tracedRaster,coverage,refined:occlusion,count:sourceTraced.length});
      }
      let seedProvenance=null;
      if(deconPolicy){seedProvenance=new Uint8Array(occlusion.length);for(let i=0;i<occlusion.length;i++){if(recovery?.added?.[i]&&matteBeforeRecovery[i]<128&&coarse[i]<224)seedProvenance[i]=3;else if(matteBeforeRecovery[i]>=128)seedProvenance[i]=1;else if(coarse[i]>=224)seedProvenance[i]=2;}}
      fine=null;compositeSource=source;
      if(fineMode&&source){
        baseLightOcclusion.set(protection.merged);
        const conservativeStats=protection.stats;
        fine=buildFineOcclusion({coarse,refined:occlusion,rug,coverage,rgba:source.data,width,height,sourceWidth:sourceSize?.width||scene.image.width||width,sourceHeight:sourceSize?.height||scene.image.height||height,...(halo?{halo,lowConfidence:haloLowConfidence}:{}),...(deconPolicy?{deconPolicy,seedProvenance}:{})});
        let fp=fine;
        if(sourceTraced.length)fp=mergeSourceTracedOcclusion(fine,{traced:tracedRaster,coverage,refined:occlusion,count:sourceTraced.length});
        fp.stats.conservativeReference={additionalPreservedRatio:conservativeStats.additionalPreservedRatio,preservedOriginalRatio:conservativeStats.preservedOriginalRatio,ms:conservativeStats.ms};
        // Certain object pixels keep the exact master-source RGB; only mixed edge pixels are decontaminated.
        const plate=fine.decontaminated;
        if(plate){for(let i=0;i<fp.confirmed.length;i++)if(fp.confirmed[i]>=250){const p=4*i;plate[p]=source.data[p];plate[p+1]=source.data[p+1];plate[p+2]=source.data[p+2];plate[p+3]=source.data[p+3];}
          compositeSource=new ImageData(plate,width,height);}
        protection={...fp,stats:fp.stats};
        hasOcclusion=hasOcclusion||protection.merged.some(v=>v>0);
      }
      Object.assign(protection.stats,{rugCount:rugs.length,closedRugHoles:rugs.reduce((n,o)=>n+(o.holes?.length||0),0),rugConfidenceUnknown:rugs.filter(o=>o.confidence==null).length,policy:'Preserve complete existing rug outlines; no calibrated semantic confidence',preparationMs:performance.now()-occlusionStarted});
      // DEV diagnostics (Occlusion Halo V1 trace): the exact inputs of the edge policies, kept by reference.
      occlusionInputs={coarse,refined:new Uint8ClampedArray(occlusion),rug,lowConfidence,recovered:recovery?.added||null,seedProvenance};
      protectionBuilds++;baseOcclusion.set(protection.merged);
      confirmedMask.set(protection.confirmed);uncertainMask.set(protection.uncertain);contactMask.set(protection.contact);
      occlusionSignature = nextOcclusionSignature;
    }


    occlusion.set(baseOcclusion);
    if(separateLight)lightOcclusion.set(baseLightOcclusion);
    if(protection){confirmedMask.set(protection.confirmed);uncertainMask.set(protection.uncertain);contactMask.set(protection.contact);}
    const additions = strokes.filter(stroke => stroke.mode === 'add');
    if (additions.length) {
      ctx.clearRect(0, 0, width, height);
      let x0 = width, y0 = height, x1 = 0, y1 = 0;
      for (const stroke of additions) {
        paintStroke(stroke);
        for (const point of stroke.points) {
          x0 = Math.min(x0, point.x * width - stroke.radius - 1);
          y0 = Math.min(y0, point.y * height - stroke.radius - 1);
          x1 = Math.max(x1, point.x * width + stroke.radius + 1);
          y1 = Math.max(y1, point.y * height + stroke.radius + 1);
        }
      }
      x0 = Math.max(0, Math.floor(x0)); y0 = Math.max(0, Math.floor(y0));
      x1 = Math.min(width, Math.ceil(x1)); y1 = Math.min(height, Math.ceil(y1));
      if (x1 > x0 && y1 > y0) {
        const stride = x1 - x0;
        const alpha = ctx.getImageData(x0, y0, stride, y1 - y0).data;
        for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) {
          const i = y * width + x, p = ((y - y0) * stride + x - x0) * 4 + 3;
          const keep=1-alpha[p]/255;occlusion[i]=Math.round(baseOcclusion[i]*keep);if(separateLight)lightOcclusion[i]=Math.round(baseLightOcclusion[i]*keep);confirmedMask[i]=Math.round(confirmedMask[i]*keep);uncertainMask[i]=Math.round(uncertainMask[i]*keep);contactMask[i]=Math.round(contactMask[i]*keep);
        }
      }
    }

    // Lighting coverage: identical to the Conservative policy even when Fine Occlusion is on.
    const lightMask=(fineMode&&fine)||halo?lightOcclusion:occlusion;
    for (let i=0;i<coverage.length;i++) {
      visibleCoverage[i] = Math.round(coverage[i] * (1-lightMask[i]/255));
    }
    // Conservative preservation uses source RGB directly, including mixed pixels.
    // Fine Occlusion V1 (flag) replaces only mixed UNKNOWN_EDGE pixels by a local object colour.
    if(!(fineMode&&fine))compositeSource = source;
    dirty = false;
  }

  const ensure = () => {
    if (dirty) rebuild();
  };

  return {
    width,
    height,

    get compositeSource() { ensure(); return compositeSource; },
    get confirmedOccluderMask(){ensure();return confirmedMask;},
    get uncertainOccluderMask(){ensure();return uncertainMask;},
    get contactProtectionMask(){ensure();return contactMask;},
    get occlusionComplexity(){ensure();return protection?.complexity||null;},
    /** DEV: inputs of the Conservative/Fine edge policies (polygon raster, refined matte, rugs, low confidence). */
    get occlusionInputs(){ensure();return occlusionInputs;},
    /** Seed Recovery diagnostics; null when the flag is off. */
    get seedRecovery(){ensure();return recovery?{baseSeed,added:recovery.added,rejected:recovery.rejected,endpoints:recovery.endpoints,stats:recovery.stats}:null;},
    get occlusionMode(){ensure();return fineMode&&fine?'fine-occlusion-v1':'conservative';},
    get seedDecontamination(){ensure();return deconPolicy&&fine?{policy:'v1',classes:fine.deconClass,stats:fine.stats.seedDecontamination}:null;},
    get occlusionHalo(){ensure();return halo?{policy:'v1',mode:fineMode&&fine?'fine':'conservative',stats:protection?.stats?.halo||null}:null;},
    /** Fine Occlusion diagnostics (trimap, thickness, affinities, components); null when the flag is off. */
    get fineOcclusion(){ensure();return fineMode&&fine?{seed:fine.seed,trimap:fine.trimap,thickness:fine.thickness,fgAffinity:fine.fgAffinity,floorAffinity:fine.floorAffinity,component:fine.component,components:fine.components,stats:protection.stats}:null;},
    /** Lighting inputs stay those of the Conservative policy (frozen lighting). */
    get lightingOcclusion(){ensure();if(!hasOcclusion)return null;return (fineMode&&fine)||halo?lightOcclusion:occlusion;},
    get lightingSource(){ensure();return source;},
    get occlusionSafety(){ensure();return {...protection?.stats,builds:protectionBuilds,manualOverrides:strokes.some(s=>s.mode==='add'),areaStatistics:'automatic photo masks before explicit Add overrides'};},
    get refinement() { ensure(); return {...refinement}; },
    get labels() {
      ensure();
      return labels;
    },
    get coverage() {
      ensure();
      return coverage;
    },
    get effectiveCoverage() {
      ensure();
      return visibleCoverage;
    },
    get occlusion() {
      ensure();
      return hasOcclusion ? occlusion : null;
    },
    /** Boîte englobante d'une zone, ou de toutes si aucun id n'est donné. */
    box(zoneId) {
      ensure();
      return zoneId ? boxes.get(zoneId) || null : unionBox;
    },

    /**
     * Déclare une zone apparue après coup — l'utilisateur qui ajoute un second
     * sol sur sa photo, ou un service d'analyse qui en renvoie un de plus.
     * Sans cela la zone existerait dans la scène mais n'aurait aucun contour.
     */
    registerZone(zone) {
      if (polygons.has(zone.id)) return;
      polygons.set(zone.id, zonePolygon(zone).map((p) => ({ ...p })));
      dirty = true;
    },
    removeZone(zoneId) {
      polygons.delete(zoneId);
      strokes = strokes.filter((stroke) => stroke.zoneId !== zoneId);
      dirty = true;
    },

    getPolygon(zoneId) {
      const polygon = polygons.get(zoneId);
      return polygon ? polygon.map((p) => ({ ...p })) : [];
    },
    setPolygon(zoneId, points) {
      polygons.set(zoneId, points.map((p) => ({ ...p })));
      dirty = true;
    },
    /** Ajoute un point sur le segment le plus proche du clic. */
    insertPointNear(zoneId, point) {
      const polygon = polygons.get(zoneId);
      if (!polygon || polygon.length < 2) return -1;
      let best = 0;
      let bestDist = Infinity;
      for (let i = 0; i < polygon.length; i += 1) {
        const a = polygon[i];
        const b = polygon[(i + 1) % polygon.length];
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const len2 = dx * dx + dy * dy;
        const t = len2 ? Math.max(0, Math.min(1, ((point.x - a.x) * dx + (point.y - a.y) * dy) / len2)) : 0;
        const d = Math.hypot(point.x - (a.x + t * dx), point.y - (a.y + t * dy));
        if (d < bestDist) {
          bestDist = d;
          best = i;
        }
      }
      polygon.splice(best + 1, 0, { ...point });
      dirty = true;
      return best + 1;
    },
    removePoint(zoneId, index) {
      const polygon = polygons.get(zoneId);
      if (!polygon || polygon.length <= 3 || !polygon[index]) return false;
      polygon.splice(index, 1);
      dirty = true;
      return true;
    },
    movePoint(zoneId, index, point) {
      const polygon = polygons.get(zoneId);
      if (!polygon || !polygon[index]) return;
      polygon[index] = { ...point };
      dirty = true;
    },

    /* Retouches au pinceau : elles appartiennent à une zone, puisqu'un pixel
       de sol a besoin d'un plan de perspective pour être peint. */
    beginStroke(zoneId, mode, radius, point) {
      redoStack = [];
      strokes.push({ zoneId, mode, radius, points: [point] });
      if (strokes.length > MAX_HISTORY) strokes = strokes.slice(-MAX_HISTORY);
      dirty = true;
    },
    extendStroke(point) {
      const stroke = strokes[strokes.length - 1];
      if (!stroke) return;
      stroke.points.push(point);
      dirty = true;
    },
    undo() {
      if (!strokes.length) return false;
      redoStack.push(strokes.pop());
      dirty = true;
      return true;
    },
    redo() {
      if (!redoStack.length) return false;
      strokes.push(redoStack.pop());
      dirty = true;
      return true;
    },
    clearStrokes() {
      strokes = [];
      redoStack = [];
      dirty = true;
    },
    snapshotEdits(){return {polygons:[...polygons].map(([id,p])=>[id,p.map(q=>({...q}))]),strokes:strokes.map(s=>({...s,radius:s.radius/Math.max(width,height),points:s.points.map(p=>({...p}))})),redo:redoStack.map(s=>({...s,radius:s.radius/Math.max(width,height),points:s.points.map(p=>({...p}))}))};},
    restoreEdits(saved){if(!saved)return;for(const[id,p]of saved.polygons)polygons.set(id,p.map(q=>({...q})));strokes=saved.strokes.map(s=>({...s,radius:s.radius*Math.max(width,height),points:s.points.map(p=>({...p}))}));redoStack=(saved.redo||[]).map(s=>({...s,radius:s.radius*Math.max(width,height),points:s.points.map(p=>({...p}))}));dirty=true;},
    canUndo: () => strokes.length > 0,
    canRedo: () => redoStack.length > 0,
    hasStrokes: () => strokes.length > 0,

    invalidate() {
      dirty = true;
    },
  };
}
