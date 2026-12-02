'use strict';
// Foto viva: profundidad con Depth Anything V2 Small (ONNX int8, 27 MB, en el procesador con WebAssembly),
// movimiento de cámara 2.5D con WebGL2 y efectos dibujados encima. El video se graba con MediaRecorder.
const $ = (s) => document.querySelector(s);
const E = { foto: null, W: 0, H: 0, mov: 'acercar', efe: 'ninguno', dur: 4, t0: performance.now(), listo: false, grabando: false };
const LADO_PROF = 392;     // lado mayor para calcular la profundidad (múltiplo de 14): rápido en PCs modestas
const LADO_VIDEO = 720;    // lado mayor del video

// ---------- estado en pantalla
function estado(txt, clase = '') { const e = $('#estado'); e.className = 'estado ' + clase; e.querySelector('span').textContent = txt; }
const ms = (x) => x < 1000 ? `${Math.round(x)} ms` : `${(x / 1000).toFixed(1).replace('.', ',')} s`;

// ---------- modelo de profundidad
ort.env.wasm.wasmPaths = new URL('ort/', location.href).href;   // ruta completa: el import dinámico no acepta 'ort/'
ort.env.wasm.numThreads = self.crossOriginIsolated ? Math.max(1, Math.min(4, (navigator.hardwareConcurrency || 2) - 1)) : 1;
let sesion = null;
async function modelo() {
  if (!sesion) sesion = await ort.InferenceSession.create('modelo/profundidad.onnx', { executionProviders: ['wasm'], graphOptimizationLevel: 'all' });
  return sesion;
}

async function profundidad(img) {
  const k = LADO_PROF / Math.max(img.naturalWidth, img.naturalHeight);
  const w = Math.max(14, Math.round(img.naturalWidth * k / 14) * 14), h = Math.max(14, Math.round(img.naturalHeight * k / 14) * 14);
  const c = new OffscreenCanvas(w, h), x = c.getContext('2d');
  x.imageSmoothingQuality = 'high'; x.drawImage(img, 0, 0, w, h);
  const px = x.getImageData(0, 0, w, h).data, n = w * h, ent = new Float32Array(3 * n);
  const media = [0.485, 0.456, 0.406], desv = [0.229, 0.224, 0.225];
  for (let i = 0; i < n; i++) for (let ch = 0; ch < 3; ch++) ent[ch * n + i] = (px[i * 4 + ch] / 255 - media[ch]) / desv[ch];
  const s = await modelo();
  const sal = await s.run({ [s.inputNames[0]]: new ort.Tensor('float32', ent, [1, 3, h, w]) });
  const d = sal[s.outputNames[0]].data;
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < n; i++) { if (d[i] < lo) lo = d[i]; if (d[i] > hi) hi = d[i]; }
  const z = new Float32Array(n);
  for (let i = 0; i < n; i++) z[i] = (d[i] - lo) / (hi - lo || 1);   // 1 = cerca, 0 = lejos
  suavizar(z, w, h, 2); suavizar(z, w, h, 2);                         // bordes suaves: el plano no se rasga
  const u8 = new Uint8Array(n);
  for (let i = 0; i < n; i++) u8[i] = Math.round(z[i] * 255);
  return { w, h, u8 };
}
function suavizar(a, w, h, r) {                                         // desenfoque de caja separable
  const t = new Float32Array(a.length);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    let s = 0, c = 0; for (let k = -r; k <= r; k++) { const xx = x + k; if (xx >= 0 && xx < w) { s += a[y * w + xx]; c++; } } t[y * w + x] = s / c; }
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    let s = 0, c = 0; for (let k = -r; k <= r; k++) { const yy = y + k; if (yy >= 0 && yy < h) { s += t[yy * w + x]; c++; } } a[y * w + x] = s / c; }
}

// ---------- WebGL2: un plano con relieve según la profundidad, y una cámara que se mueve
const lienzoGL = document.createElement('canvas');
const gl = lienzoGL.getContext('webgl2', { preserveDrawingBuffer: true, antialias: true });
const salida = $('#salida'), cx2 = salida.getContext('2d');
let prog, vao, nIdx = 0, texFoto, texProf;
const VS = `#version 300 es
in vec2 a; uniform sampler2D prof; uniform mat4 mvp; uniform float fuerza, resp, aspecto, margen; out vec2 uv;
void main(){ uv=a; float d=texture(prof,a).r;
  vec2 p=vec2((a.x-0.5)*aspecto,(0.5-a.y))*2.0*margen;
  p*=1.0+resp*smoothstep(0.55,0.9,d);
  gl_Position=mvp*vec4(p,d*fuerza,1.0); }`;
