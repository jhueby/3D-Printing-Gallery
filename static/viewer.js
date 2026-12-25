// Small WebGL2 part viewer: orbit, pan, zoom, section cut, measure, hide parts. No libraries.
const VS = `#version 300 es
layout(location=0) in vec3 p; layout(location=1) in vec3 n;
uniform mat4 view, proj; uniform vec3 lo; uniform float scale;
out vec3 vn, vp, wp;
void main(){ wp = p*scale+lo; vec4 v = view*vec4(wp,1.); vp = v.xyz; vn = mat3(view)*n; gl_Position = proj*v; }`;
const FS = `#version 300 es
precision highp float; precision highp int;
in vec3 vn, vp, wp;
uniform vec3 color; uniform float id; uniform vec4 cut; uniform float cutOn, cutPx, lit; uniform vec3 cutN;
layout(location=0) out vec4 o; layout(location=1) out vec4 on; layout(location=2) out uvec4 od;
void main(){
  if (cutOn > .5 && dot(cut.xyz, wp) > cut.w) discard;
  vec3 n = normalize(vn); vec3 c = color;
  if (!gl_FrontFacing) {
    if (cutOn > .5) {                                   // looking at the inside: draw it as a hatched cut face
      n = normalize(cutN);
      float h = step(.5, fract((gl_FragCoord.x + gl_FragCoord.y) / cutPx));
      c = mix(vec3(.86,.42,.20), vec3(.70,.31,.13), h);
      o = vec4(c, 1.); on = vec4(n*.5+.5, id); od = uvec4(floatBitsToUint(-vp.z)); return;
    }
    n = -n;
  }
  vec3 v = normalize(-vp);
  float key = max(dot(n, normalize(vec3(-.45,.75,.62))), 0.), fill = max(dot(n, normalize(vec3(.8,.1,.5))), 0.);
  float sky = .5 + .5*n.y;
  float spec = pow(max(dot(n, normalize(normalize(vec3(-.45,.75,.62))+v)), 0.), 24.) * .10;
  float rim = pow(1. - max(dot(n, v), 0.), 3.) * .07;
  o = vec4(c * (.34 + .24*sky + .50*key + .14*fill) + spec + rim, 1.);
  on = vec4(n*.5+.5, id); od = uvec4(floatBitsToUint(-vp.z));
}`;
const PFS = `#version 300 es
precision highp float; precision highp int;
in vec3 vn, vp, wp; uniform vec2 mid; uniform float half_, px;
layout(location=0) out vec4 o; layout(location=1) out vec4 on; layout(location=2) out uvec4 od;
float line(vec2 q, float s, float w){ vec2 d = abs(fract(q/s-.5)-.5)*s; vec2 f = fwidth(q)*w; vec2 a = 1.-smoothstep(f*.5, f*1.5, d); return max(a.x,a.y); }
float hash(vec2 q){ return fract(sin(dot(floor(q), vec2(12.99,78.23)))*43758.5); }
void main(){
  vec2 q = wp.xy - mid; vec2 e = abs(q) - (half_ - 6.);
  if (length(max(e,0.)) > 6.) discard;
  float fine = clamp(1.6 - fwidth(q.x)*2.5, 0., 1.);
  vec3 c = vec3(.60,.50,.31) * (1. + (hash(wp.xy*2.2) - .5)*.16*fine);
  c = mix(c, vec3(.42,.34,.20), line(q, 10., 1.)*.22*fine + line(q, 50., 1.3)*.42);
  o = vec4(c, 1.); on = vec4(normalize(vn)*.5+.5, 0.); od = uvec4(floatBitsToUint(-vp.z));
}`;
const QVS = `#version 300 es
out vec2 uv; void main(){ vec2 p = vec2((gl_VertexID<<1)&2, gl_VertexID&2); uv = p; gl_Position = vec4(p*2.-1.,0.,1.); }`;
const QFS = `#version 300 es
precision highp float; precision highp int; precision highp usampler2D;
in vec2 uv; uniform sampler2D c, n; uniform usampler2D d; uniform vec2 px; uniform float w, edges, foc, span; out vec4 o;
float dep(vec2 q){ uint u = texture(d, q).r; return u == 0u ? 1e6 : uintBitsToFloat(u); }
void main(){
  vec4 col = texture(c, uv); float d0 = dep(uv); vec4 n0 = texture(n, uv);
  float e = 0.;
  vec2 dir[4] = vec2[4](vec2(1,0), vec2(0,1), vec2(-1,0), vec2(0,-1));
  if (edges > .5) for (int i=0;i<4;i++) {
    vec2 q = uv + dir[i]*px*w; float d1 = dep(q); vec4 n1 = texture(n, q);
    if (d1 > 9e5 && d0 > 9e5) continue;
    float dn = length(n0.xyz-n1.xyz)*2.;
    float slope = 1. - abs(n0.z*2.-1.);
    float k = max(smoothstep(.30,.62,dn), smoothstep(.006, .016, abs(d0-d1)/span/(.6+5.*slope*slope)));
    if (abs(n0.a-n1.a) > .002) k = max(k, .9);
    e = max(e, k);
  }
  float ao = 0.;
  if (d0 < 9e5) for (int i=0;i<12;i++) {
    float a = float(i)*2.4, r = (float(i)+1.)/12.;
    vec2 q = uv + vec2(cos(a),sin(a))*r*r*foc*span*.05/d0*vec2(px.x/px.y,1.);
    float dd = d0 - dep(q); ao += smoothstep(span*.002, span*.012, dd) * (1.-smoothstep(span*.03, span*.10, dd));
  }
  col.rgb *= 1. - ao/12.*.55;
  float lum = dot(col.rgb, vec3(.3,.59,.11));
  vec3 ink = lum < .26 && n0.a > 0. ? vec3(.62,.64,.67) : vec3(.09,.08,.07);
  float a = max(col.a, e*.9);
  vec3 rgb = mix(col.rgb, ink, e * (lum < .26 && n0.a > 0. ? .55 : .78));
  if (col.a < .5) rgb = vec3(.09,.08,.07);
  o = vec4(rgb*a, a);
}`;

