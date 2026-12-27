// One-time GPU bakes for a course: eroded heightmap, sun-shadow map, sky, tiling textures.
'use strict';
(function () {
  const { NOISE, COMMON, FSQ } = J.glsl;
  const V3 = THREE.Vector3;
  const SIZE = 12288, PATH = 128;
  J.WORLD_SIZE = SIZE;

  // Uniforms shared by reference across every material in the game.
  const U = J.U = {
    uVP: { value: new THREE.Matrix4() }, uCam: { value: new V3() }, uTime: { value: 0 }, uWorld: { value: SIZE },
    uHeight: { value: null }, uShade: { value: null }, uSky: { value: null }, uDetail: { value: null }, uRipple: { value: null }, uNoise3: { value: null },
    uSun: { value: new V3(0, 1, 0) }, uSunE: { value: new V3(1, 1, 1) }, uSH: { value: Array.from({ length: 9 }, () => new V3()) },
    uCloud: { value: new THREE.Vector4() }, uSnow: { value: 700 }, uHaze: { value: 4 }
  };

  J.material = (vert, frag, uniforms = {}, opts = {}) => new THREE.RawShaderMaterial(Object.assign({
    glslVersion: THREE.GLSL3, vertexShader: 'precision highp float; precision highp int;\n' + vert, fragmentShader: frag,
    uniforms: Object.assign({}, U, uniforms)
  }, opts));
  J.passMaterial = (frag, uniforms, opts) => J.material(FSQ, frag, uniforms, Object.assign({ depthTest: false, depthWrite: false }, opts));

  // Fullscreen triangle
  const tri = new THREE.BufferGeometry();
  tri.setAttribute('position', new THREE.BufferAttribute(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0]), 3));
  const triMesh = new THREE.Mesh(tri); triMesh.frustumCulled = false;
  const triScene = new THREE.Scene(); triScene.add(triMesh); triScene.matrixWorldAutoUpdate = false;
  const triCam = new THREE.Camera();
  J.pass = (renderer, mat, target, layer) => { triMesh.material = mat; renderer.setRenderTarget(target || null, layer); renderer.render(triScene, triCam); };

  J.target = (w, h, o = {}) => new THREE.WebGLRenderTarget(w, h, Object.assign({
    type: THREE.HalfFloatType, format: THREE.RGBAFormat, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, depthBuffer: false, generateMipmaps: false
  }, o));

  const TERRAIN = /* glsl */`
  precision highp float; precision highp int; in vec2 vUv; out vec4 o;
  uniform vec4 uPath[${PATH}]; uniform float uSeed,uPeak,uWorld;
  ${NOISE}
  // Distance to the race line (x) and its altitude there (y).
  vec2 course(vec2 p){
    float best=1e12,y=0.;
    for(int i=0;i<${PATH};i++){
      vec3 a=uPath[i].xyz,b=uPath[(i+1)%${PATH}].xyz; vec2 e=b.xz-a.xz,v=p-a.xz;
      float t=clamp(dot(v,e)/dot(e,e),0.,1.); vec2 q=v-e*t; float d=dot(q,q);
      if(d<best){best=d;y=mix(a.y,b.y,t);}
    }
    return vec2(sqrt(best),y);
  }
  float baseH(vec2 p){
    vec2 sd=vec2(uSeed*3.7,-uSeed*5.1), c=course(p);
    vec2 w=p+320.*(vec2(fbm(p/1500.+sd,3),fbm(p/1500.+sd+31.,3))*2.-1.);
    float big=fbm(w/2400.+sd+9.,3), rid=ridged(w/2100.+sd,4);
    float m=uPeak*(.12+1.15*pow(rid,1.15)*smoothstep(.18,.72,big)+.18*big);
    m-=uPeak*.55*smoothstep(.46,.26,vnoise(w/1900.+sd+77.));          // sounds and inlets
    float low=smoothstep(170.,105.,c.y);
    float flr=mix(c.y-120.,-70.,low);                                   // pass floor or drowned fjord
    float width=.75+.75*vnoise(p/520.+sd+5.);
    // Spurs and side valleys: the walls wander in and out, but never into the flight corridor.
    float away=smoothstep(90.,420.,c.x);
    float k=smoothstep(95.,760.*width,c.x+away*(430.*(fbm(p/620.+sd+13.,3)-.5)+50.*(vnoise(p/170.+sd)-.5)));
    // Steep fjord wall first, then the shoulder up to the peaks.
    float h=mix(flr,max(m,flr*.5),k*(.55+.45*k));
    float r=length(p+500.*(vec2(vnoise(p/1300.+sd),vnoise(p/1300.-sd))-.5))/(uWorld*.5);
    return mix(h,-110.,smoothstep(.74,.96,r));
  }
  // Erosion noise: cells of cosine stripes aligned with the fall line. Each octave feeds its own
  // slope back in, so small gullies branch off the flanks of larger ones.
  vec3 gullies(vec2 p,vec2 dir){
    ivec2 ip=ivec2(floor(p)); vec2 fp=fract(p); vec3 s=vec3(0.); float n=0.;
    for(int j=-1;j<=2;j++) for(int i=-1;i<=2;i++){
      vec2 q=fp-vec2(i,j)-(hash22(ip+ivec2(i,j))-.5)*.9+.0; float w=exp(-dot(q,q)*2.6); float a=dot(q,dir)*6.2831853;
      s+=vec3(cos(a),-sin(a)*dir*6.2831853)*w; n+=w;
    }
    return s/n;
  }
  void main(){
    vec2 p=(vUv-.5)*uWorld; float e=9.;
    float h=baseH(p); vec2 g=vec2(baseH(p+vec2(e,0.))-h,baseH(p+vec2(0.,e))-h)/e;
    float ero=0.,amp=125.,wave=560.,tot=0.;
    float land=smoothstep(-60.,60.,h);
    for(int i=0;i<7;i++){
      float sl=length(g); vec2 dir=vec2(-g.y,g.x)/max(sl,1e-4)*sat1(sl*2.2)*1.25;
      vec3 q=gullies(p/wave+uSeed,dir);
      float a=amp*smoothstep(.04,.75,sl)*mix(.25,1.,land);
      h+=q.x*a; g+=q.yz*a/wave; ero+=q.x*a; tot+=amp; amp*=.50; wave*=.5;
    }
    h+=(fbm(p/38.+uSeed,3)-.5)*9.*land;
    o=vec4(h,ero/tot*2.6,0.,1.);
  }`.replace('float baseH', 'float sat1(float x){return clamp(x,0.,1.);}\n  float baseH');

  const PACK = /* glsl */`
  precision highp float; in vec2 vUv; out vec4 o; uniform sampler2D uSrc; uniform float uWorld;
  void main(){ vec2 t=1./vec2(textureSize(uSrc,0)); float m=uWorld*t.x*2.; vec2 c=texture(uSrc,vUv).xy;
    float dx=(texture(uSrc,vUv+vec2(t.x,0.)).x-texture(uSrc,vUv-vec2(t.x,0.)).x)/m, dz=(texture(uSrc,vUv+vec2(0.,t.y)).x-texture(uSrc,vUv-vec2(0.,t.y)).x)/m;
    o=vec4(c.x,dx,dz,c.y); }`;

  const COPY = `precision highp float; in vec2 vUv; out vec4 o; uniform sampler2D uSrc; void main(){ o=texture(uSrc,vUv); }`;

  // Highest ray from each column toward the sun. A point is lit when it sits above this ceiling,
  // so one 2D texture shadows terrain, sea, trees, jets, mist and clouds alike.
  const SHADE = /* glsl */`${COMMON} in vec2 vUv; out vec4 o;
  void main(){
    vec2 p=(vUv-.5)*uWorld; float h=terrainH(p), tanE=uSun.y/max(length(uSun.xz),1e-3); vec2 d=normalize(uSun.xz);
    float c=-500.,t=14.;
    for(int i=0;i<110;i++){ c=max(c,terrainH(p+d*t)-t*tanE); if(t*tanE>1700.) break; t+=max(9.,t*.035); }
    float occ=0.;
    for(int i=0;i<12;i++){ float a=float(i)/12.*2.*PI; vec2 q=vec2(cos(a),sin(a)); float m=0.,s=14.;
      for(int k=0;k<7;k++){ m=max(m,(terrainH(p+q*s)-max(h,0.))/s); s*=1.9; } occ+=m/sqrt(1.+m*m); }
    o=vec4(c,1.-occ/12.*.95,0.,1.);
  }`;

  // Rayleigh + Mie + ozone scattering through a spherical atmosphere.
  const SKY = /* glsl */`${COMMON} in vec2 vUv; out vec4 o; uniform vec3 uGround;
  const float RE=6360e3, RA=6460e3; const vec3 OZ=vec3(.650,1.881,.085)*1e-6;
  float hit(vec3 p,vec3 d,float r){ float b=dot(p,d),c=dot(p,p)-r*r,q=b*b-c; return q<0.?-1.:-b+sqrt(q); }
  vec3 dens(float h){ return vec3(exp(-h/8000.),exp(-h/1200.),max(0.,1.-abs(h-25000.)/15000.)); }
  vec3 ext(vec3 d){ return BETA_R*d.x+BETA_M*1.1*uHaze*d.y+OZ*d.z; }
  vec3 sunT(vec3 p){ float L=hit(p,uSun,RA),s=0.; vec3 d=vec3(0.); for(int i=0;i<16;i++){ float a=(float(i)+.5)/16.; float t=L*a*a; d+=dens(length(p+uSun*t)-RE)*(L*2.*a/16.); }
    float b=dot(p,uSun), m=length(p)*length(p)-b*b; float block=b<0.&&m<RE*RE?0.:1.; return exp(-ext(d))*block; }
  void main(){
    float v=(vUv.y-.5)*2., y=sign(v)*v*v, a=(vUv.x-.5)*2.*PI, r=sqrt(max(0.,1.-y*y));
    vec3 d=vec3(cos(a)*r,max(y,.0008),sin(a)*r); d=normalize(d);
    vec3 p=vec3(0.,RE+350.,0.); float L=hit(p,d,RA); vec3 od=vec3(0.),S=vec3(0.),MS=vec3(0.); float c=dot(d,uSun),prev=0.;
    float pr=3./(16.*PI)*(1.+c*c), pm=hgPhase(c,.78)*.85+hgPhase(c,-.1)*.15;
    for(int i=0;i<40;i++){
      float q=(float(i)+1.)/40.,t=L*q*q,dt=t-prev; vec3 x=p+d*(prev+dt*.5); prev=t;
      vec3 dn=dens(length(x)-RE)*dt; vec3 T=exp(-ext(od+dn*.5)); od+=dn; vec3 ts=sunT(x);
      vec3 sr=BETA_R*dn.x, sm=BETA_M*uHaze*vec3(dn.y);
      S+=T*ts*(sr*pr+sm*pm); MS+=T*(sr+sm)*(ts*.5+.5*sunT(p+vec3(0.,9000.,0.)))*.30/(4.*PI)*1.6;
    }
    vec3 col=(S+MS)*20.;
    if(y<0.) col=mix(col,uGround,smoothstep(0.,-.12,y)*.85);
    o=vec4(col,1.);
  }`;

  const TILE = /* glsl */`
  precision highp float; precision highp int; in vec2 vUv; out vec4 o; uniform int uMode; ${NOISE}
  float pn(vec2 p,int per,int sd){ ivec2 i=ivec2(floor(p)); vec2 f=fract(p); f=f*f*f*(f*(f*6.-15.)+10.);
    #define H(a,b) hash33(ivec3((i.x+a)%per,(i.y+b)%per,sd)).x
    return mix(mix(H(0,0),H(1,0),f.x),mix(H(0,1),H(1,1),f.x),f.y); }
  float rock(vec2 u){ float a=.5,s=0.,w=1.; int per=5; for(int i=0;i<7;i++){ float n=1.-abs(pn(u*float(per),per,i+3)*2.-1.); s+=a*n*n*w; w=clamp(n*1.4,0.,1.); a*=.52; per*=2; } return s; }
  float soft(vec2 u){ float a=.5,s=0.,n=0.; int per=4; for(int i=0;i<6;i++){ s+=a*pn(u*float(per),per,i+40); n+=a; a*=.55; per*=2; } return s/n; }
  float ripple(vec2 u){ float s=0.; for(int i=0;i<44;i++){ vec3 r=hash33(ivec3(i,5,9)); float an=(r.x-.5)*3.6, k=3.+pow(r.y,1.6)*46.;
      vec2 kv=floor(vec2(cos(an),sin(an))*k+.5); s+=sin(6.2831853*(dot(kv,u)+r.z))*.9/pow(length(kv)+1.,1.25); } return s; }
  float f(vec2 u){ return uMode==0?rock(u):ripple(u); }
  void main(){ float e=1./1024.; float h=f(vUv); o=vec4(h,(f(vUv+vec2(e,0.))-h)/e,(f(vUv+vec2(0.,e))-h)/e,uMode==0?soft(vUv):0.); }`;

  const NOISE3 = /* glsl */`
  precision highp float; precision highp int; in vec2 vUv; out vec4 o; uniform float uZ; ${NOISE}
  vec3 gr(ivec3 c,int per){ return hash33((c%per+per)%per)*2.-1.; }
  float perlin(vec3 p,int per){ ivec3 i=ivec3(floor(p)); vec3 f=fract(p),u=f*f*f*(f*(f*6.-15.)+10.); float r[8];
    for(int k=0;k<8;k++){ ivec3 c=ivec3(k&1,(k>>1)&1,k>>2); r[k]=dot(gr(i+c,per),f-vec3(c)); }
    return mix(mix(mix(r[0],r[1],u.x),mix(r[2],r[3],u.x),u.y),mix(mix(r[4],r[5],u.x),mix(r[6],r[7],u.x),u.y),u.z); }
  float worley(vec3 p,int per){ ivec3 i=ivec3(floor(p)); vec3 f=fract(p); float d=9.; for(int x=-1;x<=1;x++)for(int y=-1;y<=1;y++)for(int z=-1;z<=1;z++){ ivec3 c=ivec3(x,y,z);
    vec3 q=vec3(c)+hash33(((i+c)%per+per)%per+91)-f; d=min(d,dot(q,q)); } return 1.-clamp(sqrt(d),0.,1.); }
  void main(){ vec3 p=vec3(vUv,uZ); float s=0.,a=.5; int per=4; for(int i=0;i<4;i++){ s+=a*perlin(p*float(per),per); a*=.5; per*=2; }
    float pf=clamp(s*.85+.5,0.,1.); float w1=worley(p*4.,4),w2=worley(p*8.,8),w3=worley(p*16.,16),w4=worley(p*28.,28);
    float wf=w1*.625+w2*.25+w3*.125; o=vec4(clamp((pf-(wf*.55-.55)*1.)/(1.-(wf*.55-.55)*1.)*1.0,0.,1.),w2,w3,w4); }`;

  // Sun colour at sea level; mirrors SKY's extinction.
  function sunTransmittance(sun, haze) {
    const RE = 6360e3, RA = 6460e3, od = [0, 0, 0], b = (RE + 350) * sun.y, L = -b + Math.sqrt(b * b - (RE + 350) ** 2 + RA * RA);
    for (let i = 0; i < 64; i++) {
      const a = (i + .5) / 64, t = L * a * a, w = L * 2 * a / 64, h = Math.hypot(sun.x * t, RE + 350 + sun.y * t, sun.z * t) - RE;
      od[0] += Math.exp(-h / 8000) * w; od[1] += Math.exp(-h / 1200) * w; od[2] += Math.max(0, 1 - Math.abs(h - 25000) / 15000) * w;
    }
    return [[5.802, .650], [13.558, 1.881], [33.1, .085]].map(([r, o]) => Math.exp(-1e-6 * (r * od[0] + 3.996 * 1.1 * haze * od[1] + o * od[2])));
  }

  class World {
    constructor(renderer) {
      this.r = renderer;
      const linear = renderer.extensions.has('OES_texture_float_linear');
      this.hType = linear ? THREE.FloatType : THREE.HalfFloatType;
      this.raw = J.target(2048, 2048, { type: this.hType, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter });
      this.height = J.target(2048, 2048, { type: this.hType });
      this.shade = J.target(1024, 1024);
      this.sky = J.target(512, 256, { generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter, wrapS: THREE.RepeatWrapping });
      this.read = J.target(1024, 1024, { type: THREE.FloatType, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter });
      this.skyRead = J.target(64, 32, { type: THREE.FloatType, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter });
      this.mats = {
        terrain: J.passMaterial(TERRAIN, { uPath: { value: Array.from({ length: PATH }, () => new THREE.Vector4()) }, uSeed: { value: 0 }, uPeak: { value: 0 } }),
        pack: J.passMaterial(PACK, { uSrc: { value: this.raw.texture } }), copy: J.passMaterial(COPY, { uSrc: { value: null } }),
        shade: J.passMaterial(SHADE), sky: J.passMaterial(SKY, { uGround: { value: new V3() } })
      };
      this.cpu = null;
    }

    bakeTiles() {
      const tile = mode => { const t = J.target(1024, 1024, { wrapS: THREE.RepeatWrapping, wrapT: THREE.RepeatWrapping, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter, anisotropy: 8 });
        J.pass(this.r, J.passMaterial(TILE, { uMode: { value: mode } }), t); return t.texture; };
      U.uDetail.value = tile(0); U.uRipple.value = tile(1);
    }
    bakeNoise() {
      const n = 96, rt = new THREE.WebGL3DRenderTarget(n, n, n, { depthBuffer: false }), t = rt.texture;
      t.format = THREE.RGBAFormat; t.type = THREE.UnsignedByteType; t.minFilter = t.magFilter = THREE.LinearFilter; t.wrapS = t.wrapT = t.wrapR = THREE.RepeatWrapping;
      const m = J.passMaterial(NOISE3, { uZ: { value: 0 } });
      for (let i = 0; i < n; i++) { m.uniforms.uZ.value = (i + .5) / n; m.uniformsNeedUpdate = true; J.pass(this.r, m, rt, i); }
      U.uNoise3.value = t;
    }

    // Generator: yields progress 0..1 between chunks so the page stays responsive.
    *build(def) {
      const r = this.r, M = this.mats;
      if (!U.uDetail.value) { this.bakeTiles(); yield .08; this.bakeNoise(); yield .16; }
      const az = def.sunAz * Math.PI / 180, el = def.sunEl * Math.PI / 180;
      U.uSun.value.set(Math.cos(az) * Math.cos(el), Math.sin(el), Math.sin(az) * Math.cos(el));
      U.uCloud.value.fromArray(def.cloud); U.uSnow.value = def.snow; U.uHaze.value = def.haze;
      const T = sunTransmittance(U.uSun.value, def.haze); U.uSunE.value.set(T[0], T[1], T[2]).multiplyScalar(20);

      const course = new J.Course(def), path = new J.Course(def, PATH);
      M.terrain.uniforms.uPath.value.forEach((v, i) => v.set(path.pos[i * 3], path.pos[i * 3 + 1], path.pos[i * 3 + 2], 0));
      M.terrain.uniforms.uSeed.value = def.seed; M.terrain.uniforms.uPeak.value = def.peak;
      const N = 6, S = Math.ceil(2048 / N); this.raw.scissorTest = true;
      for (let i = 0; i < N * N; i++) { this.raw.scissor.set((i % N) * S, Math.floor(i / N) * S, S, S); J.pass(r, M.terrain, this.raw); yield .16 + .56 * (i + 1) / (N * N); }
      this.raw.scissorTest = false;
      J.pass(r, M.pack, this.height); U.uHeight.value = this.height.texture; yield .76;

      M.copy.uniforms.uSrc.value = this.height.texture; J.pass(r, M.copy, this.read);
      const buf = new Float32Array(1024 * 1024 * 4); r.readRenderTargetPixels(this.read, 0, 0, 1024, 1024, buf);
      this.cpu = new Float32Array(1024 * 1024); for (let i = 0; i < this.cpu.length; i++) this.cpu[i] = buf[i * 4];
      yield .84;
      J.pass(r, M.shade, this.shade); U.uShade.value = this.shade.texture; yield .92;

      this.bakeSky(); course.liftAbove((x, z) => this.heightAt(x, z), 58);
      this.course = course; yield 1;
    }

    bakeSky() {
      const r = this.r, g = this.mats.sky.uniforms.uGround.value, e = U.uSunE.value, s = U.uSun.value.y;
      g.set(e.x * s * .02 + .06, e.y * s * .03 + .10, e.z * s * .04 + .15); // rough sea radiance seen below the horizon
      J.pass(r, this.mats.sky, this.sky); U.uSky.value = this.sky.texture;
      this.mats.copy.uniforms.uSrc.value = this.sky.texture; J.pass(r, this.mats.copy, this.skyRead);
      const b = new Float32Array(64 * 32 * 4); r.readRenderTargetPixels(this.skyRead, 0, 0, 64, 32, b);
      const sh = U.uSH.value; sh.forEach(v => v.set(0, 0, 0)); let sum = 0;
      for (let j = 0; j < 32; j++) for (let i = 0; i < 64; i++) {
        const v = ((j + .5) / 32 - .5) * 2, y = Math.sign(v) * v * v, a = ((i + .5) / 64 - .5) * 2 * Math.PI, q = Math.sqrt(1 - y * y), x = Math.cos(a) * q, z = Math.sin(a) * q;
        const w = Math.abs(2 * v) * (2 / 32) * (2 * Math.PI / 64), k = (j * 64 + i) * 4;
        const B = [.282095, .488603 * y, .488603 * z, .488603 * x, 1.092548 * x * y, 1.092548 * y * z, .315392 * (3 * z * z - 1), 1.092548 * x * z, .546274 * (x * x - y * y)];
        for (let c = 0; c < 9; c++) { sh[c].x += b[k] * B[c] * w; sh[c].y += b[k + 1] * B[c] * w; sh[c].z += b[k + 2] * B[c] * w; }
        sum += w;
      }
      const lum = c => c.x * .2126 + c.y * .7152 + c.z * .0722;
      // Meter for a mid-grey card lit by sun and sky.
      this.exposure = .42 / (.18 / Math.PI * (lum(e) * (.25 + .6 * s) + lum(sh[0]) * .886 + 0.4));
    }

    heightAt(x, z) {
      const n = 1024, h = this.cpu, u = Math.min(n - 1.001, Math.max(0, (x / SIZE + .5) * n - .5)), v = Math.min(n - 1.001, Math.max(0, (z / SIZE + .5) * n - .5));
      const i = Math.floor(u), j = Math.floor(v), f = u - i, g = v - j, k = j * n + i;
      return (h[k] * (1 - f) + h[k + 1] * f) * (1 - g) + (h[k + n] * (1 - f) + h[k + n + 1] * f) * g;
    }
    get env() {
      return this._env ||= { height: (x, z) => this.heightAt(x, z), normal: (x, z) => {
        const e = 12, a = this.heightAt(x - e, z) - this.heightAt(x + e, z), b = this.heightAt(x, z - e) - this.heightAt(x, z + e), l = Math.hypot(a, 2 * e, b); return [a / l, 2 * e / l, b / l]; } };
    }
  }
  J.World = World;
})();