const FS = `#version 300 es
precision highp float; in vec2 uv; uniform sampler2D foto; out vec4 c; void main(){ c=texture(foto,uv); }`;
function shader(tipo, src) { const s = gl.createShader(tipo); gl.shaderSource(s, src); gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; }
function prepararGL(aspecto) {
  prog = gl.createProgram(); gl.attachShader(prog, shader(gl.VERTEX_SHADER, VS)); gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(prog);
  const N = 180, M = Math.max(40, Math.round(N / aspecto)), v = new Float32Array((N + 1) * (M + 1) * 2), idx = new Uint32Array(N * M * 6);
  let k = 0; for (let j = 0; j <= M; j++) for (let i = 0; i <= N; i++) { v[k++] = i / N; v[k++] = j / M; }
  k = 0; for (let j = 0; j < M; j++) for (let i = 0; i < N; i++) { const p = j * (N + 1) + i;
    idx.set([p, p + 1, p + N + 1, p + 1, p + N + 2, p + N + 1], k); k += 6; }
  nIdx = idx.length; vao = gl.createVertexArray(); gl.bindVertexArray(vao);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, v, gl.STATIC_DRAW);
  const la = gl.getAttribLocation(prog, 'a'); gl.enableVertexAttribArray(la); gl.vertexAttribPointer(la, 2, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.STATIC_DRAW);
}
function textura(unidad, fuente, w, h, formato) {
  const t = gl.createTexture(); gl.activeTexture(gl.TEXTURE0 + unidad); gl.bindTexture(gl.TEXTURE_2D, t);
  if (formato === 'r8') { gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1); gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, w, h, 0, gl.RED, gl.UNSIGNED_BYTE, fuente); }
  else gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, fuente);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return t;
}
// matrices 4×4 por columnas
function perspectiva(fov, asp, n, f) { const t = 1 / Math.tan(fov / 2); return [t / asp, 0, 0, 0, 0, t, 0, 0, 0, 0, (f + n) / (n - f), -1, 0, 0, 2 * f * n / (n - f), 0]; }
function mirar(o, c) {
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], cruz = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const nor = (a) => { const l = Math.hypot(...a); return a.map((x) => x / l); }, dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const z = nor(sub(o, c)), x = nor(cruz([0, 1, 0], z)), y = cruz(z, x);
  return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, o), -dot(y, o), -dot(z, o), 1];
}
function mult(a, b) { const r = new Array(16).fill(0); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) for (let k = 0; k < 4; k++) r[j * 4 + i] += a[k * 4 + i] * b[j * 4 + k]; return r; }

// ---------- movimientos de cámara: t va de 0 a 1 en la duración del video (y el video da la vuelta solo)
const DIST = 3, FOV = 2 * Math.atan(1 / DIST);
const suave = (t) => t * t * (3 - 2 * t);
function camara(mov, t) {
  const e = suave(t), o = Math.sin(Math.PI * 2 * t);
  switch (mov) {
    case 'paneo': return { ojo: [-0.32 + 0.64 * e, 0.02, DIST - 0.12], mira: [-0.12 + 0.24 * e, 0, 0], resp: 0, margen: 1.14 };
    case 'orbita': return { ojo: [0.3 * o, 0.12 * Math.cos(Math.PI * 2 * t), DIST - 0.15], mira: [0, 0, 0], resp: 0, margen: 1.16 };
    case 'respirar': return { ojo: [0, 0, DIST - 0.06 - 0.06 * (1 - Math.cos(Math.PI * 2 * t)) / 2], mira: [0, 0, 0], resp: 0.014 * Math.sin(Math.PI * 4 * t), margen: 1.06 };
    default: return { ojo: [0, 0.05 * e, DIST - 0.55 * e], mira: [0, 0.02 * e, 0], resp: 0, margen: 1.06 };   // acercarse
  }
}