const sub = (a, b) => [a[0]-b[0], a[1]-b[1], a[2]-b[2]], dot = (a, b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
const unit = a => { const l = Math.hypot(...a) || 1; return a.map(x => x/l); };
export const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i+2), 16)/255);

export function parse(buf) {
  const n = new DataView(buf).getUint32(0, true), head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)));
  let o = 4 + n;
  const pos = new Uint16Array(buf, o, head.verts*4); o += head.verts*8;
  const nor = new Int8Array(buf, o, head.verts*4); o += head.verts*4;
  return { ...head, pos, nor, idx: new Uint32Array(buf, o, head.indices) };
}

export const VIEWS = { angle: [-0.62, 0.52], front: [0, 0], back: [Math.PI, 0], left: [-Math.PI/2, 0], right: [Math.PI/2, 0], top: [0, Math.PI/2 - 1e-4], under: [0, -Math.PI/2 + 1e-4] };

export class Viewer {
  constructor(canvas, { plate = true, interactive = true, onDraw } = {}) {
    this.cv = canvas; this.onDraw = onDraw; this.plate = plate; this.edges = true; this.cut = null; this.hidden = new Set(); this.mesh = null; this.pad = 0;   // pad: pixels at the bottom covered by controls
    const gl = this.gl = canvas.getContext("webgl2", { alpha: true, premultipliedAlpha: true, antialias: false, preserveDrawingBuffer: !interactive });
    if (!gl) throw new Error("This browser can't show 3D (WebGL 2 is off).");
    this.setup();
    canvas.addEventListener("webglcontextlost", e => { e.preventDefault(); this.lost = true; });
    canvas.addEventListener("webglcontextrestored", () => { this.lost = false; this.setup(); if (this.mesh) this.upload(); this.draw(); });
    this.still = !interactive;
    [this.yaw, this.pitch] = VIEWS.angle; this.target = [0, 0, 0]; this.dist = 100; this.span = 50;
    if (interactive) { this.input(); this.ro = new ResizeObserver(() => this.draw()); this.ro.observe(canvas); }
  }
  setup() {
    const gl = this.gl, prog = (v, f) => {
      const p = gl.createProgram();
      for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(x)); gl.attachShader(p, x); }
      gl.linkProgram(p); const u = {}; const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS) || 0;
      for (let i = 0; i < n; i++) { const a = gl.getActiveUniform(p, i).name; u[a] = gl.getUniformLocation(p, a); } return { p, u };
    };
    this.pp = prog(VS, FS); this.pl = prog(VS, PFS); this.pq = prog(QVS, QFS); this.fb = null; this.empty = gl.createVertexArray();
    this.plateVao = gl.createVertexArray(); gl.bindVertexArray(this.plateVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1,0, 1,-1,0, 1,1,0, -1,-1,0, 1,1,0, -1,1,0]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0); gl.bindVertexArray(null);
  }
  targets(w, h) {
    const gl = this.gl;
    if (this.fb && this.fw === w && this.fh === h) return;
    if (this.fb) { gl.deleteFramebuffer(this.fb); this.tex.forEach(t => gl.deleteTexture(t)); gl.deleteRenderbuffer(this.rb); }
    this.fw = w; this.fh = h; this.fb = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, this.fb);
    this.tex = [gl.RGBA8, gl.RGBA8, gl.R32UI].map((f, i) => {
      const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); gl.texStorage2D(gl.TEXTURE_2D, 1, f, w, h);
      for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
      for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0 + i, gl.TEXTURE_2D, t, 0); return t;
    });
    this.rb = gl.createRenderbuffer(); gl.bindRenderbuffer(gl.RENDERBUFFER, this.rb); gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT24, w, h);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, this.rb);
    gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1, gl.COLOR_ATTACHMENT2]);
  }
  load(mesh, keepView) {
    this.mesh = mesh; this.hidden.clear(); this.cut = null; this.upload(); if (!keepView) this.view("angle"); else this.draw();
  }
  upload() {
    const gl = this.gl, m = this.mesh;
    if (this.vao) { gl.deleteVertexArray(this.vao); this.bufs.forEach(b => gl.deleteBuffer(b)); }
    this.vao = gl.createVertexArray(); gl.bindVertexArray(this.vao); this.bufs = [0, 1, 2].map(() => gl.createBuffer());
    gl.bindBuffer(gl.ARRAY_BUFFER, this.bufs[0]); gl.bufferData(gl.ARRAY_BUFFER, m.pos, gl.STATIC_DRAW); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.UNSIGNED_SHORT, false, 8, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.bufs[1]); gl.bufferData(gl.ARRAY_BUFFER, m.nor, gl.STATIC_DRAW); gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 3, gl.BYTE, true, 4, 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.bufs[2]); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, m.idx, gl.STATIC_DRAW); gl.bindVertexArray(null);
  }
  bounds() {
    const s = this.mesh.items.filter((_, i) => !this.hidden.has(i)), b = s.length ? s : this.mesh.items;
    return [[0, 1, 2].map(k => Math.min(...b.map(i => i.lo[k]))), [0, 1, 2].map(k => Math.max(...b.map(i => i.hi[k])))];
  }
  view(name) { [this.yaw, this.pitch] = VIEWS[name]; this.fit(); }
  fit() {
    if (!this.mesh) return;
    const [lo, hi] = this.bounds(); this.target = lo.map((v, i) => (v + hi[i])/2); this.span = Math.hypot(...sub(hi, lo)) || 1;
    const { r, u, e } = this.axes(), H = this.cv.clientHeight || this.cv.height, free = H ? 1 - this.pad/H : 1, tv = Math.tan(this.fov/2)*free, a = (this.cv.clientWidth || this.cv.width) / (H*free) || 1;
    // a few thousand real corners: a bounding box leaves a lot of empty space around round or scattered parts
    const m = this.mesh, P = []; let n = 0; for (const [q, it] of m.items.entries()) if (!this.hidden.has(q)) n += it.count;
    const step = Math.max(1, Math.floor(n/4000));
    for (const [q, it] of m.items.entries()) if (!this.hidden.has(q)) for (let o = it.first; o < it.first + it.count; o += step) { const v = m.idx[o]*4, c = sub([0, 1, 2].map(x => m.pos[v+x]*m.scale + m.lo[x]), this.target); P.push([dot(c, r), dot(c, u), dot(c, e)]); }
    // still pictures are also centred on what is visible; the turning view keeps the part's middle as its pivot
    let sx = 0, sy = 0, d = 0;
    for (let pass = 0; pass < (this.still ? 6 : 1); pass++) {
      if (pass) { let x0 = 9e9, x1 = -9e9, y0 = 9e9, y1 = -9e9; for (const c of P) { const z = d - c[2], x = (c[0]-sx)/z, y = (c[1]-sy)/z; x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); } sx += (x0+x1)/2*d; sy += (y0+y1)/2*d; }
      d = 0; for (const c of P) d = Math.max(d, Math.max(Math.abs(c[0]-sx)/a, Math.abs(c[1]-sy))/tv/this.fill + c[2]);
    }
    this.target = this.target.map((t, x) => t + r[x]*sx + u[x]*sy); this.dist = d || this.span*2; this.draw();
  }
  get fov() { return .5; }
  get fill() { return this.plate ? .80 : .94; }
  axes() {
    const cp = Math.cos(this.pitch), f = [Math.sin(-this.yaw)*cp*-1, -Math.cos(this.yaw)*cp, Math.sin(this.pitch)];   // from target to eye
    const r = unit([Math.cos(this.yaw), Math.sin(this.yaw), 0]), e = unit([f[0], f[1], f[2]]); return { e, r, u: cross(e, r) };
  }
  matrices(w, h) {
    const { e, r, u } = this.axes(), eye = this.target.map((t, i) => t + e[i]*this.dist);
    const view = new Float32Array([r[0], u[0], e[0], 0, r[1], u[1], e[1], 0, r[2], u[2], e[2], 0, -dot(r, eye), -dot(u, eye), -dot(e, eye), 1]);
    const t = 1/Math.tan(this.fov/2), n = Math.max(this.dist - this.span*3, this.dist*.02), fr = this.dist + this.span*6 + 400;
    return { eye, view, proj: new Float32Array([t*h/w, 0, 0, 0, 0, t, 0, 0, 0, -this.pad/(this.cv.clientHeight || h), -(fr+n)/(fr-n), -1, 0, 0, -2*fr*n/(fr-n), 0]) };
  }
  draw() { if (!this.raf && !this.dead) this.raf = requestAnimationFrame(() => { this.raf = 0; this.render(); }); }
  render() {
    const gl = this.gl, cv = this.cv, m = this.mesh; if (this.lost || !m) return;
    const cw = cv.clientWidth || cv.width, ch = cv.clientHeight || cv.height; if (!cw || !ch) return;
    let ss = Math.max(2, Math.min(3, window.devicePixelRatio || 1)); ss = Math.min(ss, Math.sqrt(6e6/(cw*ch)));
    const w = Math.round(cw*ss), h = Math.round(ch*ss); if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    this.ss = ss; this.targets(w, h); const { view, proj, eye } = this.matrices(w, h); this.last = { view, proj, w: cw, h: ch };
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.fb); gl.viewport(0, 0, w, h); gl.disable(gl.BLEND); gl.enable(gl.DEPTH_TEST);
    gl.clearBufferfv(gl.COLOR, 0, [0, 0, 0, 0]); gl.clearBufferfv(gl.COLOR, 1, [.5, .5, 1, 0]); gl.clearBufferuiv(gl.COLOR, 2, [0, 0, 0, 0]); gl.clearBufferfv(gl.DEPTH, 0, [1]);
    const set = (P) => { gl.useProgram(P.p); gl.uniformMatrix4fv(P.u.view, false, view); gl.uniformMatrix4fv(P.u.proj, false, proj); };
    const [blo, bhi] = [m.lo, m.hi], mid = [(blo[0]+bhi[0])/2, (blo[1]+bhi[1])/2], half = Math.max(128, (bhi[0]-blo[0])/2 + 8, (bhi[1]-blo[1])/2 + 8);
    if (this.plate && eye[2] > blo[2]) {
      set(this.pl); gl.uniform3f(this.pl.u.lo, mid[0], mid[1], blo[2] - .15); gl.uniform1f(this.pl.u.scale, half); gl.uniform2f(this.pl.u.mid, ...mid); gl.uniform1f(this.pl.u.half_, half);
      gl.vertexAttrib3f(1, 0, 0, 1); gl.bindVertexArray(this.plateVao); gl.drawArrays(gl.TRIANGLES, 0, 6);
    }
    const P = this.pp; set(P); gl.uniform3fv(P.u.lo, m.lo); gl.uniform1f(P.u.scale, m.scale); gl.uniform1f(P.u.cutPx, 9*ss);
    const c = this.cut; gl.uniform1f(P.u.cutOn, c ? 1 : 0);
    if (c) {
      const n = [0, 0, 0]; n[c.axis] = c.flip ? -1 : 1; const at = blo[c.axis] + (bhi[c.axis]-blo[c.axis])*c.t; gl.uniform4f(P.u.cut, ...n, c.flip ? -at : at);
      const x = view; gl.uniform3f(P.u.cutN, x[0]*n[0]+x[4]*n[1]+x[8]*n[2], x[1]*n[0]+x[5]*n[1]+x[9]*n[2], x[2]*n[0]+x[6]*n[1]+x[10]*n[2]);
    }
    gl.bindVertexArray(this.vao);
    m.items.forEach((it, i) => {
      if (this.hidden.has(i)) return;
      let col = hex(it.color); const l = .3*col[0]+.59*col[1]+.11*col[2]; if (l < .20) col = col.map(v => .21 + v*.55); else col = col.map(v => v*.93);
      gl.uniform3fv(P.u.color, col); gl.uniform1f(P.u.id, ((i % 250) + 1)/255); gl.drawElements(gl.TRIANGLES, it.count, gl.UNSIGNED_INT, it.first*4);
    });
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.disable(gl.DEPTH_TEST); const Q = this.pq; gl.useProgram(Q.p); gl.bindVertexArray(this.empty);
    ["c", "n", "d"].forEach((k, i) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, this.tex[i]); gl.uniform1i(Q.u[k], i); });
    gl.uniform2f(Q.u.px, 1/w, 1/h); gl.uniform1f(Q.u.w, Math.max(1, ss*.55)); gl.uniform1f(Q.u.edges, this.edges ? 1 : 0); gl.uniform1f(Q.u.foc, 1/Math.tan(this.fov/2)/2); gl.uniform1f(Q.u.span, this.span);
    gl.drawArrays(gl.TRIANGLES, 0, 3); this.onDraw?.(this);
  }
  // screen position (CSS px) of a point on the part, or null when it is behind the camera
  project(p) {
    const L = this.last; if (!L) return null; const v = L.view, c = [0, 1, 2].map(i => v[i]*p[0] + v[4+i]*p[1] + v[8+i]*p[2] + v[12+i]); if (c[2] > -1e-3) return null;
    return [(L.proj[0]*c[0]/-c[2] + 1)/2*L.w, (1 - (L.proj[5]*c[1] + L.proj[9]*c[2])/-c[2])/2*L.h];
  }
  // the point on the part under the pointer, snapped to a corner when one is close
  pick(x, y, snap = 0) {
    const gl = this.gl, px = Math.round(x*this.ss), py = Math.round((this.last.h - y)*this.ss), a = new Uint32Array(4), id = new Uint8Array(4);
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.fb); gl.readBuffer(gl.COLOR_ATTACHMENT2); gl.readPixels(px, py, 1, 1, gl.RGBA_INTEGER, gl.UNSIGNED_INT, a);
    gl.readBuffer(gl.COLOR_ATTACHMENT1); gl.readPixels(px, py, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, id); gl.readBuffer(gl.COLOR_ATTACHMENT0); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    if (!a[0] || !id[3]) return null;
    const d = new Float32Array(new Uint32Array([a[0]]).buffer)[0], L = this.last, { e, r, u } = this.axes(), eye = this.target.map((t, i) => t + e[i]*this.dist);
    const vx = (x/L.w*2 - 1)/L.proj[0]*d, vy = (1 - y/L.h*2 + L.proj[9])/L.proj[5]*d; let p = eye.map((v, i) => v + r[i]*vx + u[i]*vy - e[i]*d);
    if (snap) {
      const m = this.mesh, R = snap*d/(L.proj[5]*L.h/2), q = p.map((v, i) => (v - m.lo[i])/m.scale), rr = R/m.scale; let best = rr*rr, k = -1;
      for (let i = 0; i < m.pos.length; i += 4) { const dx = m.pos[i]-q[0]; if (dx > rr || dx < -rr) continue; const dy = m.pos[i+1]-q[1], dz = m.pos[i+2]-q[2], s = dx*dx+dy*dy+dz*dz; if (s < best) { best = s; k = i; } }
      if (k >= 0) p = [0, 1, 2].map(i => m.pos[k+i]*m.scale + m.lo[i]);
    }
    return { p, item: (id[3] - 1) };
  }
  input() {
    const cv = this.cv, pts = new Map(); let moved = 0, start = 0, two = null;
    const pan = (dx, dy) => { const { r, u } = this.axes(), k = this.dist*2*Math.tan(this.fov/2)/cv.clientHeight; this.target = this.target.map((t, i) => t - r[i]*dx*k + u[i]*dy*k); };
    const zoom = (f, x, y) => {
      const nd = Math.min(Math.max(this.dist*f, this.span*.03), this.span*12), g = 1 - nd/this.dist, k = this.dist*2*Math.tan(this.fov/2)/cv.clientHeight, { r, u } = this.axes();
      const ox = (x - cv.clientWidth/2)*k*g, oy = ((cv.clientHeight - this.pad)/2 - y)*k*g; this.target = this.target.map((t, i) => t + r[i]*ox + u[i]*oy); this.dist = nd;
    };
    const at = e => { const b = cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };
    cv.addEventListener("pointerdown", e => { cv.setPointerCapture(e.pointerId); pts.set(e.pointerId, at(e)); two = null; if (pts.size === 1) { moved = 0; start = e.timeStamp; } else moved = 99; });
    cv.addEventListener("pointermove", e => {
      const o = pts.get(e.pointerId); if (!o) return; const n = at(e); pts.set(e.pointerId, n);
      if (pts.size === 1) {
        const dx = n[0]-o[0], dy = n[1]-o[1]; moved += Math.hypot(dx, dy); if (moved < 4) return;
        if (e.buttons & 6 || e.shiftKey) pan(dx, dy); else { this.yaw -= dx*.0085; this.pitch = Math.min(Math.max(this.pitch + dy*.0085, -Math.PI/2 + 1e-4), Math.PI/2 - 1e-4); }
      } else {
        const [a, b] = [...pts.values()], c = [(a[0]+b[0])/2, (a[1]+b[1])/2], l = Math.hypot(a[0]-b[0], a[1]-b[1]);
        if (two) { pan(c[0]-two.c[0], c[1]-two.c[1]); zoom(two.l/l, ...c); } two = { c, l };
      }
      this.draw();
    });
    const near = (x, y) => { const h = this.pick(x, y); if (h) { this.target = h.p; this.dist *= .55; this.draw(); } else this.fit(); };
    let last = null, touch = false;                    // iPhones send no double click from a finger, so count the taps here
    const up = e => {
      if (!pts.delete(e.pointerId)) return; two = null; touch = e.pointerType === "touch"; if (e.type !== "pointerup" || moved > (touch ? 9 : 5) || e.timeStamp - start > 600 || e.button !== 0) return;
      const q = at(e); if (touch && !this.onTap?.(...q)) { if (last && e.timeStamp - last.t < 320 && Math.hypot(q[0]-last.q[0], q[1]-last.q[1]) < 30) { last = null; near(...q); } else last = { q, t: e.timeStamp }; } else if (!touch) this.onTap?.(...q);
    };
    cv.addEventListener("pointerup", up); cv.addEventListener("pointercancel", up);
    cv.addEventListener("wheel", e => { e.preventDefault(); zoom(Math.exp(Math.max(-60, Math.min(60, e.deltaY*(e.deltaMode ? 30 : 1)))*.0022), ...at(e)); this.draw(); }, { passive: false });
    cv.addEventListener("contextmenu", e => e.preventDefault());
    cv.addEventListener("dblclick", e => { if (!touch) near(...at(e)); }); cv.addEventListener("gesturestart", e => e.preventDefault());
    cv.addEventListener("keydown", e => {
      const s = .12, k = { ArrowLeft: () => this.yaw -= s, ArrowRight: () => this.yaw += s, ArrowUp: () => this.pitch = Math.min(this.pitch + s, 1.5707), ArrowDown: () => this.pitch = Math.max(this.pitch - s, -1.5707), "+": () => this.dist *= .85, "=": () => this.dist *= .85, "-": () => this.dist /= .85, "0": () => this.fit() }[e.key];
      if (k) { e.preventDefault(); k(); this.draw(); }
    });
  }
  destroy() { this.dead = true; this.ro?.disconnect(); this.gl.getExtension("WEBGL_lose_context")?.loseContext(); }
}
