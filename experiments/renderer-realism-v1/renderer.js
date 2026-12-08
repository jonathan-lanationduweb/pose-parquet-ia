/** EXPERIMENT renderer-realism-v1: copy of web/scene/projective-v2-core.js + opt-in photometric layers.
 * With every option off it must reproduce the product render. Geometry code is untouched.
 * Independent image-space WebGL2 renderer. Opaque output, straight input alpha.
 * No CameraModel, FloorPlane, scene solver, CPU warp or old compositor imports.
 */
const vertex=`#version 300 es
precision highp float;
const vec2 p[3]=vec2[3](vec2(-1,-1),vec2(3,-1),vec2(-1,3));
void main(){gl_Position=vec4(p[gl_VertexID],0,1);}`;
const fragment=`#version 300 es
precision highp float;
out vec4 color;
uniform sampler2D photo, floorMask, occluderMask, lighting, material, baseline, reflection, illumMap, contactMap, specMap, tintMap;
uniform bool useIllum, useContact, useSpec, useVariation, useRelief;
uniform float exposure, finishSpec, materialSeed, reliefStrength;
uniform int audit;
uniform float rowPhase[64];
uniform mat3 H_image_to_floor;
uniform vec2 resolution, sourceSize, translation, floorOffset, sourceBoard, chevron;
uniform vec3 illuminationTint;
uniform float finishGloss;
uniform float viewScale, materialScale, orientation, boardWidth, boardLength, chevronAngle;
uniform int mode, pattern;
uniform bool linearRGB, mipmap;
vec3 linearize(vec3 c){return mix(c/12.92,pow((c+.055)/1.055,vec3(2.4)),step(vec3(.04045),c));}
vec3 encode(vec3 c){c=max(c,vec3(0));return mix(c*12.92,1.055*pow(c,vec3(1./2.4))-.055,step(vec3(.0031308),c));}
float modulo(float x,float n){return mod(mod(x,n)+n,n);}
// Local board mapping follows the existing physical-pattern convention solely
// to sample the SAME frozen appearance tiles fairly; no old renderer runs here.
vec4 locateHerring(vec2 uv,float w,float l){
 float s=1.41421356*(uv.y-.5),d=1.41421356*(uv.x-.5),last=floor(s/(2.*l));
 for(int n=0;n<2;n++){
  float i=last-1.+float(n),sa=s-2.*i*l;
  float j=ceil((d-sa)/(2.*w)),q=(sa-d+2.*j*w)*.5,a=sa-q;
  if(a>=-1e-6&&a<l+1e-6&&q>=-1e-6&&q<w+1e-6)return vec4(i,j,0,1);
  j=floor((sa+d-2.*l)/(2.*w));a=(sa+d-2.*j*w)*.5-l;q=sa-l-a;
  if(a>=-1e-6&&a<w+1e-6&&q>=-1e-6&&q<l+1e-6)return vec4(i,j,1,1);
 }return vec4(0);
}
vec4 boardId=vec4(0);
float hash(vec3 p){p=fract(p*vec3(.1031,.1030,.0973));p+=dot(p,p.yxz+33.33);return fract((p.x+p.y)*p.z);}
vec2 appearanceUV(vec2 uv){
 float w=boardWidth/4.8,l=boardLength/4.8;
 if(pattern==1){float row=floor(uv.y/w),offset=-modulo(row,2.)*l*.5,col=floor((uv.x-offset)/l),sr=modulo(row,round(1./sourceBoard.x));float shift=(modulo(sr,3.)+modulo(sr,5.)*.13)*sourceBoard.y/3.;
  boardId=vec4(row,col,0,1);
  if(!useVariation)return vec2((col+fract((uv.x-offset)/l))*sourceBoard.y+shift,(sr+fract(uv.y/w))*sourceBoard.x);
  // Deterministic per board (board id + material seed): other source row, other offset, optional 180deg turn.
  float nRows=round(1./sourceBoard.x),h1=hash(vec3(row,col,materialSeed)),h2=hash(vec3(col,row,materialSeed+7.)),h3=hash(vec3(row+col,col-row,materialSeed+13.));
  float su=fract((uv.x-offset)/l),sv=fract(uv.y/w);if(h3>.5){su=1.-su;sv=1.-sv;}
  float srr=floor(h1*nRows),nCols=round(1./sourceBoard.y);
  // Snap to a WHOLE source board of that row (its joint phase is measured once per texture): no fake joint mid-board.
  return vec2((floor(h2*nCols)+su)*sourceBoard.y+rowPhase[int(min(srr,63.))],(srr+sv)*sourceBoard.x);}
 if(pattern==2){float column=2.*l*sin(chevronAngle),stepY=w/sin(chevronAngle),q=fract(uv.x/column),tri=1.-abs(q*2.-1.),base=tri*column/(2.*tan(chevronAngle)),sb=tri*chevron.x/(2.*tan(chevronAngle));return vec2(uv.x/column*chevron.x,(uv.y-base+column/(2.*tan(chevronAngle)))/stepY*chevron.y+sb-chevron.x/(2.*tan(chevronAngle)));}
 vec4 b=locateHerring(uv,w,l);boardId=vec4(b.x,b.y,b.z+2.,1);float s=1.41421356*(uv.y-.5)-2.*b.x*l,d=1.41421356*(uv.x-.5)-2.*b.y*w,a=(s+d)*.5,c=(s-d)*.5;
 if(b.z>.5){a=(a-l)/w*sourceBoard.x+sourceBoard.y;c=c/l*sourceBoard.y;}else{a=a/l*sourceBoard.y;c=c/w*sourceBoard.x;}
 return vec2(.5+(2.*b.y*sourceBoard.x+a-c)/1.41421356,.5+(2.*b.x*sourceBoard.y+a+c)/1.41421356);
}
void main(){
 vec2 pixel=vec2(gl_FragCoord.x,resolution.y-gl_FragCoord.y);
 vec2 imageXY=(pixel-translation)/viewScale;
 vec2 uv=imageXY/sourceSize;
 if(any(lessThan(uv,vec2(0)))||any(greaterThan(uv,vec2(1)))){color=vec4(.055,.065,.06,1);return;}
 vec3 original=texture(photo,uv).rgb;
 if(mode==1){color=vec4(original,1);return;}
 if(mode==2){color=vec4(texture(baseline,uv).rgb,1);return;}
 float floorAlpha=texture(floorMask,uv).r,occlusion=texture(occluderMask,uv).r;
 if(mode==4){color=vec4(mix(original,vec3(.15,.85,.6),floorAlpha*(1.-occlusion)*.6),1);return;}
 if(mode==5){vec3 light=texture(lighting,uv).rgb;float gain=(light.r*255.+light.g*65280.)/16384.;color=vec4(vec3(gain/1.8),1);return;}
 vec3 projective=H_image_to_floor*vec3(imageXY,1);
 if(abs(projective.z)<1e-7||floorAlpha<=0.){color=vec4(original,1);return;}
 vec2 floorUV=projective.xy/projective.z+floorOffset;
 float visible=floorAlpha*(1.-occlusion);
 if(mode==3){
  vec2 q=floorUV/.5,dist=abs(fract(q-.5)-.5)/max(fwidth(q),vec2(.0001));
  float line=1.-smoothstep(.5,1.35,min(dist.x,dist.y));
  color=vec4(mix(original,mix(vec3(.06,.18,.15),vec3(.24,1.,.67),line),visible*.68),1);return;
 }
 float c=cos(orientation),s=sin(orientation);
 vec2 m=mat2(c,s,-s,c)*floorUV/materialScale;
 vec2 base=m/4.8,mapped=appearanceUV(base);
 // Use continuous, pre-cell derivatives: no false huge LOD at board seams.
 vec2 dx=dFdx(base),dy=dFdy(base);
 vec3 wood=mipmap?textureGrad(material,mapped,dx,dy).rgb:textureLod(material,mapped,0.).rgb;
 vec4 light=texture(lighting,uv);
 float gain=(light.r*255.+light.g*65280.)/16384.;
 vec3 tint=illuminationTint;
 if(useIllum){vec4 il=texture(illumMap,uv);gain=exposure*(il.r*255.+il.g*65280.)/16384.;tint=vec3(1.)+(texture(tintMap,uv).rgb*255.-128.)/1280.;}
 if(useContact)gain*=texture(contactMap,uv).r;else gain*=1.-.50*light.b;
 vec3 albedo=linearize(wood);
 if(useVariation&&boardId.w>.5){float hb=hash(boardId.xyz+vec3(materialSeed,3.,11.)),hc=hash(boardId.zyx+vec3(5.,materialSeed,17.));albedo*=1.+.08*(hb-.5);albedo*=vec3(1.+.03*(hc-.5),1.,1.-.03*(hc-.5));}
 if(useRelief){vec3 w2=textureGrad(material,mapped+vec2(.0012,0.),dx,dy).rgb;float l0=dot(linearize(wood),vec3(.2126,.7152,.0722)),l1=dot(linearize(w2),vec3(.2126,.7152,.0722));albedo*=1.+clamp(reliefStrength*(l0-l1)/max(l0,.05),-.05,.05);}
 vec3 result;
 if(audit==1){color=vec4(encode(mix(linearize(original),albedo,visible)),1);return;}
 // Preserve highlight headroom for pale woods: gain must not clip away grain.
 if(linearRGB){vec3 lit=albedo*gain*tint/(vec3(1.)+albedo*max(gain-1.,0.));lit=mix(lit,vec3(.72),texture(reflection,uv).r*clamp(finishGloss,0.,1.)*.2);if(useSpec)lit+=texture(specMap,uv).r*.25*finishSpec;result=encode(mix(linearize(original),lit,visible));}
 else result=mix(original,wood*pow(gain,1./2.2),visible);
 color=vec4(clamp(result,0.,1.),1);
}`;