// ---------- efectos (deterministas: dependen solo del tiempo, así el video da la vuelta sin saltos)
function azar(semilla) { let s = semilla >>> 0; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296); }
let parts = [], efeActual = '';
function prepararEfecto(efe) {
  const r = azar(7), n = { brillos: 46, hojas: 16, confeti: 70, nieve: 140, lluvia: 160 }[efe] || 0;
  parts = Array.from({ length: n }, () => ({ x: r(), y: r(), f: r(), v: 0.6 + r() * 0.8, s: r(), c: Math.floor(r() * 6) }));
  efeActual = efe;
}
const CONFETI = ['#ffb3c7', '#ffd27a', '#9fe0c3', '#a9c1ff', '#d7b8ff', '#ffffff'];
function dibujarEfecto(c, W, H, t, dur) {
  if (E.efe !== efeActual) prepararEfecto(E.efe);
  const vueltas = Math.max(1, Math.round(dur / 2));    // ciclos completos en la duración: el video da la vuelta sin saltos
  c.save();
  if (E.efe === 'brillos') {
    c.globalCompositeOperation = 'lighter';
    for (const p of parts) { const a = Math.pow(Math.max(0, Math.sin(Math.PI * 2 * (t * vueltas + p.f))), 3), r = (3 + p.s * 7) * W / 720;
      if (a < 0.02) continue; const x = p.x * W, y = p.y * H;
      c.globalAlpha = a * 0.9; c.fillStyle = '#fff3c4';
      c.beginPath(); for (let k = 0; k < 8; k++) { const ang = k * Math.PI / 4, rr = k % 2 ? r * 0.28 : r * 1.6; c.lineTo(x + Math.cos(ang) * rr, y + Math.sin(ang) * rr); } c.fill(); }
  } else if (E.efe === 'hojas') {
    for (const p of parts) { const y = ((p.y + t * vueltas * 0.5 * p.v) % 1.2 - 0.1) * H, x = (p.x + 0.04 * Math.sin(Math.PI * 2 * (t * vueltas + p.f))) * W;
      c.save(); c.translate(x, y); c.rotate(Math.PI * 2 * (t * vueltas + p.f)); c.globalAlpha = 0.9;
      c.fillStyle = ['#7fb069', '#e0a458', '#c96f3b', '#a7c957', '#f2cc8f', '#8ab17d'][p.c];
      const r = (8 + p.s * 8) * W / 720; c.beginPath(); c.ellipse(0, 0, r, r * 0.45, 0, 0, Math.PI * 2); c.fill(); c.restore(); }
  } else if (E.efe === 'confeti') {
    for (const p of parts) { const y = ((p.y + t * vueltas * 0.6 * p.v) % 1.15 - 0.08) * H, x = (p.x + 0.02 * Math.sin(Math.PI * 2 * (t * vueltas * 2 + p.f))) * W;
      c.save(); c.translate(x, y); c.rotate(p.f * 6 + t * vueltas * 6); c.scale(Math.cos(Math.PI * 2 * (t * vueltas * 2 + p.f)), 1);
      c.fillStyle = CONFETI[p.c]; const r = (5 + p.s * 5) * W / 720; c.fillRect(-r, -r * 0.6, r * 2, r * 1.2); c.restore(); }
  } else if (E.efe === 'nieve') {
    c.fillStyle = '#fff';
    for (const p of parts) { const y = ((p.y + t * vueltas * 0.25 * p.v) % 1.05) * H, x = (p.x + 0.015 * Math.sin(Math.PI * 2 * (t * vueltas + p.f))) * W;
      c.globalAlpha = 0.5 + p.s * 0.5; c.beginPath(); c.arc(x, y, (1.2 + p.s * 3) * W / 720, 0, Math.PI * 2); c.fill(); }
  } else if (E.efe === 'lluvia') {
    c.fillStyle = 'rgba(20,26,70,0.12)'; c.fillRect(0, 0, W, H);
    c.strokeStyle = 'rgba(220,230,255,0.55)'; c.lineWidth = Math.max(1, W / 720);
    for (const p of parts) { const y = ((p.y + t * vueltas * 2 * p.v) % 1.1 - 0.05) * H, x = p.x * W, l = (14 + p.s * 18) * W / 720;
      c.beginPath(); c.moveTo(x, y); c.lineTo(x - l * 0.25, y + l); c.stroke(); }
  } else if (E.efe === 'luz') {
    const x = (-0.4 + 1.8 * ((t * vueltas) % 1)) * W, g = c.createLinearGradient(x - W * 0.25, 0, x + W * 0.25, H * 0.3);
    g.addColorStop(0, 'rgba(255,255,255,0)'); g.addColorStop(0.5, 'rgba(255,248,225,0.38)'); g.addColorStop(1, 'rgba(255,255,255,0)');
    c.globalCompositeOperation = 'screen'; c.fillStyle = g; c.fillRect(0, 0, W, H);
  }
  c.restore();
}

