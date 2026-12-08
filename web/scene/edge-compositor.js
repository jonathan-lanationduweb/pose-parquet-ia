/** Optional edge-only image-space pass. Straight sRGB storage; linear-light mixing.
 * No camera, material, lighting estimation, model, or implicit scene activation.
 */
export const EDGE_FRAGMENT = `#version 300 es
precision highp float;
in vec2 uv;
out vec4 outColor;
uniform sampler2D uCurrent,uFloor,uForeground,uActive,uContact;
uniform bool uLinear;
vec3 decodeRGB(vec3 c){return mix(c/12.92,pow((c+.055)/1.055,vec3(2.4)),step(vec3(.04045),c));}
vec3 encodeRGB(vec3 c){c=clamp(c,0.,1.);return mix(12.92*c,1.055*pow(c,vec3(1./2.4))-.055,step(vec3(.0031308),c));}
void main(){
 vec3 current=texture(uCurrent,uv).rgb;
 if(texture(uActive,uv).r<.5){outColor=vec4(current,1.);return;}
 vec4 foreground=texture(uForeground,uv); // straight RGB, alpha stored independently at upload
 vec3 wood=texture(uFloor,uv).rgb;
 // V4 contact shadow: only the new floor is darkened; object colour is untouched.
 wood*=1.-.45*.45*texture(uContact,uv).r;
 vec3 result=uLinear?encodeRGB(mix(decodeRGB(wood),decodeRGB(foreground.rgb),foreground.a)):
                    mix(wood,foreground.rgb,foreground.a);
 outColor=vec4(result,1.);
}`;

const VERTEX=`#version 300 es
in vec2 p;out vec2 uv;void main(){uv=vec2(p.x,1.-p.y);gl_Position=vec4(p*2.-1.,0.,1.);}`;
const decode=v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4;
const encode=v=>255*(v<=.0031308?12.92*v:1.055*Math.max(0,v)**(1/2.4)-.055);

/** Reference fallback, same straight convention and V4 floor-only contact order. */
export function compositeEdgePixels({current,floor,foreground,active,contact,linear=true}){
 const out=new Uint8ClampedArray(current);
 for(let i=0;i<active.length;i++)if(active[i]>=128){
  const a=foreground[4*i+3]/255,shadow=1-.45*.45*contact[i]/255;
  for(let k=0;k<3;k++){
   const f=foreground[4*i+k]/255,b=floor[4*i+k]/255*shadow;
   out[4*i+k]=linear?Math.round(encode(a*decode(f)+(1-a)*decode(b))):Math.round(255*(a*f+(1-a)*b));
  }
  out[4*i+3]=255;
 }
 return out;
}

/** Explicit photo cache. Product changes upload only the two rendered frames. */
export function createEdgeCompositor(width,height){
 const canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;
 const gl=canvas.getContext('webgl2',{alpha:false,antialias:false,premultipliedAlpha:false,preserveDrawingBuffer:true});
 if(!gl)return null;
 const compile=(type,code)=>{const shader=gl.createShader(type);gl.shaderSource(shader,code);gl.compileShader(shader);if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader));return shader;};
 const program=gl.createProgram(),vertex=compile(gl.VERTEX_SHADER,VERTEX),fragment=compile(gl.FRAGMENT_SHADER,EDGE_FRAGMENT);
 gl.attachShader(program,vertex);gl.attachShader(program,fragment);gl.linkProgram(program);
 gl.deleteShader(vertex);gl.deleteShader(fragment);
 if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
 gl.useProgram(program);gl.disable(gl.BLEND);gl.pixelStorei(gl.UNPACK_ALIGNMENT,1);
 gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,false);
 const buffer=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buffer);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([0,0,1,0,0,1,1,1]),gl.STATIC_DRAW);
 const pos=gl.getAttribLocation(program,'p');gl.enableVertexAttribArray(pos);gl.vertexAttribPointer(pos,2,gl.FLOAT,false,0,0);
 const names=['uCurrent','uFloor','uForeground','uActive','uContact'];
 const textures=names.map((name,unit)=>{const t=gl.createTexture();gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(gl.TEXTURE_2D,t);for(const v of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,v,gl.NEAREST);for(const v of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,v,gl.CLAMP_TO_EDGE);gl.uniform1i(gl.getUniformLocation(program,name),unit);return t;});
 const upload=(unit,data,single=false)=>{gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(gl.TEXTURE_2D,textures[unit]);gl.texImage2D(gl.TEXTURE_2D,0,single?gl.R8:gl.RGBA8,width,height,0,single?gl.RED:gl.RGBA,gl.UNSIGNED_BYTE,data);};
 let cached=null,uploads=0,lastUploadMs=0;
 return {
  canvas,
  setPhotoEdges(edge){
   if(cached===edge)return false;
   if(edge.active.length!==width*height||edge.foreground.length!==width*height*4||edge.contact.length!==width*height)throw Error('Source edge dimensions differ');
   const start=performance.now();upload(2,edge.foreground);upload(3,edge.active,true);upload(4,edge.contact,true);
   // Benchmark completion includes driver work. This sync is photo-once, never per product.
   gl.finish();lastUploadMs=performance.now()-start;cached=edge;uploads++;return true;
  },
  draw(current,floor,{linear=true}={}){
   if(!cached)throw Error('Install photo edges first');
   if(current.length!==width*height*4||floor.length!==width*height*4)throw Error('Frame dimensions differ');
   upload(0,current);upload(1,floor);gl.uniform1i(gl.getUniformLocation(program,'uLinear'),linear?1:0);
   gl.viewport(0,0,width,height);gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
   return canvas;
  },
  get stats(){return {photoUploads:uploads,photoGpuUploadMs:lastUploadMs,straightAlpha:true,colourStorage:'sRGB RGBA8',blend:'linear RGB',maxGlError:gl.getError()};},
  destroy(){for(const t of textures)gl.deleteTexture(t);gl.deleteBuffer(buffer);gl.deleteProgram(program);},
 };
}
