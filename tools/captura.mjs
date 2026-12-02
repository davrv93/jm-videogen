// Captura la interfaz en un navegador sin ventana, con tiempo real (las animaciones GSAP corren de verdad).
//   node tools/captura.mjs <url> <salida.png> [espera_ms] [ancho] [alto]
// Imprime los errores de consola y un resumen del DOM. Usa chrome-headless-shell (nunca abre una ventana).
import { spawn } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import { homedir } from 'node:os';

const [url, salida, espera = '5000', ancho = '1360', alto = '880'] = process.argv.slice(2);
const bin = `${homedir()}/Library/Caches/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-mac-arm64/chrome-headless-shell`;
const puerto = 9300 + Math.floor(Math.random() * 500);
const chrome = spawn(bin, ['--headless', `--remote-debugging-port=${puerto}`, `--window-size=${ancho},${alto}`,
  '--hide-scrollbars', '--no-first-run', ...(process.env.WEBGL ? ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] : []), 'about:blank'], { stdio: 'ignore' });
const dormir = ms => new Promise(r => setTimeout(r, ms));

try {
  let destino;
  for (let i = 0; i < 40 && !destino; i++) {
    await dormir(150);
    try { destino = (await (await fetch(`http://127.0.0.1:${puerto}/json`)).json()).find(t => t.type === 'page'); } catch {}
  }
  const ws = new WebSocket(destino.webSocketDebuggerUrl);
  await new Promise(r => ws.addEventListener('open', r));
  let n = 0; const espera_r = new Map(), errores = [];
  ws.addEventListener('message', e => {
    const m = JSON.parse(e.data);
    if (m.id && espera_r.has(m.id)) { espera_r.get(m.id)(m.result); espera_r.delete(m.id); }
    if (m.method === 'Runtime.exceptionThrown') errores.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errores.push(m.params.args.map(a => a.value || a.description).join(' '));
  });
  const cdp = (method, params = {}) => new Promise(r => { const id = ++n; espera_r.set(id, r); ws.send(JSON.stringify({ id, method, params })); });
  await cdp('Runtime.enable'); await cdp('Page.enable');
  await cdp('Emulation.setDeviceMetricsOverride', { width: +ancho, height: +alto, deviceScaleFactor: 1, mobile: false });
  if (process.env.OSCURO) await cdp('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });
  if (process.env.LENTO) await cdp('Emulation.setCPUThrottlingRate', { rate: +process.env.LENTO });   // simula una PC más lenta
  await cdp('Page.navigate', { url });
  await dormir(+espera);
  const guion = process.env.GUION;   // JS opcional para interactuar antes de la captura
  if (guion) { await cdp('Runtime.evaluate', { expression: guion, awaitPromise: true }); await dormir(+(process.env.TRAS || 1200)); }
  const dom = await cdp('Runtime.evaluate', { returnByValue: true, expression: `JSON.stringify({
    gsap: !!window.gsap, activa: !!document.querySelector('.ahora'), listos: document.querySelectorAll('.video').length,
    ocultos: [...document.querySelectorAll('.barra, #panel > *, #lista .seccion, .video, .cuadro')].filter(e => !e.hidden && e.offsetParent && +getComputedStyle(e).opacity < 0.99).length,
    frase: document.querySelector('.frase')?.textContent || null })` });
  const foto = await cdp('Page.captureScreenshot', { format: 'png' });
  writeFileSync(salida, Buffer.from(foto.data, 'base64'));
  console.log('dom', dom.result.value);
  console.log(errores.length ? 'ERRORES:\n' + errores.join('\n') : 'sin errores de consola');
  ws.close();
} finally { chrome.kill(); }
