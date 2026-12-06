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
# Windows 7 = 6.1, 8 = 6.2, 8.1 = 6.3, 10 y 11 = 10.0. En 7 y 8.0 se usan un motor compilado para Windows 7
# (sin funciones de Windows 8+, CRT estático) y ffmpeg 4.4.1, el último que corre ahí.
WIN_VER = tuple(sys.getwindowsversion()[:2]) if ES_WIN else (0, 0)
WIN_VIEJO = ES_WIN and WIN_VER < (6, 3)


def nombre_windows() -> str:
    if not ES_WIN:
        return ""
    v = sys.getwindowsversion()
    if v.major >= 10:
        return "Windows 11" if v.build >= 22000 else "Windows 10"
    return {(6, 3): "Windows 8.1", (6, 2): "Windows 8", (6, 1): "Windows 7"}.get((v.major, v.minor), f"Windows {v.major}.{v.minor}")


SD_TAG = "master-1163-0915ceb"   # la misma versión de stable-diffusion.cpp con la que se probó el estudio
REPO = "https://github.com/davrv93/jm-videogen"
MOTOR_JM = "motor-0915ceb-jm1"   # release con el motor de Windows parchado (trae jm-videogen.txt)

# ------------------------------------------------------------------ componentes (lo que se puede instalar)

