// Afterburners, wingtip vapour, spray, sparks and air streaks. Drawn after the atmosphere,
// depth-tested by hand against the scene depth so particles fade softly into surfaces.
'use strict';
(function () {
  const { COMMON, NOISE } = J.glsl, V3 = THREE.Vector3;
  const SOFT = /* glsl */`uniform sampler2D uDepth; uniform vec2 uRes,uNF;
  float soft(float k){ float z=1./gl_FragCoord.w,d=textureLod(uDepth,gl_FragCoord.xy/uRes,0.).x; float s=uNF.x*uNF.y/(uNF.y-d*(uNF.y-uNF.x)); return sat((s-z)*k); }`;
  const blend = (extra = {}) => Object.assign({ transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide, blending: THREE.CustomBlending,
    blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, blendSrcAlpha: THREE.ZeroFactor, blendDstAlpha: THREE.OneFactor }, extra);

  const FLAME_VERT = COMMON + `uniform mat4 modelMatrix; uniform float uBurn; in vec3 position; in vec2 uv; out vec2 vU; out vec3 vP,vN;
  void main(){ vU=uv; vec3 p=position; p.z*=mix(1.6,7.5,uBurn)*(1.+.06*sin(uTime*71.)); p.xy*=mix(.8,1.05,uBurn); vN=mat3(modelMatrix)*vec3(position.xy,0.); vP=(modelMatrix*vec4(p+vec3(0.,0.,7.3),1.)).xyz; vP+=mat3(modelMatrix)*vec3(uv.x<.5?-.62:.62,0.,0.); gl_Position=uVP*vec4(vP,1.); }`;
  const FLAME_FRAG = COMMON + SOFT + `uniform float uBurn; in vec2 vU; in vec3 vP,vN; out vec4 o;
  void main(){ float t=vU.y, f=pow(abs(dot(normalize(vN),normalize(uCam-vP))),1.6); float n=texture(uDetail,vec2(fract(vU.x*2.)*.4+vU.x,t*.5-uTime*3.)).w;
    float dia=.65+.6*pow(.5+.5*cos(t*34.),3.)*uBurn; float a=f*pow(1.-t,1.7)*(.6+.8*n)*dia;
    vec3 c=mix(vec3(2.4,.75,.20),mix(vec3(4.5,8.,20.),vec3(14.,4.2,1.),smoothstep(.12,.75,t)),uBurn); o=vec4(c*a*mix(.7,1.7,uBurn)*soft(4.),a*.0+min(a,1.)*.85); }`;

  class Flame {
    constructor(scene, post) {
      const g = new THREE.BufferGeometry(), p = [], u = [], ix = [], N = 18, S = 12;
      for (const e of [0, .5]) { const o = p.length / 3; for (let s = 0; s <= S; s++) for (let k = 0; k <= N; k++) { const t = s / S, a = k / N * 6.2832, r = .42 * (1 - t * t) * (1 + .35 * t); p.push(Math.cos(a) * r, Math.sin(a) * r, t); u.push(e + k / N * .49, t); }
        for (let s = 0; s < S; s++) for (let k = 0; k < N; k++) { const a = o + s * (N + 1) + k; ix.push(a, a + 1, a + N + 1, a + 1, a + N + 2, a + N + 1); } }
      g.setAttribute('position', new THREE.Float32BufferAttribute(p, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(u, 2)); g.setIndex(ix);
      // Writes the "attached to a jet" mask so motion blur leaves the plume crisp.
      this.mesh = new THREE.Mesh(g, J.material(FLAME_VERT, FLAME_FRAG, Object.assign({ uBurn: { value: 0 } }, post), blend({ blendDst: THREE.OneFactor, blendSrcAlpha: THREE.OneFactor }))); this.mesh.frustumCulled = false; scene.add(this.mesh);
    }
    follow(model) { this.mesh.visible = model.mesh.visible; this.mesh.matrixAutoUpdate = false; this.mesh.matrix.copy(model.mesh.matrixWorld); this.mesh.matrixWorld.copy(this.mesh.matrix); this.mesh.material.uniforms.uBurn.value = model.mat.uniforms.uBurn.value; }
  }

  // Wingtip ribbons
  const LEN = 56;
  class Trails {
    constructor(scene, post, jets) {
      this.n = jets * 2; const v = this.n * LEN * 2; this.pos = new Float32Array(v * 3); this.dir = new Float32Array(v * 3); this.dat = new Float32Array(v * 2);
      const g = new THREE.BufferGeometry(), ix = []; for (let t = 0; t < this.n; t++) for (let i = 0; i < LEN - 1; i++) { const a = (t * LEN + i) * 2; ix.push(a, a + 1, a + 2, a + 1, a + 3, a + 2); }
      for (const [k, a, s] of [['position', this.pos, 3], ['aDir', this.dir, 3], ['aDat', this.dat, 2]]) g.setAttribute(k, new THREE.BufferAttribute(a, s).setUsage(THREE.DynamicDrawUsage)); g.setIndex(ix); this.g = g;
      const m = new THREE.Mesh(g, J.material(COMMON + `in vec3 position,aDir; in vec2 aDat; out vec2 vD; out vec3 vP; void main(){ vec3 s=normalize(cross(aDir+1e-5,uCam-position)); vD=aDat; vP=position+s*aDat.x; gl_Position=uVP*vec4(vP,1.); }`,
        COMMON + SOFT + `in vec2 vD; in vec3 vP; out vec4 o; void main(){ float a=vD.y*soft(.6); a*=smoothstep(3.,14.,distance(vP,uCam)); vec3 c=(irradiance(vec3(0.,1.,0.))*.5+uSunE*mountainVis(vP,9.)*(hgPhase(dot(normalize(vP-uCam),uSun),.6)*2.+.10))/PI*1.3; o=vec4(c*a,a); }`, post, blend()));
      m.frustumCulled = false; scene.add(m); this.h = Array.from({ length: this.n }, () => []); this.v = new V3();
    }
    reset() { this.h.forEach(a => a.length = 0); }
    update(jets, models) {
      let k = 0;
      jets.forEach((j, q) => { for (const s of [-1, 1]) {
        const t = q * 2 + (s > 0 ? 1 : 0), H = this.h[t], p = this.v.set(s * 5.75, -.14, 5.2).applyMatrix4(models[q].mesh.matrixWorld);
        if (j.crashed > 0) H.length = 0;
        // Vapour thickens with g-load, boost and low, humid air.
        const a = Math.min(.75, .05 + Math.abs(Math.sin(j.roll)) * .38 + (j.boosting ? .34 : 0) + (j.low ? .10 : 0));
        if (!H.length || Math.hypot(H[0][0] - p.x, H[0][1] - p.y, H[0][2] - p.z) > 7) { if (H.length && Math.hypot(H[0][0] - p.x, H[0][2] - p.z) > 120) H.length = 0; H.unshift([p.x, p.y, p.z, a]); if (H.length > LEN - 1) H.pop(); }
        for (let i = 0; i < LEN; i++) {
          const c = i === 0 ? [p.x, p.y, p.z, a] : H[Math.min(i - 1, H.length - 1)], n = H[Math.min(i, H.length - 1)], b = i === 0 ? n : i === 1 ? [p.x, p.y, p.z] : H[Math.min(i - 2, H.length - 1)];
          const f = i / (LEN - 1), al = i >= H.length ? 0 : c[3] * (1 - f) ** 1.5 * Math.min(1, i * .5 + .3), w = .06 + f * .85;
          for (const e of [-1, 1]) { this.pos.set([c[0], c[1], c[2]], k * 3); this.dir.set([b[0] - n[0], b[1] - n[1], b[2] - n[2]], k * 3); this.dat[k * 2] = w * e; this.dat[k * 2 + 1] = al; k++; }
        } } });
      for (const n of ['position', 'aDir', 'aDat']) this.g.attributes[n].needsUpdate = true;
    }
  }

  // Pooled billboards. col.w = 0 burns additively, 1 covers like smoke or spray.
  class Particles {
    constructor(scene, post, max = 700) {
      this.max = max; this.p = []; const g = new THREE.InstancedBufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute([-1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0], 3)); g.setIndex([0, 1, 2, 0, 2, 3]);
      this.a = new THREE.InstancedBufferAttribute(new Float32Array(max * 4), 4); this.c = new THREE.InstancedBufferAttribute(new Float32Array(max * 4), 4); this.d = new THREE.InstancedBufferAttribute(new Float32Array(max * 2), 2);
      g.setAttribute('aPos', this.a); g.setAttribute('aCol', this.c); g.setAttribute('aDat', this.d); this.g = g;
      const m = new THREE.Mesh(g, J.material(COMMON + `uniform vec3 uRight,uUp; in vec3 position; in vec4 aPos,aCol; in vec2 aDat; out vec2 vU,vD; out vec4 vC; out vec3 vP; void main(){ vU=position.xy; vC=aCol; vD=aDat; float c=cos(aDat.x*6.),s=sin(aDat.x*6.); vec2 q=mat2(c,-s,s,c)*position.xy*aPos.w; vP=aPos.xyz+uRight*q.x+uUp*q.y; gl_Position=uVP*vec4(vP,1.); }`,
        COMMON + SOFT + `in vec2 vU,vD; in vec4 vC; in vec3 vP; out vec4 o; void main(){ float r=length(vU); float n=texture(uDetail,vU*.16+vD.x*5.).w; float a=smoothstep(1.,.15,r+(n-.5)*1.3)*smoothstep(1.,.6,r)*vD.y*soft(.35)*smoothstep(2.,9.,distance(vP,uCam)); vec3 c=vC.rgb;
          if(vC.w>.5) c*=(irradiance(vec3(0.,1.,0.))+uSunE*mountainVis(vP,9.)*(.35+hgPhase(dot(normalize(vP-uCam),uSun),.55)*3.))/PI; o=vec4(c*a,a*vC.w); }`, post, blend()));
      m.frustumCulled = false; scene.add(m); this.mesh = m;
    }
    add(x, y, z, vx, vy, vz, size, grow, life, col, lit, drag = 1, g = 0) { if (this.p.length >= this.max) this.p.shift(); this.p.push({ x, y, z, vx, vy, vz, size, grow, life, max: life, col, lit, drag, g, r: Math.random() }); }
    update(dt) {
      this.p = this.p.filter(p => (p.life -= dt) > 0);
      this.p.forEach((p, i) => { const k = Math.exp(-p.drag * dt); p.vx *= k; p.vy = p.vy * k - p.g * dt; p.vz *= k; p.x += p.vx * dt; p.y += p.vy * dt; p.z += p.vz * dt; p.size += p.grow * dt;
        const f = p.life / p.max; this.a.array.set([p.x, p.y, p.z, p.size], i * 4); this.c.array.set([...p.col, p.lit], i * 4); this.d.array.set([p.r, Math.min(1, f * 1.6) * Math.min(1, (1 - f) * 9 + .25) * (p.lit ? .55 : 1)], i * 2); });
      this.g.instanceCount = this.p.length; this.mesh.visible = this.p.length > 0; this.a.needsUpdate = this.c.needsUpdate = this.d.needsUpdate = true;
    }
    spray(j, dt) { // rooster tail when skimming the sea
      if (j.alt > 26) return; const k = (1 - j.alt / 26), n = Math.floor(k * 170 * dt + Math.random()); const sx = -j.fz, sz = j.fx;
      for (let i = 0; i < n; i++) { const s = Math.random() < .5 ? -1 : 1, b = Math.random() * 12 - 4, w = 1.5 + Math.random() * 4; this.add(j.x - j.fx * b + sx * s * w, .6, j.z - j.fz * b + sz * s * w, j.fx * j.speed * .84 + sx * s * (6 + Math.random() * 12), 9 + Math.random() * 15 * k + 5, j.fz * j.speed * .84 + sz * s * (6 + Math.random() * 12), 1.2, 7, .7 + Math.random() * .6, [.75, .8, .83], 1, .9, 22); }
    }
    sparks(j) { for (let i = 0; i < 5; i++) this.add(j.x, j.y - 1, j.z, j.fx * j.speed * .7 + (Math.random() - .5) * 50, Math.random() * 30, j.fz * j.speed * .7 + (Math.random() - .5) * 50, .22, 0, .5, [30, 11, 2.5], 0, .5, 30); }
    explode(x, y, z) {
      const r = () => Math.random() - .5;
      for (let i = 0; i < 46; i++) this.add(x + r() * 8, y + r() * 6, z + r() * 8, r() * 34, r() * 20 + 16, r() * 34, 4, 10, 1.6 + Math.random() * 1.6, [.10, .09, .085], 1, 1.4);
      for (let i = 0; i < 46; i++) this.add(x + r() * 6, y + r() * 6, z + r() * 6, r() * 60, r() * 50 + 20, r() * 60, 3, 14, .5 + Math.random() * .6, [9, 2.6, .5], 0, 2.5);
      for (let i = 0; i < 70; i++) this.add(x, y, z, r() * 190, r() * 130 + 60, r() * 190, .35, 0, .8 + Math.random() * .8, [34, 13, 3], 0, .6, 40);
    }
  }

  // Dust motes stretched along the relative wind: the main cue for raw speed over open water.
  class Streaks {
    constructor(scene, post, n = 220) {
      const g = new THREE.InstancedBufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute([0, -1, 0, 1, -1, 0, 1, 1, 0, 0, 1, 0], 3)); g.setIndex([0, 1, 2, 0, 2, 3]);
      g.setAttribute('aSeed', new THREE.InstancedBufferAttribute(Float32Array.from({ length: n * 3 }, Math.random), 3));
      this.u = { uVel: { value: new V3() }, uAmt: { value: 0 } };
      const m = this.mesh = new THREE.Mesh(g, J.material(COMMON + `uniform vec3 uVel; in vec3 position,aSeed; out vec2 vU; out float vA; void main(){ const float B=110.; vec3 q=(fract(aSeed-uCam/B)-.5)*B; vec3 a=uCam+q, d=uVel*.022; vec3 s=normalize(cross(d+1e-4,q)); vec3 p=a+d*(position.x-.5)+s*position.y*.018; vU=position.xy; float r=length(q); vA=smoothstep(6.,18.,r)*smoothstep(55.,30.,r); gl_Position=uVP*vec4(p,1.); }`,
        COMMON + SOFT + `uniform float uAmt; in vec2 vU; in float vA; out vec4 o; void main(){ float a=vA*uAmt*sin(vU.x*PI)*(1.-vU.y*vU.y)*soft(1.); o=vec4(irradiance(vec3(0.,1.,0.))/PI*a,0.); }`, Object.assign({}, this.u, post), blend()));
      m.frustumCulled = false; scene.add(m);
    }
    update(j) { this.u.uVel.value.set(j.fx, j.fy, j.fz).multiplyScalar(j.speed); this.u.uAmt.value = J.clamp((j.speed - 120) / 260, 0, 1) * .8; }
  }
  Object.assign(J, { Flame, Trails, Particles, Streaks });
})();
