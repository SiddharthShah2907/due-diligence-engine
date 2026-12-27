// Shared GLSL. Every material in the game includes COMMON, so terrain, sea, trees, jets and
// clouds are all lit by the same sun, the same sky and the same shadow data.
'use strict';
window.J = window.J || {};

J.glsl = {};

J.glsl.NOISE = /* glsl */`
uvec3 pcg3(uvec3 v){ v=v*1664525u+1013904223u; v.x+=v.y*v.z; v.y+=v.z*v.x; v.z+=v.x*v.y; v^=v>>16u; v.x+=v.y*v.z; v.y+=v.z*v.x; v.z+=v.x*v.y; return v; }
vec3 hash33(ivec3 p){ return vec3(pcg3(uvec3(p)) >> 8u) / 16777216.0; }
vec2 hash22(ivec2 p){ return hash33(ivec3(p, 17)).xy; }
float hash12(ivec2 p){ return hash33(ivec3(p, 43)).x; }
float vnoise(vec2 p){
  ivec2 i=ivec2(floor(p)); vec2 f=fract(p); f=f*f*f*(f*(f*6.-15.)+10.);
  return mix(mix(hash12(i),hash12(i+ivec2(1,0)),f.x),mix(hash12(i+ivec2(0,1)),hash12(i+ivec2(1,1)),f.x),f.y);
}
float fbm(vec2 p,int o){ float a=.5,s=0.,n=0.; for(int i=0;i<o;i++){ s+=a*vnoise(p); n+=a; a*=.5; p=mat2(1.6,1.2,-1.2,1.6)*p+7.3; } return s/n; }
float ridged(vec2 p,int o){ float a=.5,s=0.,n=0.,w=1.; for(int i=0;i<o;i++){ float r=1.-abs(vnoise(p)*2.-1.); r*=r; s+=a*r*w; n+=a; w=clamp(r*1.6,0.,1.); a*=.5; p=mat2(1.6,1.2,-1.2,1.6)*p+3.1; } return s/n; }
`;