// ---------- cuadro a cuadro
let cuadros = 0, tFps = performance.now();
function cuadro(ahora) {
  if (E.listo && !gl) {   // sin WebGL2: la foto se mueve entera (zoom y paneo), sin relieve, con los mismos efectos
    const t = (((ahora - E.t0) / 1000) % E.dur) / E.dur, cam = camara(E.mov, t), W = E.W, H = E.H;
    const esc = cam.margen * (1 + (DIST - cam.ojo[2]) * 0.22) * (1 + cam.resp), dx = -cam.ojo[0] * W * 0.12, dy = cam.ojo[1] * H * 0.12;
    cx2.setTransform(esc, 0, 0, esc, W / 2 * (1 - esc) + dx, H / 2 * (1 - esc) + dy); cx2.drawImage(E.bmp, 0, 0, W, H);
    cx2.setTransform(1, 0, 0, 1, 0, 0); dibujarEfecto(cx2, W, H, t, E.dur);
    cuadros++;
    if (ahora - tFps > 1000) { $('#c-fps').textContent = Math.round(cuadros * 1000 / (ahora - tFps)); cuadros = 0; tFps = ahora; }
  } else if (E.listo) {
    const t = (((ahora - E.t0) / 1000) % E.dur) / E.dur, cam = camara(E.mov, t), W = E.W, H = E.H;
    gl.viewport(0, 0, W, H); gl.clearColor(0, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST);
    gl.useProgram(prog); gl.bindVertexArray(vao);
    const mvp = mult(perspectiva(FOV, W / H, 0.1, 20), mirar(cam.ojo, cam.mira));
    gl.uniformMatrix4fv(gl.getUniformLocation(prog, 'mvp'), false, mvp);
    gl.uniform1f(gl.getUniformLocation(prog, 'fuerza'), 0.42); gl.uniform1f(gl.getUniformLocation(prog, 'resp'), cam.resp);
    gl.uniform1f(gl.getUniformLocation(prog, 'aspecto'), W / H); gl.uniform1f(gl.getUniformLocation(prog, 'margen'), cam.margen);
    gl.uniform1i(gl.getUniformLocation(prog, 'foto'), 0); gl.uniform1i(gl.getUniformLocation(prog, 'prof'), 1);
    gl.drawElements(gl.TRIANGLES, nIdx, gl.UNSIGNED_INT, 0);
    cx2.drawImage(lienzoGL, 0, 0); dibujarEfecto(cx2, W, H, t, E.dur);
    cuadros++;
    if (ahora - tFps > 1000) { $('#c-fps').textContent = Math.round(cuadros * 1000 / (ahora - tFps)); cuadros = 0; tFps = ahora; }
  }
  requestAnimationFrame(cuadro);
}
requestAnimationFrame(cuadro);

