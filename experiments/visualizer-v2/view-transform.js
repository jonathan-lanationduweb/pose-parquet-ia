/** A single source-pixel -> viewport CSS transform; no projection knowledge. */
export class ViewTransform {
  constructor(){this.zoom=1;this.pan=[0,0];this.fit=1;this.offset=[0,0];}
  resize(width,height,sourceWidth,sourceHeight){this.fit=Math.min(width/sourceWidth,height/sourceHeight);this.offset=[(width-sourceWidth*this.fit)/2,(height-sourceHeight*this.fit)/2];}
  get scale(){return this.fit*this.zoom;}
  toView([x,y]){return [x*this.scale+this.offset[0]+this.pan[0],y*this.scale+this.offset[1]+this.pan[1]];}
  toImage([x,y]){return [(x-this.offset[0]-this.pan[0])/this.scale,(y-this.offset[1]-this.pan[1])/this.scale];}
  zoomAt(next,pointer){const image=this.toImage(pointer);this.zoom=Math.max(1,Math.min(8,next));this.pan=pointer.map((v,i)=>v-this.offset[i]-image[i]*this.scale);}
  reset(){this.zoom=1;this.pan=[0,0];}
}
