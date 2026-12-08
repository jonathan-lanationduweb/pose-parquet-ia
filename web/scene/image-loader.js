/**
 * Chargement des images du visualiseur : pièces d'exemple et photos importées.
 *
 * Les photos importées ne quittent jamais le navigateur : elles sont lues via
 * URL.createObjectURL, redimensionnées si nécessaire, puis dessinées dans un
 * canevas local. Aucun envoi réseau.
 */

import {rasterSize} from './render-resolution.js';
export const ACCEPTED = ['image/jpeg', 'image/png', 'image/webp'];
/** Keep the decoded original. Analysis pixels are never used as the master. */
export function loadImage(src) {
 return new Promise((resolve,reject)=>{const img=new Image();img.decoding='async';img.onload=()=>resolve(prepare(img));img.onerror=()=>reject(Error('Image illisible'));img.src=src;});
}
export function resizePrepared(prepared,request={}){
 const original=prepared.original||prepared.canvas,sourceWidth=prepared.sourceWidth||original.naturalWidth||prepared.width,sourceHeight=prepared.sourceHeight||original.naturalHeight||prepared.height;
 const size=rasterSize(sourceWidth,sourceHeight,request),canvas=document.createElement('canvas');canvas.width=size.width;canvas.height=size.height;
 const ctx=canvas.getContext('2d',{willReadFrequently:true,colorSpace:'srgb'});ctx.imageSmoothingEnabled=true;ctx.imageSmoothingQuality='high';ctx.drawImage(original,0,0,size.width,size.height);
 return {canvas,width:size.width,height:size.height,sourceWidth,sourceHeight,original,resamplingPasses:size.ratio<1?1:0,colorSpace:'srgb',format:'RGBA8',sourceLimited:size.sourceLimited};
}
export function prepare(img){
 const sw=img.naturalWidth||img.width,sh=img.naturalHeight||img.height,dpr=typeof window==='undefined'?1:Math.min(3,window.devicePixelRatio||1);
 // Retain native small photographs. Large originals are sampled once for this view.
 const native=Math.max(sw,sh)<=2048;
 const vw=typeof window==='undefined'?sw:window.innerWidth,vh=typeof window==='undefined'?sh:window.innerHeight;
 const fit=Math.min(1,vw*dpr/sw,vh*dpr/sh);
 return resizePrepared({original:img,sourceWidth:sw,sourceHeight:sh},{pixelWidth:native?sw:sw*fit,pixelHeight:native?sh:sh*fit});
}

/**
 * Lit un fichier choisi par l'utilisateur.
 * @param {File} file
 * @returns {Promise<{canvas:HTMLCanvasElement,width:number,height:number,name:string}>}
 */
export async function loadFile(file) {
  if (!file) throw new Error('Aucun fichier');
  const type = (file.type || '').toLowerCase();
  if (!ACCEPTED.includes(type)) {
    throw new Error('Format non pris en charge. Utilisez un JPG, un PNG ou un WebP.');
  }
  if (file.size > 20 * 1024 * 1024) {
    throw new Error('Photo trop lourde (20 Mo maximum).');
  }

  const url = URL.createObjectURL(file);
  try {
    const prepared = await loadImage(url);
    return { ...prepared, name: file.name };
  } finally {
    URL.revokeObjectURL(url);
  }
}
