// Procedural jet and gate models with layered PBR paint. Jets face -Z.
'use strict';
(function () {
  const { COMMON, NOISE } = J.glsl;
  const M = { paint: 0, accent: 1, glass: 2, metal: 3, dark: 4, hot: 5 };

  class Builder {
    constructor() { this.p = []; this.n = []; this.m = []; this.i = []; }
    add(p, idx, mat) {
      const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(p, 3)); g.setIndex(idx); g.computeVertexNormals();
      const o = this.p.length / 3; this.p.push(...p); this.n.push(...g.attributes.normal.array); for (let k = 0; k < p.length / 3; k++) this.m.push(mat); for (const k of idx) this.i.push(k + o);
    }
    // Skin a tube through superellipse sections [z, x, y, halfWidth, halfHeight, exponent].
    loft(sec, mat, N = 32, capStart = -1, capEnd = -1) {
      // Refine with Catmull-Rom so the hull reads as one smooth surface.
      const S = [], R = 5; for (let a = 0; a < sec.length - 1; a++) for (let r = 0; r < R; r++) {
        const f = r / R, q = k => sec[Math.min(sec.length - 1, Math.max(0, k))]; S.push(sec[a].map((_, c) => { const A = q(a - 1)[c], B = q(a)[c], C = q(a + 1)[c], D = q(a + 2)[c];
          const v = .5 * (2 * B + (C - A) * f + (2 * A - 5 * B + 4 * C - D) * f * f + (3 * B - A - 3 * C + D) * f * f * f); return Math.min(Math.max(B, C), Math.max(Math.min(B, C), v)); })); }
      S.push(sec[sec.length - 1]);
      const p = [], idx = [], ring = s => { for (let k = 0; k < N; k++) { const a = k / N * 6.283185, c = Math.cos(a), t = Math.sin(a), e = 2 / s[5]; p.push(s[1] + s[3] * Math.sign(c) * Math.abs(c) ** e, s[2] + s[4] * Math.sign(t) * Math.abs(t) ** e, s[0]); } };
      S.forEach(ring);
      for (let r = 0; r < S.length - 1; r++) for (let k = 0; k < N; k++) { const a = r * N + k, b = r * N + (k + 1) % N; idx.push(a, a + N, b, b, a + N, b + N); }
      this.add(p, idx, mat);
      const cap = (s, m) => { if (m < 0) return; const q = [s[1], s[2], s[0]], ix = []; for (let k = 0; k < N; k++) { const a = k / N * 6.283185, c = Math.cos(a), t = Math.sin(a), e = 2 / s[5]; q.push(s[1] + s[3] * Math.sign(c) * Math.abs(c) ** e, s[2] + s[4] * Math.sign(t) * Math.abs(t) ** e, s[0]); ix.push(0, k + 1, (k + 1) % N + 1); } this.add(q, ix, m); };
      cap(S[0], capStart); cap(S[S.length - 1], capEnd);
    }
    // Airfoil surface. root/tip: [leading xyz, trailing xyz]; up: thickness direction. Mirrored in x.
    wing(root, tip, thick, tipThick, up, mat) {
      const prof = [[0, 0], [.03, .45], [.12, .82], [.32, 1], [.6, .74], [.85, .3], [1, .04]], SP = 6;
      for (const s of [1, -1]) {
        const p = [], idx = [], n = prof.length;
        for (const side of [1, -1]) { const o = p.length / 3;
          for (let r = 0; r <= SP; r++) { const f = r / SP, th = thick + (tipThick - thick) * f;
            for (const [c, h] of prof) for (let k = 0; k < 3; k++) { const a = root[0][k] + (root[1][k] - root[0][k]) * c, b = tip[0][k] + (tip[1][k] - tip[0][k]) * c; p.push((a + (b - a) * f + up[k] * h * th * .5 * side) * (k === 0 ? s : 1)); } }
          for (let r = 0; r < SP; r++) for (let c = 0; c < n - 1; c++) { const a = o + r * n + c; side * s > 0 ? idx.push(a, a + n, a + 1, a + 1, a + n, a + n + 1) : idx.push(a, a + 1, a + n, a + 1, a + n + 1, a + n); }
        }
        this.add(p, idx, mat);
        const e = [], ei = []; for (const side of [1, -1]) for (const [c, h] of prof) for (let k = 0; k < 3; k++) e.push((tip[0][k] + (tip[1][k] - tip[0][k]) * c + up[k] * h * tipThick * .5 * side) * (k === 0 ? s : 1));
        for (let c = 0; c < n - 1; c++) ei.push(c, c + n, c + 1, c + 1, c + n, c + n + 1); this.add(e, ei, mat);
      }
    }
    geometry() {
      const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(this.p, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(this.n, 3));
      g.setAttribute('aMat', new THREE.Float32BufferAttribute(this.m, 1)); g.setIndex(this.i); return g;
    }
  }

  function jetGeometry() {
    const b = new Builder(), P = M.paint;
    b.loft([[-9.0, 0, -.22, .02, .02, 2], [-8.2, 0, -.19, .17, .15, 2], [-6.9, 0, -.12, .40, .36, 2], [-5.2, 0, -.03, .62, .58, 2.1], [-3.2, 0, .02, .82, .70, 2.3], [-1.0, 0, .02, 1.08, .68, 2.7],
      [1.5, 0, .02, 1.28, .66, 3], [4.2, 0, .02, 1.25, .60, 3], [6.3, 0, .02, 1.12, .50, 2.8]], P, 40, -1, M.dark);
    b.loft([[-5.9, 0, .36, .03, .03, 2], [-5.2, 0, .46, .30, .26, 2], [-4.2, 0, .55, .43, .46, 2], [-3.1, 0, .60, .43, .48, 2], [-2.0, 0, .58, .33, .36, 2], [-1.2, 0, .52, .2, .2, 2]], M.glass, 28);
    b.loft([[-2.7, 0, .50, .30, .30, 2], [-1.6, 0, .58, .36, .36, 2.1], [.6, 0, .55, .34, .32, 2.1], [3.6, 0, .48, .24, .22, 2], [6.0, 0, .36, .06, .08, 2]], M.accent, 20);
    for (const s of [-1, 1]) {
      b.loft([[-3.3, s * 1.22, -.16, .37, .44, 5], [-2.2, s * 1.22, -.15, .42, .46, 5], [0, s * 1.16, -.12, .46, .46, 4], [3, s * .98, -.06, .46, .44, 3.4], [5.6, s * .74, 0, .44, .42, 2.4]], P, 28, M.dark);
      b.loft([[5.7, s * .62, 0, .56, .54, 2], [6.5, s * .62, 0, .58, .57, 2], [7.5, s * .62, 0, .46, .46, 2]], M.metal, 32);
      b.loft([[7.5, s * .62, 0, .43, .43, 2], [6.7, s * .62, 0, .36, .36, 2]], M.dark, 32, -1, M.hot);
    }
    b.wing([[.95, .02, -1.6], [.95, .02, 5.0]], [[5.7, -.14, 3.1], [5.7, -.14, 4.75]], .34, .07, [0, 1, 0], P);
    b.wing([[.62, .08, -5.0], [.62, .08, .4]], [[1.75, .05, -1.0], [1.75, .05, .4]], .16, .07, [0, 1, 0], P);
    b.wing([[.85, .02, 5.0], [.85, .02, 7.2]], [[3.5, -.08, 6.7], [3.5, -.08, 7.9]], .17, .05, [0, 1, 0], P);
    b.wing([[.98, .30, 3.0], [.98, .30, 6.3]], [[1.85, 2.75, 5.6], [1.85, 2.75, 6.95]], .22, .06, [.94, -.33, 0], M.accent);
    for (const s of [-1, 1]) b.loft([[2.6, s * 5.72, -.14, .015, .015, 2], [3.2, s * 5.72, -.14, .07, .07, 2], [4.9, s * 5.72, -.14, .06, .06, 2], [5.5, s * 5.72, -.14, .015, .015, 2]], M.accent, 12);
    return b.geometry();
  }

  const JET_VERT = COMMON + /* glsl */`
  uniform mat4 modelMatrix; in vec3 position; in vec3 normal; in float aMat; out vec3 vP,vL,vN,vNL; out float vM;
  void main(){ vL=position; vNL=normal; vM=aMat; vN=mat3(modelMatrix)*normal; vP=(modelMatrix*vec4(position,1.)).xyz; gl_Position=uVP*vec4(vP,1.); }`;
  const JET_FRAG = COMMON + NOISE + /* glsl */`
  uniform vec3 uBase,uAccent; uniform float uBurn; in vec3 vP,vL,vN,vNL; in float vM; out vec4 o;
  float line(float x,float w){ float f=fwidth(x)+1e-4; float d=.5-abs(fract(x)-.5); return (1.-smoothstep(w,w+f,d))*min(1.,(w*2.)/f+.10); }
  void main(){
    vec3 V=normalize(uCam-vP),N=normalize(vN); if(dot(N,V)<0.) N=-N;
    vec3 l=vL; float ax=abs(l.x); int m=int(vM+.5);
    vec3 base=uBase,acc=uAccent; float metal=0.,rough=.36,coat=1.; vec3 alb; float occ=1.;
    if(m==0||m==1){
      alb=m==1?acc:base; bool wing=ax>1.3&&abs(l.y)<.55;
      // Livery: swept chevron across the wings, nose flash, trailing-edge band.
      float sw=l.z-ax*.92; float band=step(-.2,sw)*step(sw,.55)+step(.85,sw)*step(sw,1.02);
      if(m==0&&wing) alb=mix(alb,acc,sat(band)); if(m==0&&wing&&ax>4.7) alb=acc;
      if(m==0&&l.z<-6.6) alb=mix(acc*.12,alb,smoothstep(.02,.0,-l.z-7.6)); if(m==0&&!wing&&l.z>-6.6&&l.y>-.02&&l.y<.07) alb=acc;
      if(m==0&&!wing&&l.y>.34&&l.z<-5.) { alb=vec3(.02); coat=.15; rough=.6; }
      float pan=max(line(l.z*.62+.13,.008),wing?line(ax*.71,.007):line(atan(l.y,l.x)*1.27,.006));
      float worn=fbm(l.xz*vec2(2.2,.7)+l.y,4); alb*=mix(.86,1.05,worn); alb*=1.-.55*pan; rough=mix(rough+.16*(worn-.5),.7,pan);
      alb*=1.-.55*smoothstep(4.6,6.6,l.z)*smoothstep(1.7,.4,ax); // soot around the engines
      occ=wing?1.:mix(.7,1.,smoothstep(-.6,.4,l.y));
    } else if(m==2){ alb=vec3(.012,.012,.014); rough=.05; coat=1.; }
    else if(m==3){ metal=1.; coat=0.; float heat=smoothstep(5.7,7.5,l.z); alb=mix(vec3(.50,.47,.44),mix(vec3(.42,.26,.16),vec3(.20,.22,.36),smoothstep(.55,.95,heat)),smoothstep(.2,.8,heat)); rough=.30; float seg=line(atan(l.y,ax-.62)*2.228,.035); alb*=1.-.7*seg; }
    else { alb=vec3(.012); rough=.7; coat=0.; occ=.4; }
    float vis=sunVis(vP,9.);
    vec3 c=pbr(alb,rough,metal,N,V,vis,occ);
    if(coat>0.){ // clear coat: a second, near-mirror lobe over the paint
      float nv=max(dot(N,V),.02),F=(.04+.96*pow(1.-nv,5.))*coat; vec3 H=normalize(V+uSun); float nl=sat(dot(N,uSun));
      c=c*(1.-F)+skyAt(reflect(-V,N),.5)*F*occ+min(uSunE*vis*nl*F_Schlick(vec3(.04),sat(dot(V,H)))*D_GGX(sat(dot(N,H)),.012)*V_Smith(nl,nv,.012),vec3(50.))*coat;
    }
    if(m==5) c+=mix(vec3(9.,2.6,.5),vec3(10.,16.,34.),uBurn)*(.6+uBurn*1.8);
    o=vec4(c,1.);
  }`;

  let geo;
  class JetModel {
    constructor(base, accent) {
      geo ||= jetGeometry(); const c = h => new THREE.Color().setStyle(h, THREE.SRGBColorSpace);
      this.mat = J.material(JET_VERT, JET_FRAG, { uBase: { value: c(base) }, uAccent: { value: c(accent) }, uBurn: { value: 0 } }, { side: THREE.DoubleSide });
      this.mesh = new THREE.Mesh(geo, this.mat); this.mesh.frustumCulled = false; this.mesh.renderOrder = 0; this.mesh.rotation.order = 'YXZ';
    }
    pose(j, dt) {
      this.mesh.position.set(j.x, j.y, j.z); this.mesh.rotation.set(j.pitch, j.yaw, -j.roll);
      this.mesh.visible = !(j.crashed > 0); const u = this.mat.uniforms.uBurn; u.value = J.damp(u.value, j.boosting ? 1 : 0, 6, dt); this.mesh.updateMatrixWorld(true);
    }
  }

  // ------------------------------------------------------------------ gates
  const GATE_VERT = COMMON + /* glsl */`
  uniform mat4 modelMatrix; in vec3 position; in vec3 normal; in vec2 uv; out vec3 vP,vN; out vec2 vU; out vec3 vL;
  void main(){ vU=uv; vL=position; vN=mat3(modelMatrix)*normal; vP=(modelMatrix*vec4(position,1.)).xyz; gl_Position=uVP*vec4(vP,1.); }`;
  const GATE_FRAG = COMMON + /* glsl */`
  uniform float uState; uniform vec3 uGlow; in vec3 vP,vN,vL; in vec2 vU; out vec4 o;
  void main(){ vec3 V=normalize(uCam-vP),N=normalize(vN); float wear=texture(uDetail,vP.xy/9.).w;
    vec3 alb=mix(vec3(.62,.62,.60),vec3(.05),step(.5,fract(vU.x*3.+vU.y*.5))*step(.32,abs(vU.x-.5)));
    vec3 c=pbr(alb*(.7+.5*wear),.42,.0,N,V,sunVis(vP,9.),1.);
    float inner=step(length(vL.xy),59.6), chase=.55+.45*sin(vU.x*18.85-uTime*7.);
    float close=smoothstep(40.,420.,distance(vP,uCam)); c+=uGlow*inner*(uState>.5?(9.*chase+2.5)*mix(.35,1.6,close):2.2); o=vec4(c,0.); }`;
  const FILM_FRAG = COMMON + /* glsl */`
  uniform sampler2D uDepth; uniform vec2 uRes,uNF; uniform vec3 uGlow; in vec3 vP,vN,vL; in vec2 vU; out vec4 o;
  void main(){ float r=length(vL.xy)/58.; float hexd=max(abs(vL.x)*.866+abs(vL.y)*.5,abs(vL.y))/50.;
    float z=1./gl_FragCoord.w, d=textureLod(uDepth,gl_FragCoord.xy/uRes,0.).x; float sz=uNF.x*uNF.y/(uNF.y-d*(uNF.y-uNF.x)); if(z>sz) discard;
    float ring=pow(fract(hexd*2.2+uTime*.55),7.)*.16, edge=pow(sat(hexd),6.)*.55; float near=smoothstep(30.,260.,z);
    o=vec4(uGlow*(ring+edge)*1.6*near,0.); }`;

  function gateGeometry() { // six bevelled struts forming a hexagon, with a gap at each corner
    const p = [], uv = [], R = 60, W = 2.6, D = 3.4, sec = [[-W, -D * .5], [-W * .5, -D], [W * .5, -D], [W, -D * .5], [W, D * .5], [W * .5, D], [-W * .5, D], [-W, D * .5]];
    for (let s = 0; s < 6; s++) {
      const a = s * Math.PI / 3, b = a + Math.PI / 3, A = [Math.cos(a) * R, Math.sin(a) * R], B = [Math.cos(b) * R, Math.sin(b) * R], mx = (A[0] + B[0]) / 2, my = (A[1] + B[1]) / 2, l = Math.hypot(mx, my), nx = mx / l, ny = my / l;
      const at = (f, k) => { const g = .07 + f * .86, t = 1 - .45 * Math.max(0, Math.abs(f - .5) * 2 - .82) / .18; return [A[0] + (B[0] - A[0]) * g + nx * sec[k][0] * t, A[1] + (B[1] - A[1]) * g + ny * sec[k][0] * t, sec[k][1] * t]; };
      const st = [0, .09, .5, .91, 1];
      for (let q = 0; q < 4; q++) for (let k = 0; k < 8; k++) { const n = (k + 1) % 8, a0 = at(st[q], k), a1 = at(st[q + 1], k), b0 = at(st[q], n), b1 = at(st[q + 1], n);
        p.push(...a0, ...a1, ...b0, ...b0, ...a1, ...b1); uv.push(st[q], k / 8, st[q + 1], k / 8, st[q], n / 8, st[q], n / 8, st[q + 1], k / 8, st[q + 1], n / 8); }
      for (const f of [0, 1]) for (let k = 1; k < 7; k++) { p.push(...at(f, 0), ...at(f, k), ...at(f, k + 1)); uv.push(f, 0, f, 0, f, 0); }
    }
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(p, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.computeVertexNormals(); return g;
  }

  class Gates {
    constructor(scene, fxScene, post) {
      const g = gateGeometry(); this.pool = Array.from({ length: 5 }, () => { const m = new THREE.Mesh(g, J.material(GATE_VERT, GATE_FRAG, { uState: { value: 0 }, uGlow: { value: new THREE.Color() } }, { side: THREE.DoubleSide })); m.frustumCulled = false; scene.add(m); return m; });
      this.film = new THREE.Mesh(new THREE.CircleGeometry(57, 6), J.material(GATE_VERT, FILM_FRAG, Object.assign({ uGlow: { value: new THREE.Color(1, .16, .05) } }, post), { side: THREE.DoubleSide, transparent: true, depthTest: false, depthWrite: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor }));
      this.film.frustumCulled = false; fxScene.add(this.film); this.v = new THREE.Vector3(); this.next = new THREE.Vector3(); this.s = {};
    }
    update(race) {
      this.pool.forEach((m, k) => {
        const i = race.nextGate + k - 1, last = race.laps * race.gateCount; m.visible = i >= 1 && i <= last; if (!m.visible) return;
        const s = race.course.sample(race.gateS(i), this.s); m.position.set(s.x, s.y, s.z); this.v.set(s.x + s.tx, s.y + s.ty, s.z + s.tz); m.lookAt(this.v); m.updateMatrixWorld();
        const home = i % race.gateCount === 0; m.material.uniforms.uState.value = k === 1 ? 1 : 0; m.material.uniforms.uGlow.value.setRGB(...(k === 0 ? [.05, .05, .05] : home ? [.9, .9, 1] : [1, .13, .035]));
        if (k === 1) { this.next.copy(m.position); this.film.position.copy(m.position); this.film.quaternion.copy(m.quaternion); this.film.updateMatrixWorld(); }
      });
      this.film.visible = this.pool[1].visible;
    }
  }
  Object.assign(J, { JetModel, Gates });
})();