// ---------- cargar una foto
async function cargarFoto(blob) {
  if (!blob || !/^image\/(jpeg|png|webp)$/.test(blob.type)) { estado('Usa una foto JPG, PNG o WebP.', 'mal'); return; }
  E.listo = false; $('#grabar').disabled = true; $('#descarga').style.display = 'none';
  const img = new Image(); img.src = URL.createObjectURL(blob); await img.decode();
  estado('Preparando el modelo de profundidad (la primera vez tarda un poco)…', 'trabaja');
  await modelo();
  estado('Calculando qué está cerca y qué está lejos…', 'trabaja');
  const t0 = performance.now(), p = await profundidad(img), tp = performance.now() - t0;
  const k = LADO_VIDEO / Math.max(img.naturalWidth, img.naturalHeight);
  E.W = Math.round(img.naturalWidth * k / 2) * 2; E.H = Math.round(img.naturalHeight * k / 2) * 2;
  lienzoGL.width = salida.width = E.W; lienzoGL.height = salida.height = E.H;
  const fc = new OffscreenCanvas(E.W, E.H); fc.getContext('2d').drawImage(img, 0, 0, E.W, E.H);
  if (gl) {
    prepararGL(E.W / E.H);
    if (texFoto) gl.deleteTexture(texFoto); if (texProf) gl.deleteTexture(texProf);
    texFoto = textura(0, fc.transferToImageBitmap(), E.W, E.H); texProf = textura(1, p.u8, p.w, p.h, 'r8');
  } else E.bmp = fc.transferToImageBitmap();
  $('#vacio').hidden = true; salida.hidden = false; $('#cifras').hidden = false; $('#c-prof').textContent = ms(tp);
  E.t0 = performance.now(); E.listo = true; $('#grabar').disabled = false;
  estado(gl ? `Lista. La profundidad tardó ${ms(tp)}. Elige movimiento y efecto, y graba.`
            : 'Lista, en modo simple: este navegador no tiene WebGL2, así que la foto se mueve sin relieve.', 'ok');
  window.__fv = { prof_ms: Math.round(tp), w: E.W, h: E.H, webgl: !!gl };
}

// ---------- grabar el video
async function grabar() {
  const tipos = ['video/mp4;codecs=avc1.42E01E', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm'];
  const tipo = tipos.find((t) => window.MediaRecorder && MediaRecorder.isTypeSupported(t));
  if (!tipo) { estado('Este navegador no puede grabar video. Prueba con Chrome o Edge.', 'mal'); return null; }
  const rec = new MediaRecorder(salida.captureStream(30), { mimeType: tipo, videoBitsPerSecond: 6e6 }), trozos = [];
  rec.ondataavailable = (e) => e.data.size && trozos.push(e.data);
  const fin = new Promise((ok) => { rec.onstop = ok; });
  E.grabando = true; $('#grabar').disabled = true; estado(`Grabando ${E.dur} s…`, 'trabaja');
  E.t0 = performance.now(); rec.start(250);
  setTimeout(() => rec.stop(), E.dur * 1000 + 150);
  await fin; E.grabando = false; $('#grabar').disabled = false;
  const blob = new Blob(trozos, { type: tipo.split(';')[0] }), ext = tipo.includes('mp4') ? 'mp4' : 'webm';
  const a = $('#descarga'); a.href = URL.createObjectURL(blob); a.download = `foto-viva-${E.mov}-${E.efe}.${ext}`; a.style.display = 'inline-flex';
  $('#c-video').textContent = `${(blob.size / 1e6).toFixed(1).replace('.', ',')} MB`;
  // además queda guardado en la carpeta del estudio (salidas/foto-viva/), si la página se abrió desde JM VideoGen
  try { const r = await (await fetch('/api/foto-viva/guardar', { method: 'POST', headers: { 'Content-Type': blob.type }, body: blob })).json();
    if (r.ok) E.guardado = r.archivo; } catch (e) { /* abierta sin el estudio: queda la descarga */ }
  estado(E.guardado ? 'Video listo y guardado en la carpeta del estudio. También puedes descargarlo.' : 'Video listo. Descárgalo o prueba otro movimiento.', 'ok');
  return blob;
}

// ---------- controles
$('#soltar').onclick = () => $('#archivo').click();
$('#archivo').onchange = (e) => { cargarFoto(e.target.files[0]); e.target.value = ''; };
const zona = $('#soltar');
zona.addEventListener('dragover', (e) => { e.preventDefault(); zona.classList.add('encima'); });
zona.addEventListener('dragleave', () => zona.classList.remove('encima'));
zona.addEventListener('drop', (e) => { e.preventDefault(); zona.classList.remove('encima'); cargarFoto(e.dataTransfer.files[0]); });
document.querySelectorAll('input[name=mov]').forEach((i) => i.onchange = () => { E.mov = i.value; E.t0 = performance.now(); });
document.querySelectorAll('input[name=efe]').forEach((i) => i.onchange = () => { E.efe = i.value; });
document.querySelectorAll('input[name=dur]').forEach((i) => i.onchange = () => { E.dur = +i.value; E.t0 = performance.now(); });
$('#grabar').onclick = grabar;
window.FV = { E, cargarFoto, grabar };
