"""Instalador de JM VideoGen para Windows y Mac, con interfaz web.

    python instalador/instalar.py      (lo lanzan «Instalar JM VideoGen.command» y «Instalar JM VideoGen.bat»)

1. Escanea el equipo: sistema, procesador, memoria, disco, tarjeta gráfica, AVX2, Docker y ffmpeg.
2. Recomienda los modos que esa PC puede usar (y cuánto tardaría cada uno, como estimación).
3. Descarga lo que elijas, con progreso, y retoma las descargas si se cortan:
   el motor (stable-diffusion.cpp ya compilado), ffmpeg, los modelos de Wan, Foto viva y el traductor (Docker).
4. Deja un acceso directo y abre JM VideoGen.
Solo usa la biblioteca estándar de Python, así corre con el Python portátil de Windows y el del sistema en Mac.
"""
from __future__ import annotations

import ctypes
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
# ffmpeg y docker pueden vivir en Homebrew (Mac) o en la carpeta que deja este instalador
os.environ["PATH"] = os.pathsep.join(dict.fromkeys([str(RAIZ / "herramientas" / "ffmpeg"), "/opt/homebrew/bin", "/usr/local/bin",
                                                    *os.environ.get("PATH", "").split(os.pathsep)]))
AQUI = Path(__file__).resolve().parent
PUERTO = 8795
ES_WIN, ES_MAC = sys.platform.startswith("win"), sys.platform == "darwin"
SD_TAG = "master-1163-0915ceb"   # la misma versión de stable-diffusion.cpp con la que se probó el estudio
REPO = "https://github.com/davrv93/jm-videogen"

# ------------------------------------------------------------------ componentes (lo que se puede instalar)

