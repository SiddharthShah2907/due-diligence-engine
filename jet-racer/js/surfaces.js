// Terrain, sea and forest. Terrain and sea share a quadtree with geomorphing (CDLOD).
'use strict';
(function () {
  const { COMMON } = J.glsl;

  const LOD_VERT = /* glsl */`
  in vec3 position; in vec4 aNode; // aNode: x, z, size, level
  uniform float uGrid, uRange0; uniform vec3 uEye;
  // MORPH slides odd vertices onto their parent grid as a node nears the edge of its range: no cracks, no popping.
  `;

  const MORPH = /* glsl */`
  vec2 morphed(float h){
    vec2 g=position.xz, p=aNode.xy+g*aNode.z; float range=uRange0*exp2(aNode.w);
    float k=clamp((distance(vec3(p.x,h,p.y),uEye)/range-.80)/.18,0.,1.);
    vec2 odd=fract(g*uGrid*.5)*2./uGrid; return p-odd*aNode.z*k;
  }`;

  class LodSurface {
    constructor(material, { root, leaf, grid, range, minY, maxY, max = 1400 }) {
      Object.assign(this, { root, leaf, range, minY, maxY, max });
      const pos = [], idx = [], n = grid + 1;
      for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) pos.push(i / grid, 0, j / grid);
      for (let j = 0; j < grid; j++) for (let i = 0; i < grid; i++) { const a = j * n + i; idx.push(a, a + n, a + 1, a + 1, a + n, a + n + 1); }
      const g = this.geo = new THREE.InstancedBufferGeometry();
      g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx);
      this.nodes = new THREE.InstancedBufferAttribute(new Float32Array(max * 4), 4); this.nodes.setUsage(THREE.DynamicDrawUsage);
      g.setAttribute('aNode', this.nodes);
      material.uniforms.uGrid = { value: grid }; material.uniforms.uRange0 = { value: range }; material.uniforms.uEye = J.U.uCam;
      this.mesh = new THREE.Mesh(g, material); this.mesh.frustumCulled = false;
      this.levels = Math.round(Math.log2(root / leaf)); this.box = new THREE.Box3();
    }
    update(eye, frustum) {
      this.count = 0; this.eye = eye; this.frustum = frustum;
      this.visit(-this.root / 2, -this.root / 2, this.root, this.levels);
      this.nodes.needsUpdate = true; this.geo.instanceCount = this.count;
    }
    visit(x, z, size, level) {
      const b = this.box; b.min.set(x, this.minY, z); b.max.set(x + size, this.maxY, z + size);
      if (!this.frustum.intersectsBox(b)) return;
      const e = this.eye, dx = Math.max(x - e.x, 0, e.x - x - size), dz = Math.max(z - e.z, 0, e.z - z - size), dy = Math.max(this.minY - e.y, 0, e.y - this.maxY);
      if (level > 0 && Math.hypot(dx, dy, dz) < this.range * 2 ** (level - 1)) {
        const h = size / 2; this.visit(x, z, h, level - 1); this.visit(x + h, z, h, level - 1); this.visit(x, z + h, h, level - 1); this.visit(x + h, z + h, h, level - 1);
      } else if (this.count < this.max) this.nodes.array.set([x, z, size, level], this.count++ * 4);
    }
  }

  // ------------------------------------------------------------------ terrain
  const TERRAIN_VERT = COMMON + LOD_VERT + MORPH + /* glsl */`
  out vec3 vP;
  void main(){
    vec2 p=morphed(terrainH(aNode.xy+position.xz*aNode.z));
    vP=vec3(p.x,terrainH(p),p.y); gl_Position=uVP*vec4(vP,1.);
  }`;

  const TERRAIN_FRAG = COMMON + /* glsl */`
  in vec3 vP; out vec4 o;
  vec4 det(vec2 uv){ return texture(uDetail,uv); }
  void main(){
    vec4 t=texture(uHeight,worldUV(vP.xz)); vec2 g=t.yz; float ero=t.w, h=vP.y;
    vec3 toC=uCam-vP; float dist=length(toC); vec3 V=toC/dist;
    vec3 N0=normalize(vec3(-g.x,1.,-g.y)); float steep=1.-N0.y;

    // Triplanar rock detail at two scales. Texture mips fade it out with distance.
    vec3 w=pow(abs(N0),vec3(4.)); w/=w.x+w.y+w.z; vec3 bump=vec3(0.); float rockH=0.,soft=0.;
    for(int i=0;i<2;i++){
      float s=i==0?1./131.:1./19.; float k=i==0?.19:.10;
      mat2 M=i==0?mat2(.86,.5,-.5,.86):mat2(1.); vec4 a=det(M*vP.zy*s),b=det(M*vP.xz*s),c=det(M*vP.xy*s); a.yz=a.yz*M; b.yz=b.yz*M; c.yz=c.yz*M;
      bump+=(vec3(0.,a.z,a.y)*w.x+vec3(b.y,0.,b.z)*w.y+vec3(c.y,c.z,0.)*w.z)*k; float m=i==0?.6:.4;
      rockH+=(a.x*w.x+b.x*w.y+c.x*w.z)*m; soft+=(a.w*w.x+b.w*w.y+c.w*w.z)*m;
    }
    float macro=texture(uDetail,vP.xz/1400.).w;

    // Rock: tilted strata, darkened in gullies, pale on worn ridges.
    float bed=vP.y*.021+dot(vP.xz,vec2(.0021,-.0013))+macro*2.6+soft*.9;
    float strata=texture(uDetail,vec2(bed*.13,.37)).w;
    vec3 rock=mix(vec3(.085,.078,.074),vec3(.235,.205,.175),smoothstep(.3,.72,mix(.5,strata,.55)));
    rock=mix(rock,vec3(.20,.125,.085),smoothstep(.52,.7,macro)*.45);
    rock*=mix(.62,1.28,smoothstep(.15,.8,rockH))*(1.+.55*clamp(ero,-1.,1.));
    vec3 alb=rock; float rough=mix(.92,.72,rockH), bumpK=1.;

    float slopeN=steep+(soft-.5)*.22;
    // Scree collects in the gullies.
    float scree=smoothstep(.42,.26,slopeN)*smoothstep(.15,-.35,ero);
    alb=mix(alb,vec3(.17,.155,.14)*(.7+.6*soft),scree*.85); rough=mix(rough,.95,scree);
    // Grass, heath and moss.
    float veg=smoothstep(.40,.20,slopeN)*(1.-smoothstep(uSnow*.62,uSnow*.98,h+(soft-.5)*160.))*smoothstep(3.,14.,h+soft*6.);
    vec3 grass=mix(vec3(.050,.068,.018),vec3(.125,.108,.036),smoothstep(.32,.68,macro+(soft-.5)*.5));
    grass=mix(grass,vec3(.030,.050,.016),smoothstep(.1,-.5,ero)*.6);
    alb=mix(alb,grass*(.72+.56*soft),veg); rough=mix(rough,.88,veg); bumpK=mix(bumpK,.45,veg);
    // Forest floor and distant canopy; individual trees take over near the camera.
    float fo=forestMask(vP.xz,h,g); float canopy=det(vP.xz/52.).x;
    alb=mix(alb,vec3(.011,.021,.009)*(.4+1.5*canopy),fo*.92); rough=mix(rough,.95,fo); bumpK=mix(bumpK,1.5,fo*smoothstep(700.,2000.,dist));
    // Shingle, then wet dark rock at the tide line.
    float beach=smoothstep(9.,2.,h+soft*4.)*smoothstep(.45,.2,slopeN);
    alb=mix(alb,vec3(.26,.225,.17)*(.7+.5*soft),beach); 
    float wet=smoothstep(5.5,.5,h+soft*2.5); alb*=mix(1.,.42,wet); rough=mix(rough,.28,wet);
    // Snow settles on gentle ground and in gullies above the snow line.
    float sn=smoothstep(uSnow-70.,uSnow+170.,h+(macro-.5)*320.+(soft-.5)*160.-ero*70.)*smoothstep(.66,.36,steep+(rockH-.5)*.20);
    alb=mix(alb,vec3(.80,.84,.90),sn); rough=mix(rough,.55,sn); bumpK=mix(bumpK,.22,sn);

    vec3 bt=bump-N0*dot(bump,N0); vec3 N=normalize(N0-bt*bumpK);
    vec2 sh=textureLod(uShade,worldUV(vP.xz),0.).xy;
    float vis=smoothstep(-9.,9.,h-sh.x)*cloudShadow(vP);
    float ao=sh.y*mix(.55,1.,smoothstep(.1,.6,rockH+sn*.5+veg*.3))*(1.+.40*clamp(ero,-1.,.4));
    vec3 col=pbr(alb,rough,0.,N,V,vis,sat(ao));
    // Light bounced from sunlit slopes keeps shadowed valleys from going flat.
    col+=alb*uSunE*uSun.y*.045/PI*(1.-vis*.6)*(.5-.3*N.y+.3)*sh.y;
    // Forward-scattered light through snow edges.
    col+=sn*vec3(.10,.16,.22)*irradiance(N0)/PI*.35*sh.y;
    o=vec4(col,0.);
  }`;

  // ------------------------------------------------------------------ sea
  const WAVES = /* glsl */`
  // Eight Gerstner waves, longest first. Each fades with distance before the mesh can alias it.
  vec3 gerstner(vec2 p,float dist,float amp,out vec2 grad,out float fold){
    vec3 d=vec3(0.); grad=vec2(0.); fold=0.; float L=118.,ang=.55;
    for(int i=0;i<8;i++){
      float k=2.*PI/L,a=.0135*L*amp*(1.-smoothstep(L*18.,L*42.,dist)); vec2 dir=vec2(cos(ang),sin(ang));
      float ph=k*dot(dir,p)-sqrt(9.81*k)*uTime+float(i)*1.7, s=sin(ph),c=cos(ph);
      d+=vec3(-dir.x*a*.8*s,a*c,-dir.y*a*.8*s); grad-=dir*k*a*s; fold+=k*a*c; L*=.69; ang+=(i%2==0?1.:-1.)*(.55+.24*float(i));
    }
    return d;
  }
  float seaAmp(float bed){ return mix(.16,1.,smoothstep(3.,75.,-bed)); }`;

  const SEA_VERT = COMMON + LOD_VERT + MORPH + WAVES + /* glsl */`
  out vec3 vP; out vec2 vQ;
  void main(){
    vec2 p=morphed(0.); vQ=p; vec2 g; float f; float amp=seaAmp(terrainH(p));
    vec3 d=gerstner(p,distance(vec3(p.x,0.,p.y),uCam),amp,g,f);
    vP=vec3(p.x,0.,p.y)+d; gl_Position=uVP*vec4(vP,1.);
  }`;

  const SEA_FRAG = COMMON + WAVES + /* glsl */`
  in vec3 vP; in vec2 vQ; out vec4 o;
  vec3 landLite(vec3 p,float t){ // cheap terrain shading for reflections
    vec4 g=textureLod(uHeight,worldUV(p.xz),1.); vec3 n=normalize(vec3(-g.y,1.,-g.z));
    vec3 a=mix(vec3(.13,.115,.10),vec3(.04,.052,.018),smoothstep(.45,.2,1.-n.y)*(1.-smoothstep(uSnow*.7,uSnow,p.y)));
    a=mix(a,vec3(.75),smoothstep(uSnow,uSnow+150.,p.y)*smoothstep(.5,.3,1.-n.y));
    return a/PI*(uSunE*sat(dot(n,uSun))*mountainVis(p,14.)+irradiance(n)*.8);
  }
  void main(){
    float bed=terrainH(vP.xz); if(bed>vP.y+1.5) discard;
    vec3 toC=uCam-vP; float dist=length(toC); vec3 V=toC/dist;
    float amp=seaAmp(bed); vec2 g; float fold; gerstner(vQ,dist*.35,amp,g,fold);
    // Ripple texture layers drift in different directions; mips and distance flatten them.
    vec2 w=vec2(.83,.55); float rk=mix(.45,1.,amp);
    vec4 r1=texture(uRipple,vP.xz/61.+w*uTime*.030),r2=texture(uRipple,vP.zx/23.+vec2(-.4,.9)*uTime*.055),r3=texture(uRipple,vP.xz/310.-w.yx*uTime*.008);
    float gust=smoothstep(.25,.75,texture(uDetail,vP.xz/2300.+uTime*.0009).w);
    g+=(r1.yz*.0105+r2.zy*.0052+r3.yz*.006)*rk*(.45+.9*gust);
    float flatK=1./(1.+dist*.00050); g*=flatK;
    vec3 N=normalize(vec3(-g.x,1.,-g.y)); if(dot(N,V)<.02) N=normalize(N+V*(.03-dot(N,V)));
    float nv=max(dot(N,V),.02), rough=mix(.09,.26,smoothstep(80.,5000.,dist))+.05*gust;
    float F=.02+.98*pow(1.-nv,5.)*mix(1.,.72,smoothstep(500.,8000.,dist));

    // Reflection: march the heightmap so mountains mirror in the water, else sky.
    vec3 R=reflect(-V,N); R.y=abs(R.y)*.96+.02; R=normalize(R); vec3 refl=skyAt(R,rough*7.);
    float st=16.,tt=8.,prev=0.; bool hit=false;
    for(int i=0;i<20;i++){ vec3 q=vP+R*tt; if(q.y>1700.) break; if(terrainH(q.xz)>q.y){ hit=true; break; } prev=tt; tt+=st; st*=1.36; }
    if(hit){ for(int i=0;i<4;i++){ float m=(prev+tt)*.5; vec3 q=vP+R*m; if(terrainH(q.xz)>q.y) tt=m; else prev=m; }
      vec3 q=vP+R*tt; refl=mix(skyAt(normalize(vec3(R.x,.02,R.z)),2.),landLite(q,tt),exp(-tt*BETA_M*uHaze*7.)); }

    float vis=sunVis(vP+vec3(0.,2.,0.),10.); vec2 sh=textureLod(uShade,worldUV(vP.xz),0.).xy;
    vec3 amb=irradiance(vec3(0.,1.,0.))/PI*sh.y, E=uSunE*uSun.y*vis/PI;
    // Water body: absorption over the refracted path to the sea bed, plus scattering.
    float depth=max(vP.y-bed,0.), path=depth*(1.+.75/max(V.y,.25));
    vec3 T=exp(-path*vec3(.30,.070,.055)); vec3 bedAlb=vec3(.27,.25,.19)*(.6+.7*texture(uDetail,vP.xz/34.).w);
    vec3 body=mix(vec3(.004,.030,.040),vec3(.012,.066,.068),exp(-depth*.05))*(E*3.2+amb*3.);
    vec3 col=body*(1.-T)+bedAlb*T*(E+amb);
    // Sun shining through thin crests.
    float crest=sat(vP.y*.28+.25); col+=vec3(.02,.16,.13)*uSunE*vis*pow(sat(dot(V,-normalize(uSun+N*.45))),3.)*crest*.22;
    col=mix(col,refl,F);
    vec3 H=normalize(uSun+V); float nl=sat(dot(N,uSun)),a=rough*rough;
    col+=min(uSunE*vis*nl*(.02+.98*pow(1.-sat(dot(V,H)),5.))*D_GGX(sat(dot(N,H)),a)*V_Smith(nl,nv,a),vec3(60.));

    // Foam: breaking crests, and surf lines running up the shore.
    vec4 fn=texture(uDetail,vP.xz/27.+w*uTime*.01); float lace=smoothstep(.32,.78,fn.x*.75+texture(uDetail,vP.xz/9.).x*.35);
    float cap=smoothstep(.30,.52,fold+(fn.w-.5)*.28+gust*.08)*(1.-smoothstep(1200.,4200.,dist));
    float surf=smoothstep(7.,.3,depth)*(.55+.45*sin(depth*1.9+uTime*1.1+fn.w*7.))+smoothstep(1.6,0.,depth);
    float foam=sat(cap*lace*.9+sat(surf)*smoothstep(.2,.65,lace+.15));
    col=mix(col,vec3(.78,.83,.85)*(E+amb),foam*.88);
    o=vec4(col,0.);
  }`;

  // ------------------------------------------------------------------ trees
  const TREE_VERT = COMMON + J.glsl.NOISE + /* glsl */`
  in vec3 position; in vec3 normal; in vec2 aCell; uniform vec2 uOrigin; uniform float uStep,uReach; out vec3 vP; out vec3 vN; out vec4 vT;
  void main(){
    vec2 cell=uOrigin+aCell; vec3 r=hash33(ivec3(cell,5)); vec2 p=(cell+r.xy)*uStep;
    vec4 t=textureLod(uHeight,worldUV(p),0.); float d=distance(vec3(p.x,t.x,p.y),uCam);
    float m=forestMask(p,t.x,t.yz); float grow=smoothstep(r.z*.85,r.z*.85+.12,m)*smoothstep(uReach,uReach*.78,d);
    if(grow<=.02||abs(p.x)>uWorld*.5||abs(p.y)>uWorld*.5){ gl_Position=vec4(2.,2.,2.,0.); vP=vN=vec3(0.); vT=vec4(0.); return; }
    float ht=mix(11.,24.,fract(r.z*7.3))*grow; float a=r.x*6.283; mat2 R=mat2(cos(a),-sin(a),sin(a),cos(a));
    vec3 q=position; q.xz=R*q.xz*(.85+.4*r.y); q.xz+=vec2(.8,.5)*q.y*q.y*.035*sin(uTime*1.3+p.x*.05+p.y*.03);
    vP=vec3(p.x,t.x-1.,p.y)+q*ht; vN=vec3(R*normal.xz,normal.y).xzy;
    vT=vec4(position.y,r.y,textureLod(uShade,worldUV(p),0.).xy); gl_Position=uVP*vec4(vP,1.);
  }`;
  const TREE_FRAG = COMMON + /* glsl */`
  in vec3 vP; in vec3 vN; in vec4 vT; out vec4 o;
  void main(){
    vec3 V=normalize(uCam-vP), N=normalize(vN); float n=texture(uDetail,vP.xz/5.+vP.y/7.).x;
    vec3 alb=mix(vec3(.014,.030,.012),vec3(.046,.062,.018),vT.y)*(.45+1.1*n)*mix(.45,1.15,vT.x);
    alb=mix(alb,vec3(.7),smoothstep(uSnow*.60,uSnow*.80,vP.y)*smoothstep(.35,.7,n)*.7);
    float vis=smoothstep(-9.,9.,vP.y-vT.z)*cloudShadow(vP);
    vec3 col=pbr(alb,.85,0.,N,V,vis,vT.w*mix(.35,1.,vT.x));
    col+=alb*vec3(1.1,1.2,.5)*uSunE*vis*pow(sat(dot(-V,uSun)),4.)*.35; // light through needles at the rim
    o=vec4(col,0.);
  }`;

  function treeGeometry() {
    const p = [], n = [], N = 7;
    for (const [y0, y1, r] of [[.10, .52, .25], [.34, .76, .19], [.60, 1.0, .12]]) for (let i = 0; i < N; i++) {
      const a = i / N * 6.2832, b = (i + 1) / N * 6.2832, m = (a + b) / 2;
      p.push(Math.cos(a) * r, y0, Math.sin(a) * r, 0, y1, 0, Math.cos(b) * r, y0, Math.sin(b) * r);
      for (const t of [a, m, b]) n.push(Math.cos(t) * .86, .5, Math.sin(t) * .86);
    }
    const g = new THREE.InstancedBufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(p, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(n, 3)); return g;
  }

  class Surfaces {
    constructor(scene) {
      this.scene = scene;
      this.terrain = new LodSurface(J.material(TERRAIN_VERT, TERRAIN_FRAG), { root: 12288, leaf: 192, grid: 32, range: 1250, minY: -130, maxY: 1600 });
      this.sea = new LodSurface(J.material(SEA_VERT, SEA_FRAG), { root: 49152, leaf: 96, grid: 32, range: 640, minY: -8, maxY: 8 });
      this.terrain.mesh.renderOrder = 1; this.sea.mesh.renderOrder = 3;
      this.treeMat = J.material(TREE_VERT, TREE_FRAG, { uOrigin: { value: new THREE.Vector2() }, uStep: { value: 16 }, uReach: { value: 1500 } }, { side: THREE.DoubleSide });
      this.trees = new THREE.Mesh(treeGeometry(), this.treeMat); this.trees.frustumCulled = false; this.trees.renderOrder = 2;
      scene.add(this.terrain.mesh, this.trees, this.sea.mesh); this.setTrees(150);
      this.frustum = new THREE.Frustum(); this.dir = new THREE.Vector3();
    }
    setTrees(n) {
      this.treeN = n; this.trees.visible = n > 0; if (!n) return;
      const c = new Float32Array(n * n * 2); for (let i = 0; i < n * n; i++) { c[i * 2] = i % n - n / 2; c[i * 2 + 1] = Math.floor(i / n) - n / 2; }
      const g = treeGeometry(); g.setAttribute('aCell', new THREE.InstancedBufferAttribute(c, 2)); g.instanceCount = n * n;
      this.trees.geometry.dispose(); this.trees.geometry = g; this.treeMat.uniforms.uReach.value = n * this.treeMat.uniforms.uStep.value * .84;
    }
    update(camera) {
      this.frustum.setFromProjectionMatrix(J.U.uVP.value); const e = camera.position;
      this.terrain.update(e, this.frustum); this.sea.update(e, this.frustum);
      // Push the tree grid ahead of the camera so few instances are wasted behind it.
      const u = this.treeMat.uniforms, s = u.uStep.value, d = camera.getWorldDirection(this.dir); d.y = 0; d.normalize(); const k = this.treeN * s * .40;
      u.uOrigin.value.set(Math.floor((e.x + d.x * k) / s), Math.floor((e.z + d.z * k) / s));
    }
  }
  J.Surfaces = Surfaces;
})();