export class Renderer {
 constructor(canvas){
  this.canvas=canvas;const gl=this.gl=canvas.getContext('webgl2',{alpha:false,antialias:false,premultipliedAlpha:false,preserveDrawingBuffer:true});
  if(!gl)throw Error('WebGL2 indisponible : la photo reste visible.');
  const compile=(type,src)=>{const sh=gl.createShader(type);gl.shaderSource(sh,src);gl.compileShader(sh);if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(sh));return sh;};
  this.program=gl.createProgram();gl.attachShader(this.program,compile(gl.VERTEX_SHADER,vertex));gl.attachShader(this.program,compile(gl.FRAGMENT_SHADER,fragment));gl.linkProgram(this.program);if(!gl.getProgramParameter(this.program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(this.program));
  gl.useProgram(this.program);gl.bindVertexArray(gl.createVertexArray());
  this.ext=gl.getExtension('EXT_texture_filter_anisotropic');this.maxAnisotropy=this.ext?gl.getParameter(this.ext.MAX_TEXTURE_MAX_ANISOTROPY_EXT):1;
  this.maxSize=gl.getParameter(gl.MAX_TEXTURE_SIZE);this.maxRenderSize=Math.min(gl.getParameter(gl.MAX_RENDERBUFFER_SIZE),...gl.getParameter(gl.MAX_VIEWPORT_DIMS));this.textures=new Map();this.errors=[];this.draws=0;
 }
 loc(name){return this.gl.getUniformLocation(this.program,name);}
 texture(key,image,repeat=false){const gl=this.gl;if(image.width>this.maxSize||image.height>this.maxSize)throw Error('Texture trop grande pour ce GPU');const tex=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,tex);gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,false);gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,false);gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL,gl.NONE);gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA8,gl.RGBA,gl.UNSIGNED_BYTE,image);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,repeat?gl.REPEAT:gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,repeat?gl.REPEAT:gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,repeat?gl.LINEAR_MIPMAP_LINEAR:gl.LINEAR);if(repeat)gl.generateMipmap(gl.TEXTURE_2D);if(this.textures.has(key))gl.deleteTexture(this.textures.get(key));this.textures.set(key,tex);return tex;}
 draw(scene,product,view,state,width,height){
  const gl=this.gl;if(Math.max(width,height)>this.maxRenderSize)throw Error('Résolution de rendu non supportée par ce GPU');
  if(this.canvas.width!==width||this.canvas.height!==height){this.canvas.width=width;this.canvas.height=height;}gl.viewport(0,0,width,height);gl.useProgram(this.program);
  const f=(name,v)=>gl.uniform1f(this.loc(name),v),v2=(name,v)=>gl.uniform2fv(this.loc(name),v);
  const keys=['photo','floorMask','occluderMask','lighting','material','baseline','reflection','illumMap','contactMap','specMap','tintMap'];
  keys.forEach((key,i)=>{gl.activeTexture(gl.TEXTURE0+i);const tex=this.textures.get(key==='material'?(product.textureKey||product.id):key==='baseline'?'baseline-'+product.id:key);gl.bindTexture(gl.TEXTURE_2D,tex);gl.uniform1i(this.loc(key),i);if(key==='material'){gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,state.mipmap?gl.LINEAR_MIPMAP_LINEAR:gl.LINEAR);if(this.ext)gl.texParameterf(gl.TEXTURE_2D,this.ext.TEXTURE_MAX_ANISOTROPY_EXT,Math.min(state.anisotropy,this.maxAnisotropy));}});
  const H=scene.H_image_to_floor;gl.uniformMatrix3fv(this.loc('H_image_to_floor'),false,[H[0],H[3],H[6],H[1],H[4],H[7],H[2],H[5],H[8]]);
  v2('resolution',[width,height]);v2('sourceSize',[scene.width,scene.height]);v2('translation',view.translation);v2('floorOffset',scene.floorOffset.map((v,i)=>v+(scene.patternOffset?.[i]||0)));v2('sourceBoard',[product.sourceW,product.sourceL]);v2('chevron',[product.period?.colonne||1,product.period?.pas||1]);
  gl.uniform3fv(this.loc('illuminationTint'),state.lightTint||[1,1,1]);
  f('finishGloss',state.finishGloss||0);f('viewScale',view.scale);f('materialScale',state.materialScale);f('orientation',(state.orientation+(scene.baseOrientation||0))*Math.PI/180);f('boardWidth',state.widthM);f('boardLength',state.lengthM);f('chevronAngle',state.chevronAngle*Math.PI/180);
  const b=(n,v)=>gl.uniform1i(this.loc(n),v?1:0);b('useIllum',state.useIllum);b('useContact',state.useContact);b('useSpec',state.useSpec);b('useVariation',state.useVariation);b('useRelief',state.useRelief);f('exposure',state.exposure??1);f('finishSpec',state.finishSpec??0);f('materialSeed',state.materialSeed??0);f('reliefStrength',state.reliefStrength??0);gl.uniform1i(this.loc('audit'),state.audit||0);if(state.rowPhase)gl.uniform1fv(this.loc('rowPhase'),Float32Array.from({length:64},(_,i)=>state.rowPhase[i]||0));
  gl.uniform1i(this.loc('pattern'),state.pattern);gl.uniform1i(this.loc('mode'),state.mode);gl.uniform1i(this.loc('linearRGB'),state.linearRGB);gl.uniform1i(this.loc('mipmap'),state.mipmap);
  gl.drawArrays(gl.TRIANGLES,0,3);this.draws++;const err=gl.getError();if(err!==gl.NO_ERROR){this.errors.push(err);throw Error('WebGL error '+err);}
 }
}