def componentes() -> list[dict]:
    hf = "https://huggingface.co"
    c = []
    if ES_WIN:
        c.append({"id": "motor", "nombre": "Motor de video (stable-diffusion.cpp para Windows)", "mb": 19,
                  "archivos": [(f"https://github.com/leejet/stable-diffusion.cpp/releases/download/{SD_TAG}/sd-master-0915ceb-bin-win-cpu-x64.zip",
                                "descargas/sd-win.zip", "zip:motor")]})
    elif ES_MAC:
        c.append({"id": "motor", "nombre": "Motor de video (stable-diffusion.cpp para Mac con chip Apple)", "mb": 19,
                  "archivos": [(f"{REPO}/releases/download/motor-0915ceb/sd-cli-macos-arm64.zip", "descargas/sd-mac.zip", "zip:motor")]})
    if not shutil.which("ffmpeg"):
        if ES_WIN:
            c.append({"id": "ffmpeg", "nombre": "ffmpeg (arma los videos)", "mb": 120,
                      "archivos": [("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip", "descargas/ffmpeg-win.zip", "zipbin:herramientas/ffmpeg")]})
        elif ES_MAC:
            m = "https://ffmpeg.martin-riedl.de/redirect/latest/macos/arm64/release"
            c.append({"id": "ffmpeg", "nombre": "ffmpeg (arma los videos)", "mb": 57,
                      "archivos": [(f"{m}/ffmpeg.zip", "descargas/ffmpeg-mac.zip", "zip:herramientas/ffmpeg"),
                                   (f"{m}/ffprobe.zip", "descargas/ffprobe-mac.zip", "zip:herramientas/ffmpeg")]})
    if ES_WIN:
        c.append({"id": "motorgpu", "nombre": "Motor con tarjeta de video (Vulkan: NVIDIA, AMD o Intel), para H3", "mb": 31,
                  "archivos": [(f"https://github.com/leejet/stable-diffusion.cpp/releases/download/{SD_TAG}/sd-master-0915ceb-bin-win-vulkan-x64.zip",
                                "descargas/sd-win-vulkan.zip", "zip:motor-gpu")]})
        # H3 UltraLite en formatos de stable-diffusion.cpp. La receta (DiT turbo Q3_K_M + Qwen3-VL-4B + ClipProj en vez del
        # lector de 32B) es la de JM Learning; el ClipProj sale de su release. Probado el 02-12-2026 (sd.cpp 0915ceb).
        h3 = "modelos/h3"
        c.append({"id": "h3", "nombre": "Motor de calidad H3 con sonido (cuantización de JMD Learning)", "mb": 13892,
                  "archivos": [(f"{hf}/ChrisColeTech/minimax-h3-turbo-GGUF/resolve/main/split/diffusion_models/minimax_h3_fl2va_turbo_Q3_K_M.gguf",
                                f"{h3}/minimax_h3_fl2va_turbo_Q3_K_M.gguf", ""),
                               (f"{hf}/unsloth/Qwen3-VL-4B-Instruct-GGUF/resolve/main/Qwen3-VL-4B-Instruct-Q3_K_M.gguf",
                                f"{h3}/qwen3vl_4b-Q3_K_M.gguf", ""),
                               ("https://github.com/davrv93/h3-ultralite/releases/download/cuantizado-v1/clipproj.safetensors",
                                f"{h3}/clipproj.safetensors", ""),
                               (f"{hf}/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_sol_vae_int8_convrot.safetensors",
                                f"{h3}/minimax_h3_sol_vae_int8_convrot.safetensors", ""),
                               (f"{hf}/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_audio_vae_fp32.safetensors",
                                f"{h3}/minimax_h3_audio_vae_fp32.safetensors", "")]})
    c += [
        {"id": "wan", "nombre": "Modelos del motor rápido (Wan 2.1 1.3B, lector de texto, decodificador y LoRA)", "mb": 3985,
         "archivos": [(f"{hf}/off-grid-ai/Wan2.1-T2V-1.3B-GGUF/resolve/main/Wan2.1-T2V-1.3B-calibrated-Q4_K_S.gguf", "modelos/Wan2.1-T2V-1.3B-calibrated-Q4_K_S.gguf", ""),
                      (f"{hf}/city96/umt5-xxl-encoder-gguf/resolve/main/umt5-xxl-encoder-Q3_K_M.gguf", "modelos/umt5-xxl-encoder-Q3_K_M.gguf", ""),
                      ("https://github.com/madebyollin/taehv/raw/refs/heads/main/safetensors/taew2_1.safetensors", "modelos/taew2_1.safetensors", ""),
                      (f"{hf}/Kijai/WanVideo_comfy/resolve/main/Wan21_CausVid_bidirect2_T2V_1_3B_lora_rank32.safetensors", "loras/causvid_1_3b.safetensors", "")]},
        {"id": "fotoviva", "nombre": "Foto viva (profundidad en el navegador, para PCs básicas)", "mb": 39,
         "archivos": [(f"{hf}/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_quantized.onnx", "foto-viva/modelo/profundidad.onnx", "")]
         + [(f"https://cdn.jsdelivr.net/npm/onnxruntime-web@1.20.1/dist/{f}", f"foto-viva/ort/{f}", "")
            for f in ("ort.wasm.min.js", "ort-wasm-simd-threaded.wasm", "ort-wasm-simd-threaded.mjs")]},
        {"id": "traductor", "nombre": "Traductor español → inglés (Apertium en Docker, sin IA)", "mb": 200, "docker": True, "archivos": []},
    ]
    return c


# ------------------------------------------------------------------ escaneo del equipo