J.glsl.COMMON = /* glsl */`
precision highp float; precision highp int; precision highp sampler2D; precision highp sampler3D;
#define PI 3.14159265359
#define sat(x) clamp(x,0.,1.)
uniform mat4 uVP; uniform vec3 uCam; uniform float uTime; uniform float uWorld;
uniform sampler2D uHeight;   // x: height, yz: gradient, w: erosion (gully < 0 < ridge)
uniform sampler2D uShade;    // x: altitude below which a point is in mountain shadow, y: ambient occlusion
uniform sampler2D uSky;      // baked atmosphere, lat-long, mip-mapped for rough reflections
uniform sampler2D uDetail;   // tiling rock detail: height, d/dx, d/dy, soft fbm
uniform sampler2D uRipple;   // tiling water ripples: height, d/dx, d/dy
uniform sampler3D uNoise3;   // tiling Perlin-Worley + Worley octaves
uniform vec3 uSun; uniform vec3 uSunE; uniform vec3 uSH[9];
uniform vec4 uCloud;         // base altitude, top altitude, coverage, density
uniform float uSnow;         // snow line altitude
uniform float uHaze;         // aerosol multiplier
const vec3 BETA_R = vec3(5.802,13.558,33.1)*1e-6;
const float BETA_M = 3.996e-6;

vec2 worldUV(vec2 p){ return p/uWorld+.5; }
float terrainH(vec2 p){ return textureLod(uHeight,worldUV(p),0.).x; }

vec2 skyUV(vec3 d){ return vec2(atan(d.z,d.x)/(2.*PI)+.5, .5+.5*sign(d.y)*sqrt(abs(d.y))); }
vec3 skyAt(vec3 d,float lod){ return textureLod(uSky,skyUV(d),lod).rgb; }

vec3 irradiance(vec3 n){
  vec3 r = uSH[0]*.886227 + 1.023328*(uSH[1]*n.y+uSH[2]*n.z+uSH[3]*n.x)
    + .858086*(uSH[4]*n.x*n.y+uSH[5]*n.y*n.z+uSH[7]*n.x*n.z)
    + uSH[6]*(.743125*n.z*n.z-.247708) + .429043*uSH[8]*(n.x*n.x-n.y*n.y);
  return max(r,vec3(0.));
}

float cloudCover(vec2 p){
  vec2 q=p+uTime*vec2(11.,5.);
  q+=(textureLod(uNoise3,vec3(q/7300.,.15),0.).gb-.5)*1500.+(textureLod(uNoise3,vec3(q/2100.,.55),0.).gb-.5)*420.;
  float n=textureLod(uNoise3,vec3(q/11000.,.35),0.).r*.62+textureLod(uNoise3,vec3(q/4100.,.7),0.).r*.38;
  return sat((n-(1.09-uCloud.z))/.13);
}
float cloudShadow(vec3 p){
  float mid=uCloud.x+(uCloud.y-uCloud.x)*.3;
  if(p.y>mid) return 1.;
  vec2 q=p.xz+uSun.xz*min((mid-p.y)/max(uSun.y,.12),6000.);
  return 1.-.72*smoothstep(.15,.8,cloudCover(q));
}
float mountainVis(vec3 p,float soft){
  float c=textureLod(uShade,worldUV(p.xz),0.).x;
  return smoothstep(-soft,soft,p.y-c);
}
float sunVis(vec3 p,float soft){ return mountainVis(p,soft)*cloudShadow(p); }

// --- Cook-Torrance GGX with split-sum style environment term ---
float D_GGX(float nh,float a){ float a2=a*a, d=nh*nh*(a2-1.)+1.; return a2/(PI*d*d+1e-7); }
float V_Smith(float nl,float nv,float a){ float k=a*.5; return .25/((nl*(1.-k)+k)*(nv*(1.-k)+k)+1e-5); }
vec3 F_Schlick(vec3 f0,float c){ return f0+(1.-f0)*pow(1.-c,5.); }
vec3 envBRDF(vec3 f0,float rough,float nv){
  vec4 r=rough*vec4(-1.,-.0275,-.572,.022)+vec4(1.,.0425,1.04,-.04);
  float a=min(r.x*r.x,exp2(-9.28*nv))*r.x+r.y; vec2 ab=vec2(-1.04,1.04)*a+r.zw;
  return f0*ab.x+ab.y;
}
vec3 pbr(vec3 albedo,float rough,float metal,vec3 N,vec3 V,float vis,float ao){
  vec3 H=normalize(uSun+V); float nl=sat(dot(N,uSun)), nv=max(dot(N,V),.02), nh=sat(dot(N,H)), vh=sat(dot(V,H));
  vec3 f0=mix(vec3(.04),albedo,metal); float a=max(rough*rough,.004);
  vec3 F=F_Schlick(f0,vh);
  vec3 spec=F*D_GGX(nh,a)*V_Smith(nl,nv,a);
  vec3 diff=(1.-F)*(1.-metal)*albedo/PI;
  vec3 col=(diff+min(spec,vec3(40.)))*uSunE*nl*vis;
  vec3 R=reflect(-V,N);
  col+=albedo*(1.-metal)*irradiance(N)/PI*ao;
  col+=skyAt(R,rough*6.)*envBRDF(f0,rough,nv)*ao*ao;
  return col;
}
float hgPhase(float c,float g){ float g2=g*g; return (1.-g2)/(4.*PI*pow(1.+g2-2.*g*c,1.5)); }
float ign(vec2 p){ return fract(52.9829189*fract(dot(p,vec2(.06711056,.00583715)))); }

float forestMask(vec2 p,float h,vec2 g){
  float slope=length(g);
  float patchy=textureLod(uDetail,p/1900.,0.).w;
  return smoothstep(9.,24.,h)*(1.-smoothstep(uSnow*.55,uSnow*.8,h+patchy*90.))*(1.-smoothstep(.55,.95,slope))*smoothstep(.40,.56,patchy);
}
`;

J.glsl.FSQ = /* glsl */`
in vec3 position; out vec2 vUv;
void main(){ vUv=position.xy*.5+.5; gl_Position=vec4(position.xy,0.,1.); }
`;