def componentes() -> list[dict]:
    hf = "https://huggingface.co"
    c = []
    if ES_WIN:
        # sd.cpp 0915ceb con el parche de lectura por bloques (motores/sdcpp-segmentos-cpu.patch), compilado por
        # .github/workflows/motor-windows.yml: H3 corre con ~3 GB de RAM en vez de 10.
        variante = "cpu-win7" if WIN_VIEJO else "cpu"
        c.append({"id": "motor", "nombre": f"Motor de video (stable-diffusion.cpp para {nombre_windows()})", "mb": 20,
                  "archivos": [(f"{REPO}/releases/download/{MOTOR_JM}/sd-0915ceb-jm-bin-win-{variante}-x64.zip",
                                "descargas/sd-win.zip", "zip:motor")]})
    elif ES_MAC:
        c.append({"id": "motor", "nombre": "Motor de video (stable-diffusion.cpp para Mac con chip Apple)", "mb": 19,
                  "archivos": [(f"{REPO}/releases/download/motor-0915ceb/sd-cli-macos-arm64.zip", "descargas/sd-mac.zip", "zip:motor")]})
    if not shutil.which("ffmpeg"):
        if ES_WIN and WIN_VIEJO:   # las compilaciones actuales piden Windows 10; 4.4.1 (2021) todavía corre en 7 y 8
            c.append({"id": "ffmpeg", "nombre": "ffmpeg 4.4.1 (arma los videos; versión para Windows 7 y 8)", "mb": 85,
                      "archivos": [("https://github.com/GyanD/codexffmpeg/releases/download/4.4.1/ffmpeg-4.4.1-essentials_build.zip",
                                    "descargas/ffmpeg-win.zip", "zipbin:herramientas/ffmpeg")]})
        elif ES_WIN:
            c.append({"id": "ffmpeg", "nombre": "ffmpeg (arma los videos)", "mb": 120,
                      "archivos": [("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip", "descargas/ffmpeg-win.zip", "zipbin:herramientas/ffmpeg")]})
        elif ES_MAC:
            m = "https://ffmpeg.martin-riedl.de/redirect/latest/macos/arm64/release"
            c.append({"id": "ffmpeg", "nombre": "ffmpeg (arma los videos)", "mb": 57,
                      "archivos": [(f"{m}/ffmpeg.zip", "descargas/ffmpeg-mac.zip", "zip:herramientas/ffmpeg"),
                                   (f"{m}/ffprobe.zip", "descargas/ffprobe-mac.zip", "zip:herramientas/ffmpeg")]})
    if ES_WIN and not WIN_VIEJO:   # en Windows 7 y 8.0: sin H3 ni Vulkan (equipos y controladores demasiado viejos)
        c.append({"id": "motorgpu", "nombre": "Motor con tarjeta de video (Vulkan: NVIDIA, AMD o Intel), para H3", "mb": 32,
                  "archivos": [(f"{REPO}/releases/download/{MOTOR_JM}/sd-0915ceb-jm-bin-win-vulkan-x64.zip",
                                "descargas/sd-win-vulkan.zip", "zip:motor-gpu")]})
        # H3 UltraLite en formatos de stable-diffusion.cpp, en 2 pasos con pi-H3: H3 «pruned» Q3_K (PurpleBlazey; el de
        # Abiray trae una capa por bloque aplanada que sd.cpp no acepta con el adaptador) + adaptador pi-H3 de 2 pasos
        # (Lakonik) + Qwen3-VL-4B + ClipProj de JM Learning. Probado el 02-12-2026: 6 min 22 s contra 11 min 7 s del turbo.
        h3 = "modelos/h3"
        c.append({"id": "h3", "nombre": "Motor de calidad H3 con sonido, en 2 pasos (cuantización de JMD Learning)", "mb": 14395,
                  "archivos": [(f"{hf}/PurpleBlazey/Minimax-H3-pruned-GGUF/resolve/main/minimax_h3_fl2va_pruned-Q3_K.gguf",
                                f"{h3}/minimax_h3_fl2va_pruned-Q3_K.gguf", ""),
                               (f"{hf}/Lakonik/pi-H3/resolve/main/pi_h3_2step_adapter/diffusion_pytorch_model.safetensors",
                                f"{h3}/pi_h3_2step_adapter.safetensors", ""),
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
    if not WIN_VIEJO:
        # Agrandador del «Video final» en 4K: Real-ESRGAN ncnn (Vulkan: NVIDIA, AMD, Intel o Apple con MoltenVK incluido).
        # Sin Vulkan funcional el estudio sigue con el agrandado simple (lanczos) y lo avisa.
        so = "windows" if ES_WIN else "macos" if ES_MAC else "ubuntu"
        c.append({"id": "escalador", "nombre": "Agrandador 4K (Real-ESRGAN, para el video final)", "mb": 45,
                  "archivos": [("https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
                                f"realesrgan-ncnn-vulkan-20220424-{so}.zip", "descargas/realesrgan.zip",
                                "ziparbol:herramientas/realesrgan")]})
    if not ES_WIN or WIN_VER >= (10, 0):
        c.append({"id": "paisajes", "nombre": "Motor Paisajes (MiniDance, ~20 s por video, solo naturaleza)",
                  "mb": 1900, "archivos": [], "script": "paisajes/instalar.py"})
        c.append({"id": "voz", "nombre": "Voz en español (Qwen3-TTS 1.7B, requiere Python 3.11–3.13)",
                  "mb": 6500, "archivos": [], "voz": True})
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
        # Get-CimInstance no existe en el PowerShell 2 de Windows 7: ahí se usa Get-WmiObject
        r = _cmd(["powershell", "-NoProfile", "-Command",
                  "try { (Get-CimInstance Win32_VideoController -ErrorAction Stop | % { $_.Name }) -join ' / ' } "
                  "catch { (Get-WmiObject Win32_VideoController | % { $_.Name }) -join ' / ' }"], 20)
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
    equipo = {"sistema": nombre_windows() or f"{platform.system()} {platform.release()}", "arquitectura": arq, "procesador": _cpu(),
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
    piezas_h3 = next((k["archivos"] for k in componentes() if k["id"] == "h3"), [])
    h3_listo = bool(piezas_h3) and all((RAIZ / dst).exists() for _, dst, _m in piezas_h3)
    h3_disco = h3_listo or libre >= 16
    if WIN_VIEJO:
        h3_modo = ("no", "", f"H3 necesita Windows 8.1, 10 u 11. En {nombre_windows()} usa Foto viva y el motor rápido "
                             "en modo liviano.")
    elif ES_WIN:
        if not h3_disco:
            h3_modo = ("no", "", "Necesita unos 16 GB libres en el disco para las piezas de H3 (14 GB).")
        elif dedicada and ram >= 8:
            h3_modo = ("ok", "depende de tu tarjeta de video",
                       "Tu tarjeta de video va leyendo el modelo del disco por partes. Cierra los juegos y programas pesados.")
        elif ram >= 6:
            # el motor parchado lee el modelo del disco por bloques: unos 3 GB de RAM (probado el 02-12-2026)
            h3_modo = ("limitado", "lento: unos 10 a 30 minutos por 1 s de video" if ram >= 12 else "lento: unos 20 a 40 minutos por 1 s de video",
                       ("Con tu gráfica integrada se intenta primero; si no alcanza, va con el procesador. " if integrada else
                        "Sin tarjeta de video va con el procesador. ")
                       + "Lee el modelo del disco por bloques y usa unos 3 GB de memoria: cierra el navegador y los "
                         "programas pesados antes de generar. Mejor con disco SSD.")
        else:
            h3_modo = ("no", "", "Necesita al menos 8 GB de memoria (o una tarjeta de video).")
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
              "voz": False, "traductor": docker == "listo", "motorgpu": dedicada or integrada, "h3": h3_modo[0] == "ok"}
    for k in comp:
        k["marcado"] = marcar.get(k["id"], True)
        k["listo"] = all((RAIZ / dst).exists() and (RAIZ / dst).stat().st_size > 0 for _, dst, modo in k["archivos"] if not modo)
        if k["id"] in ("motor", "motorgpu"):
            d = RAIZ / ("motor" if k["id"] == "motor" else "motor-gpu")
            k["listo"] = (d / ("sd-cli.exe" if ES_WIN else "sd-cli")).exists()
            if ES_WIN:   # el motor oficial sin parche (instalaciones anteriores) se reemplaza
                k["listo"] = k["listo"] and (d / "jm-videogen.txt").exists()
        if k["id"] == "ffmpeg":
            k["listo"] = (RAIZ / "herramientas" / "ffmpeg" / ("ffmpeg.exe" if ES_WIN else "ffmpeg")).exists()
        if k["id"] == "escalador":
            e = RAIZ / "herramientas" / "realesrgan"
            k["listo"] = (e / ("realesrgan-ncnn-vulkan.exe" if ES_WIN else "realesrgan-ncnn-vulkan")).exists() \
                and (e / "models" / "realesrgan-x4plus.param").exists()
        if k.get("voz"):
            k["listo"] = (RAIZ / "voz" / "instalado.json").is_file()
        if k["id"] == "paisajes":
            py = RAIZ / "paisajes" / ".venv" / ("Scripts/python.exe" if ES_WIN else "bin/python")
            k["listo"] = py.exists() and (RAIZ / "paisajes" / "pesos" / "qwen3" / "model.safetensors").exists()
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
        try:
            desde = parcial.stat().st_size if parcial.exists() else 0
            req = urllib.request.Request(url, headers={"User-Agent": "jm-videogen-instalador", **({"Range": f"bytes={desde}-"} if desde else {})})
            with urllib.request.urlopen(req, timeout=60) as r, open(parcial, "ab" if desde and r.status == 206 else "wb") as f:
                hecho = desde if r.status == 206 else 0
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b); hecho += len(b); item["hecho"] = base + hecho
        except Exception as e:
            if not ES_WIN:
                raise
            # Windows 7/8 sin curl: el Python 3.8 puede no reconocer certificados recientes. Se usa la red del propio
            # Windows (que actualiza sus certificados raíz) con TLS 1.2. No retoma: baja el archivo completo.
            log(f"Python no pudo descargar ({type(e).__name__}); se intenta con Windows.")
            q = lambda s: "'" + str(s).replace("'", "''") + "'"
            ps = ("[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]([int][Net.ServicePointManager]"
                  f"::SecurityProtocol -bor 3072); (New-Object Net.WebClient).DownloadFile({q(url)}, {q(parcial)})")
            parcial.unlink(missing_ok=True)
            p = subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            while p.poll() is None:
                time.sleep(0.5)
                item["hecho"] = base + (parcial.stat().st_size if parcial.exists() else 0)
            if p.returncode != 0:
                raise RuntimeError(f"No se pudo descargar {dst.name}: {p.stderr.read().decode(errors='replace')[-200:]}")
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
            if tipo == "ziparbol":   # conserva las carpetas (Real-ESRGAN busca sus modelos en models/)
                if Path(n).is_absolute() or ".." in Path(n).parts or Path(n).suffix in (".jpg", ".mp4", ".md"):
                    continue
                nombre = n
                (d / nombre).parent.mkdir(parents=True, exist_ok=True)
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
            if c.get("voz"):
                log("Preparando el entorno de voz y descargando el modelo. Puede tardar varios minutos.")
                r = subprocess.run([sys.executable, str(RAIZ / "voz" / "instalar.py")],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=7200)
                if r.returncode:
                    raise RuntimeError("No se pudo instalar la voz: " + (r.stderr or r.stdout)[-1200:])
                log("Voz instalada (los GB indicados son una estimación).")
            if c.get("script"):
                log("Preparando el entorno de Python y bajando los modelos. Puede tardar varios minutos.")
                r = subprocess.run([sys.executable, str(RAIZ / c["script"])], capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", timeout=7200)
                if r.returncode:
                    raise RuntimeError(f"No se pudo instalar {c['nombre']}: " + (r.stderr or r.stdout)[-1200:])
                log(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "Listo.")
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
        nav = navegador_moderno()   # en Windows 7/8 el predeterminado puede ser Internet Explorer
        abrir = f'start "" "{nav}" http://127.0.0.1:8794' if nav else 'start "" http://127.0.0.1:8794'
        (RAIZ / "JM VideoGen.bat").write_text(
            f'@echo off\r\ncd /d "%~dp0"\r\n{abrir}\r\n"{py}" visor.py\r\n', encoding="utf-8")
    else:
        f = RAIZ / "JM VideoGen.command"
        f.write_text(f'#!/bin/bash\ncd "$(dirname "$0")"\n(sleep 2; open http://127.0.0.1:8794) &\n"{py}" visor.py\n', encoding="utf-8")
        f.chmod(0o755)
    log("Acceso directo creado: «JM VideoGen» en la carpeta del estudio.")


def navegador_moderno() -> str | None:
    """En Windows 7 y 8 el navegador predeterminado suele ser Internet Explorer, que no puede con la interfaz:
    se busca Chrome, Edge o Firefox en sus carpetas de siempre."""
    if not ES_WIN:
        return None
    bases = [os.environ.get(k, "") for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    rel = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe", r"Mozilla Firefox\firefox.exe"]
    for r in rel:
        for b in bases:
            if b and Path(b, r).exists():
                return str(Path(b, r))
    return None


def abrir_navegador(url: str):
    nav = navegador_moderno()
    try:
        if nav:
            subprocess.Popen([nav, url])
            return
    except OSError:
        pass
    webbrowser.open(url)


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
        threading.Timer(1.0, lambda: abrir_navegador(url)).start()
    srv.serve_forever()