def _cmd(args: list[str], t: float = 8) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=t).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _ram_gb() -> float:
    if ES_WIN:
        class M(ctypes.Structure):
            _fields_ = [("l", ctypes.c_ulong), ("c", ctypes.c_ulong), ("t", ctypes.c_ulonglong), ("a", ctypes.c_ulonglong),
                        ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong),
                        ("ae", ctypes.c_ulonglong)]
        m = M(); m.l = ctypes.sizeof(M); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.t / 2**30
    if ES_MAC:
        return int(_cmd(["sysctl", "-n", "hw.memsize"]) or 0) / 2**30
    try:
        return int(re.search(r"MemTotal:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1)) / 2**20
    except (OSError, AttributeError):
        return 0.0


def _cpu() -> str:
    if ES_WIN:
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        except OSError:
            return platform.processor()
    if ES_MAC:
        return _cmd(["sysctl", "-n", "machdep.cpu.brand_string"]) or platform.processor()
    m = re.search(r"model name\s*:\s*(.+)", Path("/proc/cpuinfo").read_text()) if Path("/proc/cpuinfo").exists() else None
    return m.group(1) if m else platform.processor()


def _gpu() -> str:
    if ES_MAC:
        return "Integrada de Apple (chip Apple)" if platform.machine() == "arm64" else "Intel/AMD (Mac con Intel)"
    if ES_WIN:
        r = _cmd(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController).Name -join ' / '"], 15)
        return r or "No se pudo leer"
    return _cmd(["sh", "-c", "lspci | grep -i -E 'vga|3d' | cut -d: -f3"]) or "No se pudo leer"


def _avx2() -> bool | None:
    if ES_WIN:
        try:
            return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))   # PF_AVX2_INSTRUCTIONS_AVAILABLE
        except (AttributeError, OSError):
            return None
    if platform.machine() in ("arm64", "aarch64"):
        return None   # no aplica: ARM usa NEON
    if ES_MAC:
        return "AVX2" in _cmd(["sysctl", "-n", "machdep.cpu.leaf7_features"]).upper()
    return "avx2" in Path("/proc/cpuinfo").read_text() if Path("/proc/cpuinfo").exists() else None


def _docker() -> str:
    if not shutil.which("docker"):
        return "no"
    return "listo" if subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0 else "cerrado"


