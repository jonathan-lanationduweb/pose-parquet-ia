/* Conserver ma photo pour mon devis — uniquement si le serveur l'a activé, et seulement après
   une case cochée par le visiteur (décochée par défaut). Rien n'est envoyé sans ce geste.
   Le navigateur garde le code et la clé de suppression (jamais la photo) pour pouvoir supprimer. */
const API='/v1/kept-photos',LOCAL='pp-kept-photos';
const fmt=ts=>new Date(ts*1000).toLocaleDateString('fr-FR',{day:'numeric',month:'long',year:'numeric'});
function readKept(){try{const now=Date.now()/1000;const list=JSON.parse(localStorage.getItem(LOCAL)||'[]');
 return Array.isArray(list)?list.filter(x=>x&&/^PQ-[A-Z0-9]{4}-[A-Z0-9]{4}$/.test(x.reference)&&typeof x.deleteKey==='string'&&x.expiresAt>now).slice(-20):[];}catch{return[];}}
function writeKept(list){try{localStorage.setItem(LOCAL,JSON.stringify(list.slice(-20)));}catch{}}
async function detail(r){try{const d=await r.json();return typeof d?.detail==='string'?d.detail:typeof d?.detail?.message==='string'?d.detail.message:null;}catch{return null;}}

export async function installKeepPhoto(c){
 if(!c)return;
 let config;try{const r=await fetch(API+'/config',{cache:'no-store',redirect:'error',credentials:'same-origin'});config=r.ok?await r.json():null;}catch{config=null;}
 if(!config?.enabled||typeof config.consentText!=='string')return;

 const d=document.createElement('dialog');d.id='keepPhoto';d.className='pp-dialog';d.setAttribute('aria-labelledby','keepPhotoTitle');
 const close=document.createElement('button');close.type='button';close.className='pp-close';close.textContent='Fermer';close.onclick=()=>d.close();
 const h=document.createElement('h2');h.id='keepPhotoTitle';h.textContent='Conserver ma photo pour mon devis';
 const intro=document.createElement('p');intro.textContent='Par défaut, votre photo n’est jamais conservée. Si vous le souhaitez, le magasin peut la garder pour préparer votre devis : vous recevrez un code à lui donner.';
 const label=document.createElement('label');label.style.cssText='display:flex;gap:10px;align-items:flex-start;margin:12px 0;cursor:pointer';
 const box=document.createElement('input');box.type='checkbox';box.id='keepConsent';box.style.cssText='width:22px;height:22px;flex:none;margin-top:2px';
 const text=document.createElement('span');text.textContent=config.consentText;label.append(box,text);
 const send=document.createElement('button');send.type='button';send.id='keepSend';send.textContent='Conserver ma photo';send.disabled=true;
 const status=document.createElement('p');status.setAttribute('role','status');status.id='keepStatus';
 const mine=document.createElement('div');mine.id='keepMine';
 d.append(close,h,intro,label,send,status,mine);document.body.append(d);
 box.onchange=()=>{send.disabled=!box.checked;};

 function paintMine(){
  mine.replaceChildren();const list=readKept();if(!list.length)return;
  const t=document.createElement('h3');t.textContent='Vos photos conservées sur cet appareil';mine.append(t);
  for(const k of list){
   const row=document.createElement('p');row.textContent=`Code ${k.reference} — supprimée automatiquement le ${fmt(k.expiresAt)}. `;
   const del=document.createElement('button');del.type='button';del.textContent='Supprimer maintenant';del.setAttribute('aria-label','Supprimer la photo '+k.reference);
   del.onclick=async()=>{del.disabled=true;
    try{const r=await fetch(`${API}/${encodeURIComponent(k.reference)}`,{method:'DELETE',headers:{'X-Delete-Key':k.deleteKey},redirect:'error',credentials:'same-origin'});
     if(r.status===204||r.status===404){writeKept(readKept().filter(x=>x.reference!==k.reference));status.textContent=`Photo ${k.reference} supprimée.`;paintMine();}
     else{status.textContent=(await detail(r))||'Suppression impossible. Réessayez.';del.disabled=false;}}
    catch{status.textContent='Connexion impossible. Réessayez.';del.disabled=false;}};
   row.append(del);mine.append(row);
  }
 }

 send.onclick=async()=>{
  const file=c.state.uploaded?.file;
  if(!box.checked||!file||c.state.source!=='uploaded'){status.textContent='Importez d’abord votre photo.';return;}
  send.disabled=true;status.textContent='Envoi de votre photo…';
  const form=new FormData();form.append('image',file,'photo');form.append('consent','oui');form.append('consentVersion',config.consentVersion);
  if(/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(c.state.productId||''))form.append('productId',c.state.productId);
  try{
   const r=await fetch(API,{method:'POST',body:form,redirect:'error',credentials:'same-origin'});
   if(r.status!==201){status.textContent=(await detail(r))||'Votre photo n’a pas pu être conservée.';send.disabled=!box.checked;return;}
   const k=await r.json();
   writeKept([...readKept(),{reference:k.reference,deleteKey:k.deleteKey,expiresAt:k.expiresAt}]);
   box.checked=false;send.disabled=true;
   status.textContent=`Photo conservée. Votre code : ${k.reference}. Donnez-le au magasin. Elle sera supprimée automatiquement le ${fmt(k.expiresAt)}.`;
   paintMine();
  }catch{status.textContent='Connexion impossible : votre photo n’a pas été conservée.';send.disabled=!box.checked;}
 };

 const open=document.createElement('button');open.type='button';open.id='keepPhotoOpen';open.textContent='Conserver ma photo pour mon devis';
 open.onclick=()=>{const more=document.getElementById('photoMore');if(more?.getAttribute('aria-expanded')==='true')more.click();box.checked=false;send.disabled=true;status.textContent='';paintMine();d.showModal();};
 const sync=()=>{open.hidden=!(c.state.source==='uploaded'&&c.state.uploaded?.file);};
 const attach=(tries=0)=>{const actions=document.getElementById('photoActions');
  if(!actions){if(tries<50)setTimeout(()=>attach(tries+1),100);return;}
  actions.appendChild(open);sync();document.getElementById('photoMore')?.addEventListener('click',sync);};
 attach();window.addEventListener('pp:journey',sync);
}
