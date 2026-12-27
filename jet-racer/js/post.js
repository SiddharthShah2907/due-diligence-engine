// Frame pipeline: scene -> volumetrics (clouds + mist, half res) -> temporal filter -> composite
// with aerial perspective -> effects -> motion blur -> bloom -> grade + tone map -> FXAA.
'use strict';
(function () {
  const { COMMON } = J.glsl, V3 = THREE.Vector3;
  const VIEW = /* glsl */`in vec2 vUv; uniform sampler2D uDepth; uniform vec2 uRes,uNF; uniform vec3 uFwd,uRight,uUp; uniform vec2 uTan; uniform float uFrame;
  float linZ(vec2 uv){ float d=textureLod(uDepth,uv,0.).x; return uNF.x*uNF.y/(uNF.y-d*(uNF.y-uNF.x)); }
  vec3 viewRay(vec2 uv){ vec2 n=uv*2.-1.; return uFwd+uRight*(n.x*uTan.x)+uUp*(n.y*uTan.y); }
  const float AERIAL=2.4; const float HM=900.;`;

  const VOLUME = COMMON + VIEW + /* glsl */`
  uniform int uSteps; const float NOISE_LO=.44,NOISE_HI=.70; /* measured 5th-95th percentile of the shape noise */ layout(location=0) out vec4 o; layout(location=1) out vec4 oz;
  float remap(float v,float a,float b){ return sat((v-a)/max(b-a,1e-4)); }
  float cloudDensity(vec3 p,bool fine){
    float h=(p.y-uCloud.x)/(uCloud.y-uCloud.x); if(h<0.||h>1.) return 0.;
    float cov=cloudCover(p.xz); if(cov<=0.) return 0.;
    float prof=smoothstep(0.,.10,h)*smoothstep(1.,.35,h/mix(.45,1.,cov)); vec3 w=p+vec3(uTime*11.,0.,uTime*5.);
    vec4 s=textureLod(uNoise3,w/vec3(2300.,1500.,2300.),0.); float sh=remap(s.r*.70+s.g*.30,NOISE_LO,NOISE_HI), th=1.-cov*prof*.95; float base=remap(sh,th,th+.34);
    if(base<=0.) return 0.;
    if(fine){ vec4 e=textureLod(uNoise3,(w+vec3(0.,uTime*-6.,0.))/430.,0.); float er=e.g*.55+e.b*.3+e.a*.15; base=remap(base,(1.-er)*.95*(1.-base*.62),1.); }
    return base*uCloud.w;
  }
  void main(){
    vec3 r=viewRay(vUv); float len=length(r); vec3 d=r/len; float z=0.; vec2 px=1./uRes;
    z=linZ(vUv); // beside a jet, look past its silhouette so the background's haze fills the edge pixels
    if(z<400.) for(int j=-1;j<=1;j++)for(int i=-1;i<=1;i++) z=max(z,linZ(vUv+vec2(i,j)*px*3.));
    bool sky=z>uNF.y*.97; float dist=sky?1e6:z*len;
    float jit=fract(ign(gl_FragCoord.xy)+uFrame*.61803399); float c=dot(d,uSun);
    // --- clouds
    vec3 C=vec3(0.); float T=1.,dc=0.,dw=0.; float y0=uCloud.x,y1=uCloud.y,t0,t1;
    if(abs(d.y)<1e-4){ t0=(uCam.y>y0&&uCam.y<y1)?0.:1e9; t1=1e9; } else { float a=(y0-uCam.y)/d.y,b=(y1-uCam.y)/d.y; t0=max(min(a,b),0.); t1=max(a,b); }
    t1=min(min(t1,dist),24000.);
    if(t1>t0){
      float ph0=mix(hgPhase(c,.80),hgPhase(c,-.25),.45), ph1=mix(hgPhase(c,.45),hgPhase(c,-.1),.5), ph2=1./(4.*PI);
      vec3 ambT=irradiance(vec3(0.,1.,0.))/PI, ambB=irradiance(vec3(0.,-1.,0.))/PI; const float SG=.026;
      float t=t0+(26.+t0*.03)*jit;
      for(int i=0;i<uSteps;i++){
        if(t>t1||T<.015) break; float dt=26.+t*.030; vec3 p=uCam+d*t; float cv=cloudCover(p.xz);
        if(cv<=0.){ t+=dt*1.7; continue; }
        float den=cloudDensity(p,t<9000.);
        if(den>.002){
          float od=0.,st=26.,q=0.; for(int k=0;k<5;k++){ q+=st; od+=cloudDensity(p+uSun*q,false)*st; st*=1.75; } od*=SG;
          float h=remap(p.y,y0,y1); float powder=1.-.55*exp(-od*2.2-den*2.);
          // Three scattering octaves approximate light bouncing inside the cloud.
          vec3 sun=uSunE*(ph0*exp(-od)+.55*ph1*exp(-od*.38)+.36*ph2*exp(-od*.12))*powder*mountainVis(p,60.);
          vec3 S=sun+mix(ambB,ambT,.35+.65*h)*.34; float ex=exp(-den*SG*dt);
          float f=exp(-t/11500.); vec3 far=skyAt(normalize(vec3(d.x,max(d.y,.01),d.z)),1.);
          C+=T*(1.-ex)*mix(far,S,f); dc+=t*T*(1.-ex); dw+=T*(1.-ex); T*=ex;
        }
        t+=dt;
      }
      T=mix(1.,T,smoothstep(1.,.985,T)); 
    }
    dc=dw>0.?dc/dw:1e6;
    // --- lit air: haze and sea mist, shadowed by the mountains (light shafts)
    vec3 F=vec3(0.); float mT=1.;
    if(!sky){
      float D=min(dist,16000.),prev=0.; vec3 od=vec3(0.); float pr=3./(16.*PI)*(1.+c*c),pm=hgPhase(c,.72)*.8+hgPhase(c,-.1)*.2; vec3 amb=irradiance(vec3(0.,1.,0.))/PI*.55;
      for(int i=0;i<18;i++){
        float q=(float(i)+jit)/18., t=D*q*q, dt=D*((float(i)+1.)*(float(i)+1.)-float(i*i))/324.; vec3 p=uCam+d*t;
        float y=max(p.y,0.),dr=exp(-y/8000.),dm=exp(-y/HM)*uHaze;
        float mist=exp(-y/55.)*smoothstep(.45,.75,textureLod(uNoise3,vec3(p.xz/1700.+uTime*.004,p.y/600.).xzy,0.).r)*1.6e-4;
        vec3 sr=BETA_R*dr*AERIAL,sm=vec3(BETA_M*dm*AERIAL+mist); vec3 Tr=exp(-od-(sr+sm)*dt*.5); od+=(sr+sm)*dt;
        float v=mountainVis(p,18.)*mix(1.,cloudShadow(p),.75);
        vec3 S=uSunE*v*(sr*pr+sm*pm)+(sr+sm)*amb; F+=S*Tr*dt*mT*(t>dc?T:1.); mT*=exp(-mist*dt);
      }
    }
    o=vec4(C*mT+F,T*mT); oz=vec4(mix(dc,min(dist,2e5),sky&&dw>.0?0.:T),z,0.,1.);
  }`;

  const TEMPORAL = COMMON + VIEW + /* glsl */`uniform sampler2D uCur,uAux,uHist; uniform mat4 uPrevVP; uniform float uKeep; out vec4 o;
  void main(){ vec4 c=texture(uCur,vUv); vec2 t=1./vec2(textureSize(uCur,0)); vec4 lo=c,hi=c,av=c;
    for(int y=-1;y<=1;y++)for(int x=-1;x<=1;x++){ if(x==0&&y==0) continue; vec4 s=texture(uCur,vUv+vec2(x,y)*t); lo=min(lo,s); hi=max(hi,s); av+=s; } av/=9.;
    float dist=texture(uAux,vUv).x; vec4 q=uPrevVP*vec4(uCam+normalize(viewRay(vUv))*min(dist,2e5),1.); vec2 p=q.xy/q.w*.5+.5;
    float k=(q.w<=0.||any(lessThan(p,vec2(0.)))||any(greaterThan(p,vec2(1.))))?0.:uKeep; vec4 pad=(hi-lo)*.25;
    o=mix(mix(c,av,.25),clamp(texture(uHist,p),lo-pad,hi+pad),k); o=max(o,vec4(0.)); if(any(isnan(o))) o=vec4(0.,0.,0.,1.); }`;

  const COMPOSITE = COMMON + VIEW + /* glsl */`uniform sampler2D uScene,uVol,uAux; out vec4 o;
  void main(){
    vec4 s=texture(uScene,vUv); vec3 r=viewRay(vUv); float len=length(r); vec3 d=r/len; float z=linZ(vUv),dist=z*len; bool sky=z>uNF.y*.97;
    // Depth-aware upsample keeps haze from leaking around ridgelines and jets.
    vec2 hs=vec2(textureSize(uVol,0)),q=vUv*hs-.5,b=floor(q),f=q-b; vec4 v=vec4(0.); float w=0.;
    for(int j=0;j<2;j++)for(int i=0;i<2;i++){ ivec2 c=clamp(ivec2(b)+ivec2(i,j),ivec2(0),ivec2(hs)-1); float zz=texelFetch(uAux,c,0).y;
      float k=(i==0?1.-f.x:f.x)*(j==0?1.-f.y:f.y)+.002; k/=.02+abs(zz-z)/z; v+=texelFetch(uVol,c,0)*k; w+=k; } v/=w;
    vec3 far=skyAt(normalize(vec3(d.x,max(d.y,.0015),d.z)),0.); vec3 col;
    if(s.a>.6){ vec3 X=exp(-(BETA_R+BETA_M*uHaze*exp(-max(uCam.y,0.)/HM))*AERIAL*dist); col=s.rgb*X+far*(1.-X); }
    else if(sky){ float c=dot(d,uSun); col=far+uSunE*26.*smoothstep(.99993,.999965,c)+uSunE*.05*pow(sat(c),900.); col=col*v.a+v.rgb; }
    else {
      float dy=d.y*dist, y=max(uCam.y,0.); float iR=exp(-y/8000.)*(abs(dy)<1.?1.:(1.-exp(-dy/8000.))/(dy/8000.))*dist, iM=exp(-y/HM)*(abs(dy)<1.?1.:(1.-exp(-dy/HM))/(dy/HM))*dist;
      col=s.rgb*exp(-(BETA_R*iR+BETA_M*uHaze*iM)*AERIAL)*v.a+v.rgb; col=mix(col,far,smoothstep(9000.,23000.,dist));
    }
    o=vec4(col,s.a);
  }`;

  const BLUR = COMMON + VIEW + /* glsl */`uniform sampler2D uSrc; uniform mat4 uPrevVP; uniform float uShutter,uRush; out vec4 o;
  void main(){ vec4 c=texture(uSrc,vUv); if(c.a>.6||uShutter<=0.){ o=c; return; }
    vec4 q=uPrevVP*vec4(uCam+viewRay(vUv)*linZ(vUv),1.); vec2 v=q.w>0.?(vUv-(q.xy/q.w*.5+.5))*uShutter:vec2(0.); vec2 e=vUv-.5; v+=e*dot(e,e)*uRush*.16;
    float l=length(v); v*=min(1.,.045/max(l,1e-5)); if(l<.0006){ o=c; return; }
    float j=fract(ign(gl_FragCoord.xy)+uFrame*.754877)-.5; vec3 s=c.rgb; float w=1.;
    for(int i=0;i<14;i++){ float t=(float(i)+.5+j)/14.-.5; vec4 x=textureLod(uSrc,vUv+v*t,0.); float k=1.-sat(x.a); s+=min(x.rgb,vec3(80.))*k; w+=k; }
    o=vec4(mix(s/w,c.rgb,sat(c.a)),c.a); }`;

  const DOWN = `precision highp float; in vec2 vUv; out vec4 o; uniform sampler2D uSrc; uniform float uFirst; vec3 S(vec2 d){ vec3 c=min(texture(uSrc,vUv+d/vec2(textureSize(uSrc,0))).rgb,vec3(200.)); return uFirst>.5?c/(1.+max(c.r,max(c.g,c.b))*.02):c; }
  void main(){ vec3 c=S(vec2(0.))*.125; c+=(S(vec2(-1.,-1.))+S(vec2(1.,-1.))+S(vec2(-1.,1.))+S(vec2(1.,1.)))*.125; c+=(S(vec2(-2.,0.))+S(vec2(2.,0.))+S(vec2(0.,-2.))+S(vec2(0.,2.)))*.0625; c+=(S(vec2(-2.,-2.))+S(vec2(2.,-2.))+S(vec2(-2.,2.))+S(vec2(2.,2.)))*.03125; if(any(isnan(c))) c=vec3(0.); o=vec4(c,1.); }`;
  const UP = `precision highp float; in vec2 vUv; out vec4 o; uniform sampler2D uSrc,uBase; uniform float uMix; vec3 S(float x,float y){ return texture(uSrc,vUv+vec2(x,y)/vec2(textureSize(uSrc,0))).rgb; }
  void main(){ vec3 c=S(0.,0.)*4.+(S(1.,0.)+S(-1.,0.)+S(0.,1.)+S(0.,-1.))*2.+S(1.,1.)+S(-1.,1.)+S(1.,-1.)+S(-1.,-1.); o=vec4(mix(texture(uBase,vUv).rgb,c/16.,uMix),1.); }`;

  const GRADE = /* glsl */`precision highp float; in vec2 vUv; out vec4 o; uniform sampler2D uSrc,uBloom; uniform float uExposure,uSat,uContrast,uRush,uFade,uFlash; uniform vec3 uLift,uGain,uShadows;
  vec3 aces(vec3 v){ v=mat3(.59719,.076,.0284,.35458,.90834,.13383,.04823,.01566,.83777)*v; v=(v*(v+.0245786)-.000090537)/(v*(.983729*v+.4329510)+.238081); return clamp(mat3(1.60475,-.10208,-.00327,-.53108,1.10813,-.07276,-.07367,-.00605,1.07602)*v,0.,1.); }
  void main(){ vec2 e=vUv-.5; float ca=dot(e,e)*(.0016+.006*uRush); vec3 c=vec3(texture(uSrc,vUv+e*ca).r,texture(uSrc,vUv).g,texture(uSrc,vUv-e*ca).b);
    c=mix(c,texture(uBloom,vUv).rgb,.075+.03*uRush)*uExposure; c*=1.-dot(e,e)*.62;
    float l=dot(c,vec3(.2126,.7152,.0722)); c*=mix(uShadows,vec3(1.),smoothstep(.0,.55,l)); c=max(mix(vec3(l),c,uSat),0.);
    c=pow(c/.18,vec3(uContrast))*.18*uGain; c=aces(c*1.35)+uLift; c=max(c,0.);
    c=mix(c*12.92,1.055*pow(c,vec3(1./2.4))-.055,step(.0031308,c)); c=mix(c,vec3(1.),uFlash); c*=uFade; o=vec4(c,dot(c,vec3(.299,.587,.114))); }`;

  const FXAA = /* glsl */`precision highp float; in vec2 vUv; out vec4 o; uniform sampler2D uSrc; uniform float uFrame;
  void main(){ vec2 t=1./vec2(textureSize(uSrc,0)); vec4 m=texture(uSrc,vUv); float a=texture(uSrc,vUv+vec2(-1.,-1.)*t).a,b=texture(uSrc,vUv+vec2(1.,-1.)*t).a,c=texture(uSrc,vUv+vec2(-1.,1.)*t).a,d=texture(uSrc,vUv+vec2(1.,1.)*t).a;
    float lo=min(m.a,min(min(a,b),min(c,d))),hi=max(m.a,max(max(a,b),max(c,d))); vec3 r=m.rgb;
    if(hi-lo>max(.035,hi*.09)){ vec2 g=vec2(-((a+b)-(c+d)),(a+c)-(b+d)); float q=max((a+b+c+d)*.03125,.0078); g=clamp(g/(min(abs(g.x),abs(g.y))+q),-8.,8.)*t;
      vec3 A=.5*(texture(uSrc,vUv+g*(1./3.-.5)).rgb+texture(uSrc,vUv+g*(2./3.-.5)).rgb),B=A*.5+.25*(texture(uSrc,vUv-g*.5).rgb+texture(uSrc,vUv+g*.5).rgb); float lb=dot(B,vec3(.299,.587,.114)); r=lb<lo||lb>hi?A:B; }
    float n=fract(52.9829189*fract(dot(gl_FragCoord.xy+uFrame*5.588,vec2(.06711056,.00583715)))); o=vec4(r+(n-.5)*.014,1.); }`;

  class Post {
    constructor(renderer) {
      this.r = renderer; const m = v => ({ value: v });
      const S = this.S = { uDepth: m(null), uRes: m(new THREE.Vector2()), uNF: m(new THREE.Vector2()), uFwd: m(new V3()), uRight: m(new V3()), uUp: m(new V3()), uTan: m(new THREE.Vector2()), uFrame: m(0) };
      this.prevVP = new THREE.Matrix4(); this.frame = 0; this.keep = 0; this.blurAmount = 1; this.rush = 0; this.fade = 1; this.flash = 0;
      const P = (f, u = {}) => J.passMaterial(f, Object.assign({}, S, u));
      this.m = { vol: P(VOLUME, { uSteps: m(64) }), temp: P(TEMPORAL, { uCur: m(null), uAux: m(null), uHist: m(null), uPrevVP: m(this.prevVP), uKeep: m(0) }), comp: P(COMPOSITE, { uScene: m(null), uVol: m(null), uAux: m(null) }),
        blur: P(BLUR, { uSrc: m(null), uPrevVP: m(this.prevVP), uShutter: m(0), uRush: m(0) }), down: P(DOWN, { uSrc: m(null), uFirst: m(0) }), up: P(UP, { uSrc: m(null), uBase: m(null), uMix: m(.6) }),
        grade: P(GRADE, { uSrc: m(null), uBloom: m(null), uExposure: m(1), uSat: m(1), uContrast: m(1), uRush: m(0), uFade: m(1), uFlash: m(0), uLift: m(new V3()), uGain: m(new V3(1, 1, 1)), uShadows: m(new V3(1, 1, 1)) }), fxaa: P(FXAA, { uSrc: m(null) }) };
    }
    get fxUniforms() { const { uDepth, uRes, uNF, uRight, uUp } = this.S; return { uDepth, uRes, uNF, uRight, uUp }; }
    setGrade(def, exposure) { const u = this.m.grade.uniforms, g = def.grade; u.uExposure.value = exposure * def.key; u.uSat.value = g.sat; u.uContrast.value = g.contrast; u.uLift.value.fromArray(g.lift); u.uGain.value.fromArray(g.gain); u.uShadows.value.fromArray(g.shadows); }
    resize(w, h, volScale) {
      if (w === this.w && h === this.h && volScale === this.vs) return; this.w = w; this.h = h; this.vs = volScale; this.dispose();
      const T = THREE, d = new T.DepthTexture(w, h, T.UnsignedIntType); d.minFilter = d.magFilter = T.NearestFilter;
      const vw = Math.max(2, Math.ceil(w * volScale)), vh = Math.max(2, Math.ceil(h * volScale));
      this.t = { scene: J.target(w, h, { depthBuffer: true, depthTexture: d }), comp: J.target(w, h), blur: J.target(w, h), ldr: J.target(w, h, { type: T.UnsignedByteType }),
        vol: new T.WebGLMultipleRenderTargets(vw, vh, 2, { type: T.HalfFloatType, format: T.RGBAFormat, minFilter: T.LinearFilter, magFilter: T.LinearFilter, depthBuffer: false, generateMipmaps: false }), ha: J.target(vw, vh), hb: J.target(vw, vh) };
      this.t.vol.texture[1].type = T.FloatType; this.t.vol.texture[1].minFilter = this.t.vol.texture[1].magFilter = T.NearestFilter;
      this.bd = []; this.bu = []; let bw = w, bh = h; for (let i = 0; i < 6; i++) { bw = Math.max(2, bw >> 1); bh = Math.max(2, bh >> 1); this.bd.push(J.target(bw, bh)); this.bu.push(J.target(bw, bh)); }
      this.S.uDepth.value = d; this.S.uRes.value.set(w, h); this.keep = 0;
    }
    dispose() { if (this.t) { this.t.scene.depthTexture.dispose(); Object.values(this.t).forEach(t => t.dispose()); [...this.bd, ...this.bu].forEach(t => t.dispose()); } }
    render(scene, fx, cam, dt) {
      const r = this.r, t = this.t, m = this.m, S = this.S, e = cam.matrixWorld.elements, vp = J.U.uVP.value;
      S.uRight.value.set(e[0], e[1], e[2]); S.uUp.value.set(e[4], e[5], e[6]); S.uFwd.value.set(-e[8], -e[9], -e[10]); const tn = 1 / cam.projectionMatrix.elements[5]; S.uTan.value.set(tn * cam.aspect, tn); S.uNF.value.set(cam.near, cam.far); S.uFrame.value = this.frame % 64;
      if (!this.frame) this.prevVP.copy(vp);
      const go = (mat, target, set) => { for (const k in set) mat.uniforms[k].value = set[k]; mat.uniformsNeedUpdate = true; J.pass(r, mat, target); };
      r.setRenderTarget(t.scene); r.clear(); r.render(scene, cam);
      go(m.vol, t.vol); go(m.temp, t.ha, { uCur: t.vol.texture[0], uAux: t.vol.texture[1], uHist: t.hb.texture, uKeep: this.keep }); this.keep = .88;
      go(m.comp, t.comp, { uScene: t.scene.texture, uVol: t.ha.texture, uAux: t.vol.texture[1] }); [t.ha, t.hb] = [t.hb, t.ha];
      r.setRenderTarget(t.comp); r.render(fx, cam);
      // Fixed shutter time, so blur length does not change with frame rate.
      go(m.blur, t.blur, { uSrc: t.comp.texture, uShutter: Math.min(2, .0095 / Math.max(dt, .001)) * this.blurAmount, uRush: this.rush * this.blurAmount });
      let src = t.blur; this.bd.forEach((b, i) => { go(m.down, b, { uSrc: src.texture, uFirst: i ? 0 : 1 }); src = b; });
      for (let i = this.bd.length - 2; i >= 0; i--) { go(m.up, this.bu[i], { uSrc: src.texture, uBase: this.bd[i].texture, uMix: .62 }); src = this.bu[i]; }
      go(m.grade, t.ldr, { uSrc: t.blur.texture, uBloom: src.texture, uRush: this.rush, uFade: this.fade, uFlash: this.flash }); go(m.fxaa, null, { uSrc: t.ldr.texture });
      this.prevVP.copy(vp); this.frame++;
    }
  }
  J.Post = Post;
})();
