/** Render A..E (+ audit variants) from frozen inputs. Repo root:
 *   PPAI_PLAYWRIGHT_CORE=<playwright-core> node experiments/renderer-realism-v1/run-variants.mjs
 * Static files from the existing local server 127.0.0.1:8896. No /v1 call is possible.
 */
import fs from 'node:fs';import crypto from 'node:crypto';import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const base='http://127.0.0.1:8896',root='review/renderer-realism-v1';
const SCENES=['test-salon','bureau-vide','salle-a-manger','premibel-chambre'],VARIANTS=['A','B','C','D','E'],AUDIT=['raw','current-no-tint','B-no-exposure','E-relief'];
const PRODUCTS=['CHENF39031','CHENF36014','CHENF36015','BTRPF39009','POINF36005'];
const sha=b=>crypto.createHash('sha256').update(b).digest('hex').slice(0,16);
const browser=await chromium.launch({channel:'chrome',headless:true,args:['--use-angle=d3d11','--enable-gpu']});
const report={};
try{
 const p=await browser.newPage({viewport:{width:1600,height:1100}});p.setDefaultTimeout(120000);const errors=[],requests=[];
 p.on('pageerror',e=>errors.push(e.message));
 await p.route('**/*',r=>{const u=new URL(r.request().url());if(u.origin!==base)return r.abort();requests.push(u.pathname);return r.continue();});
 await p.goto(base+'/experiments/renderer-realism-v1/harness.html');await p.waitForFunction(()=>window.ready);
 for(const s of SCENES){
  const out=`${root}/${s}/variants`;fs.mkdirSync(out,{recursive:true});
  const load=await p.evaluate(id=>window.load(id),s);
  const prod=await p.evaluate(id=>window.setProduct(id),'CHENF39031');
  const rows={};
  for(const v of [...VARIANTS,...AUDIT]){const res=await p.evaluate(v=>window.render(v),v);const buf=Buffer.from(res.png,'base64');fs.writeFileSync(`${out}/${v}.png`,buf);rows[v]={drawMs:res.drawMs,exposure:res.exposure,geometryHash:sha(res.geom),errors:res.errors};}
  // Product-change cache: 5 switches, photo maps NOT re-uploaded, nothing recomputed.
  const before=requests.length,switches=[];
  for(const pid of PRODUCTS){const up=await p.evaluate(id=>window.setProduct(id),pid);const res=await p.evaluate(()=>window.render('E'));switches.push({pid,uploadMs:up.uploadMs,albedoStatsMs:up.albedoStatsMs,drawMs:res.drawMs,exposure:res.exposure});if(pid!=='CHENF39031')fs.writeFileSync(`${out}/E-${pid}.png`,Buffer.from(res.png,'base64'));}
  const fetched=requests.slice(before).filter(x=>!x.includes('/albedos/'));
  const hashes={floorMask:sha(fs.readFileSync(`${root}/${s}/inputs/floor.png`)),occluderMask:sha(fs.readFileSync(`${root}/${s}/inputs/occ.png`)),photo:sha(fs.readFileSync(`${root}/${s}/inputs/photo.png`))};
  report[s]={load,firstProduct:prod,variants:rows,inputHashes:hashes,productSwitches:switches,nonProductFetchesDuringSwitches:fetched};
  console.log(s,JSON.stringify({upload:Math.round(load.uploadMs),geom:[...new Set(VARIANTS.map(v=>rows[v].geometryHash))],exp:rows.B.exposure,draw:rows.E.drawMs,sw:switches.map(x=>Math.round(x.uploadMs+x.drawMs)),fetched}));
 }
 report.pageErrors=errors;
 fs.writeFileSync(`${root}/variants-report.json`,JSON.stringify(report,null,2));
}finally{await browser.close();}