def escanear() -> dict:
    ram, nucleos, arq = round(_ram_gb(), 1), os.cpu_count() or 2, platform.machine().lower()
    libre = round(shutil.disk_usage(RAIZ).free / 1e9, 1)
    try:
        docker = _docker()
    except (OSError, subprocess.TimeoutExpired):
        docker = "cerrado"
    avx2 = _avx2()
    equipo = {"sistema": f"{platform.system()} {platform.release()}", "arquitectura": arq, "procesador": _cpu(),
              "nucleos": nucleos, "ram_gb": ram, "disco_libre_gb": libre, "gpu": _gpu(), "avx2": avx2,
              "docker": docker, "ffmpeg": bool(shutil.which("ffmpeg")), "python": platform.python_version()}
    # velocidad relativa (estimación): 1,0 = Mac M4 Pro de 12 núcleos, donde 2 s livianos tardan 107 s
    apple = ES_MAC and arq == "arm64"
    wan_listo = all((RAIZ / d).exists() for d in ("modelos/Wan2.1-T2V-1.3B-calibrated-Q4_K_S.gguf", "modelos/umt5-xxl-encoder-Q3_K_M.gguf"))
    disco_ok = wan_listo or libre >= 6   # los modelos piden unos 4 GB; si ya están, no hace falta más espacio
    vel = (nucleos / 12) * (1.0 if apple else 0.55 if avx2 else 0.15)
    vel = max(vel, 0.02)
    def mins(seg: float) -> str:
        m = seg / vel / 60
        return "menos de 1 minuto" if m < 1 else f"unos {round(m)} minutos" if m < 90 else f"más de {round(m / 60)} horas"
    soportado = ES_WIN or apple
    # H3 en Windows: con tarjeta de video dedicada va bien; solo con el procesador necesita ~10 GB libres y es lento
    # (prueba del 02-12-2026: 11 min por 1 s pequeño en un procesador de 12 núcleos).
    gpu = equipo["gpu"].lower()
    dedicada = ES_WIN and bool(re.search(r"nvidia|geforce|rtx|gtx|quadro|radeon|\bamd\b|intel.*arc", gpu))
    integrada = ES_WIN and not dedicada and bool(re.search(r"intel|iris|uhd|vega|amd", gpu))
    h3_listo = all((RAIZ / dst).exists() for _, dst, _m in next((k["archivos"] for k in componentes() if k["id"] == "h3"), []))
    h3_disco = h3_listo or libre >= 16
    if ES_WIN:
        if not h3_disco:
            h3_modo = ("no", "", "Necesita unos 16 GB libres en el disco para las piezas de H3 (14 GB).")
        elif dedicada and ram >= 8:
            h3_modo = ("ok", "depende de tu tarjeta de video",
                       "Tu tarjeta de video va leyendo el modelo del disco por partes. Cierra los juegos y programas pesados.")
        elif ram >= 16:
            h3_modo = ("limitado", "lento: unos 15 a 40 minutos por clip pequeño",
                       ("Con tu gráfica integrada se intenta primero; si no alcanza, va con el procesador. " if integrada else
                        "Sin tarjeta de video va con el procesador. ")
                       + "Necesita unos 10 GB de memoria libre: cierra Chrome y Docker antes de generar.")
        else:
            h3_modo = ("no", "", "Necesita una tarjeta de video (NVIDIA, AMD o Intel Arc) o 16 GB de memoria.")
    else:
        h3_modo = (("aparte", "unos 6 a 10 minutos por clip",
                    "Tu Mac puede: instala H3 UltraLite (github.com/davrv93/h3-ultralite), que usa la GPU de la Mac.")
                   if apple and ram >= 16 else ("no", "", "Necesita una Mac con chip Apple y 16 GB de memoria."))
    modos = [
        {"id": "fotoviva", "nombre": "Foto viva", "que": "Anima tu foto con movimiento de cámara y efectos, en el navegador.",
         "estado": "ok", "tiempo": "unos segundos", "porque": "Funciona en cualquier PC con un navegador actual."},
        {"id": "liviano", "nombre": "Motor rápido, modo liviano", "que": "Video nuevo a partir de un texto, mitad de cuadros e interpolación.",
         "estado": "ok" if soportado and ram >= 4 and disco_ok else "no",
         "tiempo": mins(107) + " por 2 s de video",
         "porque": ("Necesita unos 1,3 GB de memoria." if soportado and ram >= 4 and disco_ok else
                    "Hace falta Windows de 64 bits o una Mac con chip Apple." if not soportado else
                    "Necesita 4 GB de memoria y 6 GB libres en disco.")},
        {"id": "normal", "nombre": "Motor rápido, calidad normal", "que": "Video de texto con todos los cuadros.",
         "estado": "ok" if soportado and ram >= 8 and disco_ok else "limitado" if soportado and ram >= 4 and disco_ok else "no",
         "tiempo": mins(211) + " por 2 s de video",
         "porque": ("Necesita 6 GB libres en disco para los modelos." if not disco_ok else
                    "Usa unos 2,3 GB de memoria." if ram >= 8 else "Con menos de 8 GB conviene el modo liviano.")},
        {"id": "h3", "nombre": "Motor de calidad (H3)", "que": "Video con sonido y desde una foto.",
         "estado": h3_modo[0], "tiempo": h3_modo[1], "porque": h3_modo[2]},
        {"id": "traductor", "nombre": "Traductor sin IA", "que": "Escribes en español; se traduce al inglés por reglas.",
         "estado": {"listo": "ok", "cerrado": "limitado", "no": "no"}[docker],
         "tiempo": "", "porque": {"listo": "Docker está listo.", "cerrado": "Docker está instalado pero cerrado: ábrelo antes de instalar.",
                                  "no": "Sin Docker Desktop: escribe la escena en inglés en «Paso a paso», o instala Docker Desktop."}[docker]},
    ]
    comp = componentes()
    marcar = {"motor": soportado, "ffmpeg": True, "wan": soportado and ram >= 4 and disco_ok, "fotoviva": True,
              "traductor": docker == "listo", "motorgpu": dedicada or integrada, "h3": h3_modo[0] == "ok"}
    for k in comp:
        k["marcado"] = marcar.get(k["id"], True)
        k["listo"] = all((RAIZ / dst).exists() and (RAIZ / dst).stat().st_size > 0 for _, dst, modo in k["archivos"] if not modo)
        if k["id"] in ("motor", "motorgpu"):
            k["listo"] = (RAIZ / ("motor" if k["id"] == "motor" else "motor-gpu") / ("sd-cli.exe" if ES_WIN else "sd-cli")).exists()
        if k["id"] == "ffmpeg":
            k["listo"] = (RAIZ / "herramientas" / "ffmpeg" / ("ffmpeg.exe" if ES_WIN else "ffmpeg")).exists()
        if k.get("docker"):
            k["listo"] = docker == "listo" and subprocess.run(["docker", "image", "inspect", "apertium-es-en"],
                                                              capture_output=True).returncode == 0
            k["posible"] = docker == "listo"
    return {"equipo": equipo, "modos": modos, "componentes": comp}


