/** Raster density is independent of the source camera, floor and ViewTransform. */
export const RENDER_LIMITS=Object.freeze({maxSide:4096,maxPixels:8_000_000});
export function rasterSize(sourceWidth,sourceHeight,{pixelWidth=sourceWidth,pixelHeight=sourceHeight,maxSide=RENDER_LIMITS.maxSide,maxPixels=RENDER_LIMITS.maxPixels}={}){
 if(!(sourceWidth>0&&sourceHeight>0))throw Error('Invalid source dimensions');
 const wanted=Math.max(pixelWidth/sourceWidth,pixelHeight/sourceHeight);
 const ratio=Math.min(1,Math.max(.01,wanted),maxSide/sourceWidth,maxSide/sourceHeight,Math.sqrt(maxPixels/(sourceWidth*sourceHeight)));
 return {width:Math.max(1,Math.floor(sourceWidth*ratio)),height:Math.max(1,Math.floor(sourceHeight*ratio)),sourceWidth,sourceHeight,ratio,sourceLimited:ratio>=.9999};
}
export function sourceZoomCeiling({sourceWidth,sourceHeight,imageWidth,imageHeight,coverScale,dpr=1,fitZoom=1,hardMax=5}){
 if(!(coverScale>0))return hardMax;
 return Math.max(fitZoom,Math.min(hardMax,Math.min(sourceWidth/imageWidth,sourceHeight/imageHeight)/(coverScale*Math.max(1,dpr))));
}