# ------------------------------------------------------------------ instalación (en un hilo, con progreso)

P = {"fase": "espera", "items": [], "log": [], "error": None, "inicio": 0.0}
candado = threading.Lock()


def log(txt: str):
    with candado:
        P["log"].append(f"{time.strftime('%H:%M:%S')} {txt}")
        P["log"] = P["log"][-200:]


def tamano_remoto(url: str) -> int:
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "jm-videogen-instalador"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return int(r.headers.get("Content-Length") or 0)
    except Exception:
        return 0


def bajar(url: str, dst: Path, item: dict):
    """Descarga con reanudación. Usa curl si está (Windows 10+ y Mac lo traen); si no, urllib."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    parcial = dst.with_name(dst.name + ".parcial")
    total = tamano_remoto(url)
    item["total"] += total
    base = item["hecho"]
    if shutil.which("curl"):
        p = subprocess.Popen(["curl", "-fsSL", "--retry", "5", "--retry-delay", "3", "-C", "-", "-A", "jm-videogen-instalador",
                              "-o", str(parcial), url], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        while p.poll() is None:
            time.sleep(0.5)
            item["hecho"] = base + (parcial.stat().st_size if parcial.exists() else 0)
        if p.returncode != 0:
            raise RuntimeError(f"No se pudo descargar {dst.name}: {p.stderr.read().decode(errors='replace')[-200:]}")
    else:
        desde = parcial.stat().st_size if parcial.exists() else 0
        req = urllib.request.Request(url, headers={"User-Agent": "jm-videogen-instalador", **({"Range": f"bytes={desde}-"} if desde else {})})
        with urllib.request.urlopen(req, timeout=60) as r, open(parcial, "ab" if desde and r.status == 206 else "wb") as f:
            hecho = desde if r.status == 206 else 0
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b); hecho += len(b); item["hecho"] = base + hecho
    if total and parcial.stat().st_size != total:
        raise RuntimeError(f"{dst.name} quedó incompleto ({parcial.stat().st_size} de {total} bytes). Vuelve a intentar.")
    item["hecho"] = base + parcial.stat().st_size
    if not total:   # el servidor no avisó el tamaño: se suma el real al terminar
        item["total"] += parcial.stat().st_size
    parcial.replace(dst)


def extraer(zipf: Path, modo: str):
    tipo, destino = modo.split(":", 1)
    d = RAIZ / destino
    d.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zipf) as z:
        for n in z.namelist():
            if n.endswith("/"):
                continue
            nombre = Path(n).name
            if tipo == "zipbin" and "/bin/" not in n:   # ffmpeg de Windows: solo los .exe de bin/
                continue
            with z.open(n) as src, open(d / nombre, "wb") as out:
                shutil.copyfileobj(src, out)
            if not ES_WIN:
                (d / nombre).chmod((d / nombre).stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    zipf.unlink(missing_ok=True)


def instalar(ids: list[str]):
    comp = [c for c in componentes() if c["id"] in ids]
    with candado:
        P.update(fase="instalando", error=None, inicio=time.time(),
                 items=[{"id": c["id"], "nombre": c["nombre"], "estado": "espera", "hecho": 0, "total": 0, "mb": c["mb"]} for c in comp])
    try:
        for c, item in zip(comp, P["items"]):
            item["estado"] = "trabajando"
            log(f"Empieza: {c['nombre']}")
            if c.get("docker"):
                r = subprocess.run(["docker", "build", "-t", "apertium-es-en", str(RAIZ / "traductor")], capture_output=True, text=True)
                if r.returncode:
                    raise RuntimeError("Docker no pudo armar el traductor: " + r.stderr[-200:])
            for url, dst, modo in c["archivos"]:
                f = RAIZ / dst
                if not modo and f.exists() and f.stat().st_size > 0:
                    log(f"Ya estaba: {f.name}")
                    t = f.stat().st_size; item["total"] += t; item["hecho"] += t
                    continue
                log(f"Descargando {f.name}")
                bajar(url, f, item)
                if modo:
                    log(f"Descomprimiendo {f.name}")
                    extraer(f, modo)
            item["estado"] = "listo"
            log(f"Listo: {c['nombre']}")
        crear_accesos()
        with candado:
            P["fase"] = "listo"
        log("Instalación terminada.")
    except Exception as e:   # se muestra en la interfaz; las descargas se retoman al reintentar
        for it in P["items"]:
            if it["estado"] == "trabajando":
                it["estado"] = "error"
        with candado:
            P.update(fase="error", error=str(e)[:400])
        log("Error: " + str(e)[:300])


def crear_accesos():
    """«JM VideoGen» abre el estudio con este mismo Python."""
    py = sys.executable
    if ES_WIN:
        (RAIZ / "JM VideoGen.bat").write_text(
            f'@echo off\r\ncd /d "%~dp0"\r\nstart "" http://127.0.0.1:8794\r\n"{py}" visor.py\r\n', encoding="utf-8")
    else:
        f = RAIZ / "JM VideoGen.command"
        f.write_text(f'#!/bin/bash\ncd "$(dirname "$0")"\n(sleep 2; open http://127.0.0.1:8794) &\n"{py}" visor.py\n', encoding="utf-8")
        f.chmod(0o755)
    log("Acceso directo creado: «JM VideoGen» en la carpeta del estudio.")


def abrir_estudio() -> str:
    url = "http://127.0.0.1:8794/"
    try:
        urllib.request.urlopen(url + "api/estado", timeout=2)
        return url   # ya estaba abierto
    except Exception:
        pass
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | 0x00000008} if ES_WIN else {"start_new_session": True}   # 0x08: sin consola
    subprocess.Popen([sys.executable, str(RAIZ / "visor.py")], cwd=RAIZ, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    for _ in range(40):
        time.sleep(0.5)
        try:
            urllib.request.urlopen(url + "api/estado", timeout=2)
            return url
        except Exception:
            continue
    return url


# ------------------------------------------------------------------ servidor de la interfaz

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def enviar(self, cuerpo, tipo="application/json", codigo=200):
        if not isinstance(cuerpo, bytes):
            cuerpo = json.dumps(cuerpo, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        if self.path == "/":
            return self.enviar((AQUI / "ui.html").read_bytes(), "text/html; charset=utf-8")
        if self.path == "/logo.svg" and (RAIZ / "jmd-logo.svg").exists():
            return self.enviar((RAIZ / "jmd-logo.svg").read_bytes(), "image/svg+xml")
        if self.path == "/gsap.min.js" and (RAIZ / "gsap.min.js").exists():
            return self.enviar((RAIZ / "gsap.min.js").read_bytes(), "text/javascript")
        if self.path == "/api/escaneo":
            return self.enviar(escanear())
        if self.path == "/api/progreso":
            with candado:
                return self.enviar({**P, "transcurrido": round(time.time() - P["inicio"]) if P["inicio"] else 0})
        self.enviar({"error": "no encontrado"}, codigo=404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        d = json.loads(self.rfile.read(n) or b"{}") if n else {}
        if self.path == "/api/instalar":
            if P["fase"] == "instalando":
                return self.enviar({"error": "Ya se está instalando."}, codigo=409)
            ids = [i for i in d.get("ids", []) if isinstance(i, str)]
            threading.Thread(target=instalar, args=(ids,), daemon=True).start()
            return self.enviar({"ok": True})
        if self.path == "/api/abrir":
            return self.enviar({"url": abrir_estudio()})
        self.enviar({"error": "no encontrado"}, codigo=404)


if __name__ == "__main__":
    os.chdir(RAIZ)
    srv = ThreadingHTTPServer(("127.0.0.1", PUERTO), H)
    url = f"http://127.0.0.1:{PUERTO}/"
    print(f"Instalador de JM VideoGen en {url}  (deja esta ventana abierta hasta terminar)", flush=True)
    if not os.environ.get("JMVG_SIN_NAVEGADOR"):
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    srv.serve_forever()
