"""Estudio local de Wan 2.1 1.3B en CPU (stable-diffusion.cpp): prompt, traducción, cola y progreso.

    python3 visor.py            # abre http://127.0.0.1:8794

- Escribes la escena en español; se traduce al inglés con Apertium (reglas, sin IA ni internet), dentro de
  Docker y sin red (`docker run --network none apertium-es-en`). El inglés se puede corregir a mano.
- «Poner en cola» guarda el trabajo en `cola.json`. Un hilo lanza los trabajos de a uno: espera a que no haya
  ningún `sd-cli` vivo (también los lanzados a mano) y arranca el siguiente.
- El progreso sale de los `salidas/*.log` que escribe `sd-cli -v`: texto, difusión paso a paso y decodificar.
Sin dependencias de Python (biblioteca estándar); usa ffmpeg para servir el MP4 y Docker para traducir.
"""

from __future__ import annotations

import base64
import hashlib
import sys
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from voz.estudio import EstudioVoz
import conectores

# ffmpeg y docker viven en Homebrew; si el servidor arranca desde un entorno recortado no los encuentra
RAIZ = Path(__file__).resolve().parent
ES_WIN = sys.platform.startswith("win")
os.environ["PATH"] = os.pathsep.join(dict.fromkeys(
    [str(RAIZ / "herramientas" / "ffmpeg"), "/opt/homebrew/bin", "/usr/local/bin", *os.environ.get("PATH", "").split(os.pathsep)]))
SAL = RAIZ / "salidas"
COLA = RAIZ / "cola.json"
SDCLI = next((f for f in (RAIZ / "motor" / ("sd-cli.exe" if ES_WIN else "sd-cli"), RAIZ / "sdcpp" / "build" / "bin" / "sd-cli")
              if f.exists()), RAIZ / "motor" / "sd-cli")
LANZADOS: dict[str, dict] = {}   # Windows: procesos que lanzó este servidor (no hay «ps»)


def nacido(f: Path) -> float:
    st = f.stat()
    return getattr(st, "st_birthtime", st.st_ctime)


def capacidades() -> dict:
    """Lo que este equipo puede hacer, para que la interfaz no ofrezca lo que no hay."""
    py_h3 = H3_RETO / ".venv" / ("Scripts/python.exe" if ES_WIN else "bin/python")
    if not hasattr(capacidades, "docker"):
        try:
            capacidades.docker = subprocess.run(["docker", "image", "inspect", "apertium-es-en"], capture_output=True,
                                                timeout=8).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            capacidades.docker = False
    return {"h3": (py_h3.exists() and not ES_WIN) or h3sd_listo(), "h3_foto": h3_foto_posible(), "wan": SDCLI.exists(),
            "traductor": capacidades.docker or bool(traductor_local()), "sistema": "windows" if ES_WIN else sys.platform,
            "h3_maxima": h3_maxima_posible(), "escalador": escalador_listo(), "paisajes": paisajes_listo(),
            "openrouter": conectores.estado()["openrouter"]}


# Motor «Paisajes» (paisajes/motor.py): MiniDance 120M en procesador, ~20 s y < 1,3 GiB. Solo paisajes y naturaleza.
PAIS_PY = RAIZ / "paisajes" / ".venv" / ("Scripts/python.exe" if ES_WIN else "bin/python")


# «Instalar en mi agente»: copia la skill jm-videogen a Claude (~/.claude), DeepSeek (~/.dsh) o Codex (~/.codex)
JMVG = RAIZ / ".claude" / "skills" / "jm-videogen" / "scripts" / "jmvg.py"


def skill_agente(*orden: str) -> dict:
    try:
        r = subprocess.run([sys.executable, str(JMVG), *orden], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60)
        return json.loads(r.stdout) if r.stdout.strip() else {"error": (r.stderr or "sin respuesta").strip()[-300:]}
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return {"error": str(e)[:300]}


def paisajes_listo() -> bool:
    from paisajes.motor import listo
    return PAIS_PY.exists() and listo()


def h3_maxima_posible() -> bool:
    """768 × 1344 solo con la GPU de la Mac (MLX) o con tarjeta de video (Vulkan). Solo con procesador se generaría
    a la mitad (384 × 672) y la «Máxima» no lo sería: tardaría horas para un resultado de tamaño chico."""
    return not h3_por_sd() or h3sd_gpu()


# H3 con stable-diffusion.cpp (el camino de Windows y Linux): las piezas de H3 UltraLite en formatos que lee sd.cpp.
# Dos recetas, en orden de preferencia:
#   pi-H3: H3 «pruned» Q3_K + adaptador pi-H3 de 2 pasos (Lakonik/pi-H3). Solo procesador y techo de 1,8 GiB:
#          6 min 22 s contra 11 min 7 s del turbo (medido el 02-12-2026).
#   turbo: el DiT turbo Q3_K_M de 8 pasos (lo que bajaban las instalaciones anteriores; también la foto de inicio).
H3SD = Path(__file__).resolve().parent / "modelos" / "h3"
H3SD_COMUNES = {"llm": "qwen3vl_4b-Q3_K_M.gguf", "conector": "clipproj.safetensors",
                "vae": "minimax_h3_sol_vae_int8_convrot.safetensors", "audio": "minimax_h3_audio_vae_fp32.safetensors"}
H3SD_RECETAS = {
    "pih3": {"pasos": 2, "piezas": {"dit": "minimax_h3_fl2va_pruned-Q3_K.gguf", "adaptador": "pi_h3_2step_adapter.safetensors"}},
    "turbo": {"pasos": 8, "piezas": {"dit": "minimax_h3_fl2va_turbo_Q3_K_M.gguf"}},
}
H3SD_PIEZAS = {**H3SD_COMUNES, **H3SD_RECETAS["turbo"]["piezas"]}   # compatibilidad: la receta turbo completa
SDCLI_GPU = Path(__file__).resolve().parent / "motor-gpu" / ("sd-cli.exe" if ES_WIN else "sd-cli")
H3SD_PASOS = 8


def _h3sd_tiene(receta: str) -> bool:
    return all((H3SD / f).exists() for f in {**H3SD_COMUNES, **H3SD_RECETAS[receta]["piezas"]}.values())


def h3sd_receta() -> str | None:
    """La receta de H3 por sd.cpp que está instalada: pi-H3 si están sus piezas; si no, la turbo."""
    return next((r for r in H3SD_RECETAS if _h3sd_tiene(r)), None)


def h3sd_listo() -> bool:
    return SDCLI.exists() and h3sd_receta() is not None


def h3_foto_posible() -> bool:
    """La foto de inicio por sd.cpp va con la receta turbo (pi-H3 todavía no la tiene). MLX (Mac) sí la tiene."""
    return not h3_por_sd() or _h3sd_tiene("turbo")


def h3_por_sd() -> bool:
    """En Windows H3 va siempre por sd.cpp; en Mac solo si no está H3 UltraLite (MLX) o si se pide con JMVG_H3_SD=1."""
    py_h3 = H3_RETO / ".venv" / ("Scripts/python.exe" if ES_WIN else "bin/python")
    return h3sd_listo() and (ES_WIN or not py_h3.exists() or os.environ.get("JMVG_H3_SD") == "1")


def h3sd_gpu() -> bool:
    """¿Hay un motor con tarjeta de video que vea un dispositivo Vulkan? Se pregunta una vez."""
    if not hasattr(h3sd_gpu, "r"):
        h3sd_gpu.r = False
        if SDCLI_GPU.exists():
            try:
                out = subprocess.run([str(SDCLI_GPU), "--list-devices"], capture_output=True, text=True, timeout=60).stdout
                h3sd_gpu.r = any("vulkan" in ln.lower() and "llvmpipe" not in ln.lower() for ln in out.splitlines())
            except (OSError, subprocess.TimeoutExpired):
                pass
    return h3sd_gpu.r


def _ram_total_gb() -> float:
    try:
        if ES_WIN:
            import ctypes

            class M(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("c", ctypes.c_ulong), ("t", ctypes.c_ulonglong), ("a", ctypes.c_ulonglong),
                            ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong),
                            ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = M(); m.l = ctypes.sizeof(M); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.t / 2**30
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (OSError, ValueError, AttributeError):
        return 0.0


def _alinear32(x: int) -> int:
    return max(32, -(-x // 32) * 32)


MOD = RAIZ / "modelos"
PUERTO = 8794
PASOS = 4
LORA = "causvid_1_3b"
H3_RETO = Path(os.environ.get("JMVG_H3", Path.home() / "Downloads" / "h3-reto-4gb"))   # motor de calidad (opcional)
# Dos motores. «dur» es lo que elige la persona (1, 2 o 3 s); cada motor lo lleva a su rejilla de cuadros.
MOTORES = {
    "wan": {"tamanos": {(320, 576), (576, 320), (480, 832), (832, 480)}, "cuadros": {1: 17, 2: 33, 3: 49}, "fps": 16},
    # 768 × 1344 («Máxima») es la base del video final en Full HD y 4K: agrandar uno de 512 × 896 no recupera el detalle
    # (pelaje, bigotes, ojos); Real-ESRGAN solo afila los bordes y deja la piel lisa. Medido el 05-12-2026.
    "h3": {"tamanos": {(384, 672), (672, 384), (512, 896), (896, 512), (768, 1344), (1344, 768)}, "cuadros": {1: 22, 2: 56, 3: 73, 4: 90, 6: 141}, "fps": 24},
    # 9 latentes = 33 cuadros a 12 cps → 63 a 24; 13 latentes (4 s) → 95. Solo 768 × 768 (384 agrandado × 2).
    "paisajes": {"tamanos": {(768, 768)}, "cuadros": {2: 63, 4: 95}, "fps": 24, "latentes": {2: 9, 4: 13}},
}
PASO = re.compile(r"\|\s*(\d+)/(\d+) -\s*([\d.]+)(s/it|it/s)(?: - ETA (\d+:\d+))?")
candado = threading.Lock()

# Palabras que Apertium no trae o traduce mal en este contexto. Se cambian antes de traducir.
GLOSARIO = {"cachorro": "puppy", "cachorrito": "puppy", "perrito": "puppy", "perrita": "little dog", "gatita": "kitten",
            "lorito": "little parrot", "conejito": "bunny", "gatito": "kitten",
            "atardecer": "sunset", "amanecer": "sunrise", "cámara lenta": "slow motion",
            "primer plano": "close-up", "desenfocado": "blurred", "fotorrealista": "photorealistic"}


# ------------------------------------------------------------------ cola

def crear_trabajo(es: str, en: str, motor: str, w: int, h: int, dur: int, semilla: int, foto: str | None,
                  liviano: bool = False) -> dict:
    """Agrega un trabajo pendiente a la cola. Los datos ya vienen validados."""
    with candado:
        c = leer_cola()
        j = {"id": f"c{c['siguiente']:03d}", "prompt_es": es, "prompt_en": (en or es).replace("<", "").replace(">", ""),
             "motor": motor, "ancho": w, "alto": h, "cuadros": MOTORES[motor]["cuadros"][dur], "dur": dur,
             "semilla": semilla, "foto": foto, "estado": "pendiente", "creado": time.time()}
        if liviano and motor == "wan":
            j["liviano"] = True
        c["siguiente"] += 1
        c["trabajos"].append(j)
        guardar_cola(c)
    return j


def leer_cola() -> dict:
    if COLA.exists():
        return json.loads(COLA.read_text())
    return {"siguiente": 1, "trabajos": []}


def guardar_cola(c: dict):
    tmp = COLA.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, ensure_ascii=False, indent=1))
    tmp.replace(COLA)


def nombre_video(j: dict) -> str:
    etq = {"h3": "h3", "paisajes": "paisajes"}.get(j.get("motor"), "lora")
    pasos = j.get("h3_pasos", H3SD_PASOS) if j.get("via") == "sd" else 20 if etq == "paisajes" else PASOS
    return f"{j['id']}_{etq}_{j['ancho']}x{j['alto']}_{j['cuadros']}f_{pasos}p"


def archivo_video(j: dict) -> Path:
    mp4_directo = j.get("motor") in ("h3", "paisajes") and j.get("via") != "sd"   # H3 UltraLite entrega MP4; sd.cpp, AVI
    return SAL / f"{nombre_video(j)}.{'mp4' if mp4_directo else 'avi'}"


def lanzar(j: dict):
    motor = j.get("motor", "wan")
    params = {"ancho": str(j["ancho"]), "alto": str(j["alto"]), "cuadros": str(j["cuadros"]), "pasos": str(PASOS),
              "motor": motor, "fps": str(MOTORES[motor]["fps"])}
    log = open(SAL / f"{j['id']}.log", "w")
    if motor == "h3" and h3_por_sd():
        lanzar_h3_sd(j, params, log)
        return
    if motor == "h3":
        (SAL / f"{j['id']}.json").write_text(json.dumps(params))
        for ext in ("prog", "fin"):
            (SAL / f"{j['id']}.{ext}.json").unlink(missing_ok=True)
        cmd = [str(H3_RETO / ".venv" / "bin" / "python"), str(RAIZ / "motores" / "h3_correr.py"),
               "--salida", str(archivo_video(j)), "--progreso", str(SAL / f"{j['id']}.prog.json"),
               "--fin", str(SAL / f"{j['id']}.fin.json"), "--ancho", str(j["ancho"]), "--alto", str(j["alto"]),
               "--segundos", f"{j['cuadros'] / 24:.3f}", "--semilla", str(j["semilla"])]
        if j.get("foto"):
            cmd += ["--foto", str(REF / j["foto"])]
        cmd += ["--prompt", j["prompt_en"]]   # el texto va al final: así ps deja leer los demás argumentos
        subprocess.Popen(cmd, cwd=H3_RETO, stdout=log, stderr=subprocess.STDOUT, **_separado())
        return
    if motor == "paisajes":
        params["pasos"] = "20"
        (SAL / f"{j['id']}.json").write_text(json.dumps(params))
        for ext in ("prog", "fin"):
            (SAL / f"{j['id']}.{ext}.json").unlink(missing_ok=True)
        cmd = [str(PAIS_PY), str(RAIZ / "paisajes" / "motor.py"), "--salida", str(archivo_video(j)),
               "--progreso", str(SAL / f"{j['id']}.prog.json"), "--fin", str(SAL / f"{j['id']}.fin.json"),
               "--latentes", str(MOTORES[motor]["latentes"][j["dur"]]), "--semilla", str(j["semilla"]),
               "--prompt", j["prompt_en"]]
        proc = subprocess.Popen(cmd, cwd=RAIZ, stdout=log, stderr=subprocess.STDOUT, **_separado())
        LANZADOS[nombre_video(j)] = {"proc": proc, "t0": time.time(), "params": params}
        return
    params.update(shift="8.0", lora=f"{LORA} × 1.0")
    cuadros = (j["cuadros"] - 1) // 2 + 1 if j.get("liviano") else j["cuadros"]   # 33 → 17; se rellena al armar el MP4
    if j.get("liviano"):
        params.update(liviano="1", cuadros_generados=str(cuadros))
    (SAL / f"{j['id']}.json").write_text(json.dumps(params))
    medir = ["/usr/bin/time", "-l"] if sys.platform == "darwin" and Path("/usr/bin/time").exists() else []
    cmd = [*medir, str(SDCLI), "-M", "vid_gen", "--backend", "cpu",
           "--diffusion-model", str(MOD / "Wan2.1-T2V-1.3B-calibrated-Q4_K_S.gguf"),
           "--tae", str(MOD / "taew2_1.safetensors"), "--t5xxl", str(MOD / "umt5-xxl-encoder-Q3_K_M.gguf"),
           "--lora-model-dir", str(RAIZ / "loras"), "-p", f"{j['prompt_en']} <lora:{LORA}:1.0>",
           "--cfg-scale", "1.0", "--sampling-method", "euler", "--flow-shift", "8.0", "--steps", str(PASOS),
           "-W", str(j["ancho"]), "-H", str(j["alto"]), "--video-frames", str(cuadros),
           "--seed", str(j["semilla"]), "--mmap", "--vae-tiling", "--vae-tile-size", "192", "--temporal-tiling",
           # Un solo mosaico en el tiempo: con varios (4 latentes, solape 1) el brillo y el color saltan cada
           # 12 cuadros («flashes»). Mosaicos de 192 px en el espacio para que la memoria siga en ~2,3 GiB.
           "--extra-tiling-args", f"temporal_tile_frames={(cuadros - 1) // 4 + 1},temporal_tile_overlap=1", "-v",
           "-o", f"salidas/{nombre_video(j)}.avi"]
    proc = subprocess.Popen(cmd, cwd=RAIZ, stdout=log, stderr=subprocess.STDOUT, **_separado())
    LANZADOS[nombre_video(j)] = {"proc": proc, "t0": time.time(), "params": {
        "ancho": str(j["ancho"]), "alto": str(j["alto"]), "cuadros": str(cuadros), "pasos": str(PASOS), "shift": "8.0",
        "lora": f"{LORA} × 1.0"}}


def _ram_libre_gb() -> float:
    """Memoria que de verdad puede usar un proceso nuevo (MemAvailable en Linux, ullAvailPhys en Windows)."""
    try:
        if ES_WIN:
            import ctypes

            class M(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("c", ctypes.c_ulong), ("t", ctypes.c_ulonglong), ("a", ctypes.c_ulonglong),
                            ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong),
                            ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = M(); m.l = ctypes.sizeof(M); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.a / 2**30
        if Path("/proc/meminfo").exists():
            return int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1)) / 2**20
        out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout   # Mac
        pag = int(re.search(r"page size of (\d+)", out).group(1))
        n = sum(int(re.search(rf"{k}:\s+(\d+)", out).group(1)) for k in ("Pages free", "Pages inactive", "Pages speculative"))
        return n * pag / 2**30
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return 0.0


def _dgl_texto(s: str) -> str:
    return " ".join(str(s).replace("\\", " ").replace('"', "'").split())


def lanzar_h3_sd(j: dict, params: dict, log):
    """H3 con stable-diffusion.cpp: texto (o foto + texto) → AVI con sonido. pi-H3 en 2 pasos o turbo en 8, shift 12/3."""
    # la foto de inicio va con la receta turbo; si solo está pi-H3, la escena se genera igual pero sin foto
    receta = "turbo" if (j.get("foto") and _h3sd_tiene("turbo")) or not _h3sd_tiene("pih3") else "pih3"
    j["via"], j["h3_pasos"] = "sd", H3SD_RECETAS[receta]["pasos"]
    if j.get("foto") and receta == "pih3":
        params["aviso"] = "Sin foto de inicio: pi-H3 todavía no la usa. Instala también la receta turbo para continuar escenas."
    gpu = h3sd_gpu()
    w, h = j["ancho"], j["alto"]
    if not gpu:   # solo procesador: se genera a la mitad del tamaño y se agranda al armar el MP4 (4 veces menos cálculo)
        w, h = _alinear32(w // 2), _alinear32(h // 2)
        params["escala"] = f"{j['ancho']}x{j['alto']}"
    params.update(via="sd", receta=receta, pasos=str(j["h3_pasos"]), cuadros=str(j["cuadros"]), generado=f"{w}x{h}",
                  equipo="tarjeta de video" if gpu else "procesador", salida=nombre_video(j))
    medir = ["/usr/bin/time", "-l"] if sys.platform == "darwin" and Path("/usr/bin/time").exists() else []
    p = {k: str(H3SD / f) for k, f in {**H3SD_COMUNES, **H3SD_RECETAS[receta]["piezas"]}.items()}
    env = {**os.environ, "SD_CPU_SEGMENTS": "1"}
    if receta == "pih3" and (RAIZ / "motores" / "h3-pih3.dgl").exists():
        # pi-H3: guion DGL (el adaptador y los sigmas de 2 pasos no se pueden pasar por vid_gen). Con poca RAM o sin
        # tarjeta de video, las piezas se leen del disco por bloques y --max-ram pone el techo según la RAM libre.
        disco = not gpu or _ram_total_gb() < 16
        techo = round(min(8.0, max(1.2, _ram_libre_gb() - 1.3)), 1)
        params["max_ram"] = str(techo)
        valores = {**{k: Path(v).as_posix() for k, v in p.items()},
                   "salida": (SAL / f"{nombre_video(j)}.avi").as_posix(), "prompt": _dgl_texto(j["prompt_en"]),
                   "semilla": str(int(j["semilla"])), "ancho": str(w), "alto": str(h), "cuadros": str(int(j["cuadros"])),
                   "pesos": "disk" if disco else "cpu", "equipo": "" if gpu else ', backend = "cpu"'}
        texto = (RAIZ / "motores" / "h3-pih3.dgl").read_text(encoding="utf-8")
        for k, v in valores.items():
            texto = texto.replace("{{" + k + "}}", v)
        guion = SAL / f"{nombre_video(j)}.dgl"
        guion.write_text(texto, encoding="utf-8")
        (SAL / f"{j['id']}.json").write_text(json.dumps(params))
        cmd = [*medir, str(SDCLI_GPU if gpu else SDCLI), "-M", "dgl", "--script", str(guion), "--max-ram", str(techo), "-v"]
        proc = subprocess.Popen(cmd, cwd=RAIZ, stdout=log, stderr=subprocess.STDOUT, env=env, **_separado())
        LANZADOS[nombre_video(j)] = {"proc": proc, "t0": time.time(), "params": params}
        return
    plantilla = RAIZ / "motores" / "h3-texto.dgl"
    if not gpu and not j.get("foto") and plantilla.exists():
        # Sin tarjeta de video: guion DGL con todas las piezas leídas del disco y un techo de memoria según la RAM libre
        # de verdad. El modo vid_gen deja el lector de texto (2,4 GB) cargado y en PCs de 8 GB se quedaba sin RAM.
        techo = round(min(8.0, max(1.2, _ram_libre_gb() - 1.3)), 1)
        params["max_ram"] = str(techo)
        valores = {"dit": p["dit"], "llm": p["llm"], "conector": p["conector"], "vae": p["vae"], "audio": p["audio"],
                   "salida": (SAL / f"{nombre_video(j)}.avi").as_posix(), "prompt": _dgl_texto(j["prompt_en"]),
                   "semilla": str(int(j["semilla"])), "ancho": str(w), "alto": str(h), "cuadros": str(int(j["cuadros"])),
                   "pasos": str(j["h3_pasos"])}
        texto = plantilla.read_text(encoding="utf-8")
        for k, v in valores.items():
            texto = texto.replace("{{" + k + "}}", Path(v).as_posix() if k in ("dit", "llm", "conector", "vae", "audio") else v)
        guion = SAL / f"{nombre_video(j)}.dgl"
        guion.write_text(texto, encoding="utf-8")
        (SAL / f"{j['id']}.json").write_text(json.dumps(params))
        cmd = [*medir, str(SDCLI), "-M", "dgl", "--script", str(guion), "--max-ram", str(techo), "-v"]
        proc = subprocess.Popen(cmd, cwd=RAIZ, stdout=log, stderr=subprocess.STDOUT, env=env, **_separado())
        LANZADOS[nombre_video(j)] = {"proc": proc, "t0": time.time(), "params": params}
        return
    (SAL / f"{j['id']}.json").write_text(json.dumps(params))
    # Con poca RAM (o sin tarjeta de video) el DiT se lee del disco por bloques, como H3 UltraLite, en vez de cargarlo
    # entero (8,8 GB). En el procesador hace falta el parche motores/sdcpp-segmentos-cpu.patch (SD_CPU_SEGMENTS=1).
    disco = not gpu or _ram_total_gb() < 16
    cmd = [*medir, str(SDCLI_GPU if gpu else SDCLI), "-M", "vid_gen",
           "--diffusion-model", p["dit"], "--llm", p["llm"], "--embeddings-connectors", p["conector"],
           "--vae", p["vae"], "--audio-vae", p["audio"], "--mmap",
           *(["--params-backend", "diffusion=disk"] if disco else ["--offload-to-cpu"]),
           "--cfg-scale", "1.0", "--sampling-method", "euler", "--steps", str(j["h3_pasos"]),
           "-W", str(w), "-H", str(h), "--video-frames", str(j["cuadros"]), "--fps", "24", "--rng", "cpu",
           "--seed", str(j["semilla"])]
    if j.get("foto"):
        cmd += ["-i", str(REF / j["foto"])]
    cmd += ["-v", "-p", j["prompt_en"], "-o", f"salidas/{nombre_video(j)}.avi"]
    proc = subprocess.Popen(cmd, cwd=RAIZ, stdout=log, stderr=subprocess.STDOUT, env=env, **_separado())
    LANZADOS[nombre_video(j)] = {"proc": proc, "t0": time.time(), "params": params}


def _separado() -> dict:
    """El motor sigue vivo aunque se reinicie el servidor."""
    return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if ES_WIN else {"start_new_session": True}


def obrero():
    """Lanza los trabajos de a uno. No arranca nada mientras haya un motor vivo (Wan o H3), sea de la cola o no."""
    while True:
        time.sleep(2)
        try:
            with estudio_voz.hardware:
                if procesos():
                    continue
                with candado:
                    c = leer_cola()
                    cambio = False
                    for j in c["trabajos"]:
                        if j["estado"] == "en curso":  # terminó (o murió) mientras no mirábamos
                            ok = archivo_video(j).exists()
                            j["estado"] = "listo" if ok else j.get("fin", "error")
                            cambio = True
                    cambio = desbloquear(c) or cambio
                    sig = next((j for j in c["trabajos"] if j["estado"] == "pendiente"), None)
                    if sig:
                        lanzar(sig)
                        sig["estado"], sig["lanzado"] = "en curso", time.time()
                        cambio = True
                    if cambio:
                        guardar_cola(c)
                if sig:
                    time.sleep(3)  # que el proceso aparezca en ps antes de la siguiente vuelta
        except Exception as e:  # el hilo no debe morir por un error puntual
            print("obrero:", e, flush=True)


def desbloquear(c: dict) -> bool:
    """Una escena «esperando» pasa a la cola cuando la anterior termina: empieza en su último cuadro.
    Si la anterior falló o se detuvo, la escena queda cancelada (y con ella las que la seguían)."""
    por_id, cambio = {j["id"]: j for j in c["trabajos"]}, False
    for j in c["trabajos"]:
        if j["estado"] != "esperando":
            continue
        prev = por_id.get(j.get("sigue_de"))
        if prev and prev["estado"] == "listo":
            n = nombre_de(prev["id"])
            f = foto_ultimo_cuadro(n) if n else {"error": "sin video"}
            if f.get("error"):
                j["estado"], j["motivo"] = "cancelado", "No se pudo tomar el último cuadro de la escena anterior."
            else:
                j["foto"], j["estado"] = f["foto"], "pendiente"
            cambio = True
        elif not prev or prev["estado"] in ("error", "detenido", "borrado", "cancelado"):
            j["estado"], j["motivo"] = "cancelado", "La escena anterior no se terminó."
            cambio = True
    return cambio


# ------------------------------------------------------------------ traducción (Apertium, reglas, sin red)

_trad: dict[str, dict] = {}


def traductor_local() -> list[str] | None:
    """Traductor instalado sin Docker: traductor/local.json = {"comando": ["ruta/python", "traducir.py"]}.
    El comando lee español por la entrada estándar y escribe el inglés por la salida estándar."""
    f = RAIZ / "traductor" / "local.json"
    try:
        c = json.loads(f.read_text(encoding="utf-8")).get("comando")
    except (OSError, ValueError, AttributeError):
        return None
    return [str(x) for x in c] if isinstance(c, list) and c else None


def traducir(es: str) -> dict:
    es = es.strip()
    if not es:
        return {"en": "", "sin_traducir": []}
    if es in _trad:
        return _trad[es]
    local = traductor_local()
    if local:   # traductor instalado sin Docker: recibe el español por la entrada y devuelve el inglés
        try:
            r = subprocess.run(local, input=es, capture_output=True, text=True, timeout=120, cwd=RAIZ / "traductor",
                               encoding="utf-8")
        except (subprocess.TimeoutExpired, OSError) as e:
            return {"error": f"El traductor local no respondió ({type(e).__name__}). Revisa traductor/local.json."}
        if r.returncode != 0 or not r.stdout.strip():
            return {"error": "El traductor local falló: " + (r.stderr.strip()[-200:] or "no devolvió texto.")}
        out = {"en": r.stdout.strip(), "sin_traducir": []}
        _trad[es] = out
        return out
    txt, puestas = es, set()
    for k, v in sorted(GLOSARIO.items(), key=lambda kv: -len(kv[0])):
        nuevo = re.sub(rf"(?<!\w){re.escape(k)}(?!\w)", v, txt, flags=re.I)
        if nuevo != txt:
            puestas.update(re.findall(r"[a-z]+", v.lower()))
            txt = nuevo
    try:
        r = subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", "apertium-es-en",
                            "apertium", "spa-eng"], input=txt, capture_output=True, text=True, timeout=40)
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        return {"error": f"El traductor no respondió ({type(e).__name__}). Revisa que Docker esté abierto."}
    if r.returncode != 0:
        return {"error": "El traductor falló. Revisa que Docker esté abierto y que exista la imagen apertium-es-en."}
    crudo = r.stdout.strip()
    faltan = [w for w in re.findall(r"\*([\wáéíóúñü\-]+)", crudo) if w.lower().strip("-") not in puestas]
    out = {"en": re.sub(r"[*#@]", "", crudo), "sin_traducir": sorted(set(faltan), key=str.lower)}
    _trad[es] = out
    return out


# ------------------------------------------------------------------ progreso (logs de sd-cli)

def _procesos_win() -> dict[str, dict]:
    vivos = {}
    for nombre, d in list(LANZADOS.items()):
        if d["proc"].poll() is not None:
            LANZADOS.pop(nombre, None)
            continue
        rss = 0.0
        try:   # memoria del proceso: «tasklist» da «123.456 K»
            r = subprocess.run(["tasklist", "/FI", f"PID eq {d['proc'].pid}", "/FO", "CSV", "/NH"], capture_output=True,
                               text=True, timeout=5).stdout
            m = re.findall(r'"([\d.,\s]+) K"', r)
            if m:
                rss = int(re.sub(r"\D", "", m[-1])) / 1048576
        except (OSError, subprocess.TimeoutExpired):
            pass
        vivos[nombre] = {"pid": d["proc"].pid, "rss_gb": round(rss, 2), "seg": int(time.time() - d["t0"]), "params": d["params"]}
    return vivos


def procesos() -> dict[str, dict]:
    """sd-cli vivos, por nombre de salida: {c003_...: {pid, rss_gb, seg, params}}."""
    if ES_WIN:
        return _procesos_win()
    out = subprocess.run(["ps", "-axo", "pid=,rss=,etime=,command="], capture_output=True, text=True).stdout
    vivos = {}
    for ln in out.splitlines():
        if "/usr/bin/time" in ln or "zsh -c" in ln:
            continue
        h3 = ("h3_correr.py" in ln or "motor.py" in ln and "paisajes" in ln) and " --salida " in ln
        dgl = "sd-cli" in ln and " --script " in ln   # H3 sin tarjeta de video: salidas/<nombre>.dgl
        if not h3 and not dgl and ("sd-cli" not in ln or " -o " not in ln):
            continue
        pid, rss, etime, cmd = ln.split(None, 3)
        m = re.search(r" --salida (\S+)" if h3 else r" --script (\S+)\.dgl" if dgl else r" -o (\S+)", cmd)
        if not m:
            continue
        partes = [int(x) for x in re.split(r"[-:]", etime)]
        seg = sum(p * f for p, f in zip(reversed(partes), (1, 60, 3600, 86400)))
        arg = lambda flag, d=None: (re.search(rf" {flag} (\S+)", cmd) or [None, d])[1]
        if h3 and " --etapa " in cmd:   # etapa de Paisajes: su memoria cuenta, pero se detiene por el orquestador
            v = vivos.setdefault(Path(m.group(1)).stem, {"pid": 0, "rss_gb": 0, "seg": seg, "params": {"motor": "paisajes"}})
            v["rss_gb"] = max(v["rss_gb"], round(int(rss) / 1048576, 2))
            continue
        if h3:
            v = vivos.setdefault(Path(m.group(1)).stem, {"rss_gb": 0})
            v.update(pid=int(pid), seg=seg, rss_gb=max(v["rss_gb"], round(int(rss) / 1048576, 2)),
                     params={"ancho": arg("--ancho"), "alto": arg("--alto"),
                             "motor": "paisajes" if "paisajes" in cmd else "h3"})
            continue
        lora = re.search(r"<lora:([^:>]+):([\d.]+)>", cmd)
        vivos[Path(m.group(1)).stem] = {
            "pid": int(pid), "rss_gb": round(int(rss) / 1048576, 2), "seg": seg,
            "params": {"ancho": arg("-W"), "alto": arg("-H"), "cuadros": arg("--video-frames"),
                       "pasos": arg("--steps"), "shift": arg("--flow-shift"),
                       "lora": f"{lora.group(1)} × {lora.group(2)}" if lora else None}}
    return vivos


def _json(f: Path) -> dict:
    try:
        return json.loads(f.read_text())
    except (OSError, json.JSONDecodeError):  # no existe o el motor lo está escribiendo justo ahora
        return {}


def leer_h3(log: Path, vivos: dict, params: dict) -> dict:
    """Corrida de H3: el avance viene de <id>.prog.json (lo escribe el motor) y el final de <id>.fin.json."""
    r = {"id": log.stem, "inicio": nacido(log), "fase": "cargando", "fases": {}, "params": params}
    clave = next((k for k in vivos if k.startswith(log.stem + "_")), None)
    vivo = vivos.get(clave)
    r["nombre"] = clave or next((f.stem for f in SAL.glob(f"{log.stem}_{params.get('motor', 'h3')}_*.mp4")), log.stem)
    prog, fin = _json(SAL / f"{log.stem}.prog.json"), _json(SAL / f"{log.stem}.fin.json")
    ph = prog.get("phase")
    if prog:
        r["paso"] = {"n": int(prog.get("step") or 0), "de": int(prog.get("steps") or params.get("pasos", PASOS)),
                     "seg_paso": prog.get("step_s")}
    if ph == "denoise":
        r["fase"], r["fases"]["texto"] = "difusión", 0
        if prog.get("blocks"):
            r["bloque"] = {"n": int(prog.get("block") or 0), "de": int(prog["blocks"])}
    elif ph in ("decode_video", "decode_audio", "mux", "done"):
        r["fase"], r["fases"]["texto"], r["fases"]["difusión"] = "decodificar", 0, 0
    if fin:
        f = fin.get("fases") or {}
        r["fases"] = {"texto": round(f.get("text_s", 0), 1), "difusión": round(f.get("denoise_s", 0), 1),
                      "decodificar": round(f.get("decode_video_s", 0) + f.get("decode_audio_s", 0), 1)}
        r["total_seg"], r["pico_gb"] = fin.get("total_seg"), fin.get("pico_gib")
        hay = (SAL / f"{r['nombre']}.mp4").exists()
        r["fase"] = "listo" if fin.get("ok") and hay else "error"
        if fin.get("error"):
            r["error"] = str(fin["error"])[:200]
        if hay and fin.get("ok"):
            r["video"] = f"/media/{r['nombre']}.mp4"
    if vivo and r["fase"] not in ("listo", "error"):
        r["vivo"] = {"seg": vivo["seg"], "rss_gb": vivo["rss_gb"]}
    elif r["fase"] not in ("listo", "error"):
        r["fase"] = "detenido"
    return r


def leer(log: Path, vivos: dict) -> dict:
    lado = _json(SAL / f"{log.stem}.json")
    if lado.get("motor") in ("h3", "paisajes") and lado.get("via") != "sd":   # H3 por sd.cpp se lee como cualquier log de sd-cli
        return leer_h3(log, vivos, lado)
    txt = log.read_text(errors="replace").replace("\r", "\n")
    r = {"id": log.stem, "inicio": nacido(log), "fase": "cargando", "fases": {}}
    m = re.search(r"save result video to '([^']+)'", txt)
    video = Path(m.group(1)).stem if m else None
    if not video and lado.get("salida") and (SAL / f"{lado['salida']}.avi").exists():
        video = lado["salida"]   # modo DGL: el guion guarda el video sin esa línea en el log
    clave = next((k for k in vivos if k.startswith(log.stem + "_") or k == log.stem), None)
    vivo = vivos.get(clave)
    r["nombre"] = video or clave or log.stem
    side = SAL / f"{log.stem}.json"
    if side.exists():
        r["params"] = json.loads(side.read_text())
    elif vivo:
        r["params"] = vivo["params"]
        side.write_text(json.dumps(vivo["params"]))
    else:
        g = re.search(r"(\d+)x(\d+)_(\d+)f_(\d+)p", r["nombre"])
        r["params"] = dict(zip(("ancho", "alto", "cuadros", "pasos"), g.groups())) if g else {}
        r["params"]["lora"] = "sí" if "lora" in r["nombre"] else None

    m = re.search(r"condition graph completed, taking (\d+) ms", txt)
    if m:
        r["fases"]["texto"] = round(int(m.group(1)) / 1000, 1)
        r["fase"] = "difusión"
    ini, fin = txt.find("sampling started"), txt.find("sampling completed")
    if ini >= 0:
        tramo = txt[ini: fin if fin >= 0 else None]
        pasos = PASO.findall(tramo)
        tot = re.search(r"steps=(\d+)", tramo)
        ult = pasos[-1] if pasos else None
        r["paso"] = {"n": int(ult[0]) if ult else 0,
                     "de": int(ult[1]) if ult else int(tot.group(1)) if tot else 0,
                     "seg_paso": (float(ult[2]) if ult[3] == "s/it" else round(1 / float(ult[2]), 2)) if ult else None}
    m = re.search(r"sampling completed, taking ([\d.]+)s", txt)
    if m:
        r["fases"]["difusión"] = float(m.group(1))
        r["fase"] = "decodificar"
        mos = PASO.findall(txt[fin:])
        if mos:
            r["mosaico"] = {"n": int(mos[-1][0]), "de": int(mos[-1][1])}
    m = re.search(r"vae decode graph completed, taking ([\d.]+)s", txt)
    if m:
        r["fases"]["decodificar"] = float(m.group(1))
    m = re.search(r"^\s*([\d.]+) real", txt, re.M)
    if m:
        r["fase"] = "listo" if video else "error"
        r["total_seg"] = float(m.group(1))
        mm = re.search(r"(\d+)\s+peak memory footprint", txt)
        r["pico_gb"] = round(int(mm.group(1)) / 2**30, 2) if mm else None
    if video and not vivo and r["fase"] != "listo" and (SAL / f"{video}.avi").exists():
        r["fase"] = "listo"   # Windows no tiene /usr/bin/time: sin la línea «real», el AVI guardado es la prueba
    err = re.findall(r"^\[E\].*", txt, re.M)
    if err:
        r["error"] = err[-1][:200]
    if vivo and r["fase"] not in ("listo", "error"):
        r["vivo"] = {"seg": vivo["seg"], "rss_gb": vivo["rss_gb"]}
    elif r["fase"] not in ("listo", "error"):
        r["fase"] = "detenido"
    if video and (SAL / f"{video}.avi").exists():
        r["video"] = f"/media/{video}.mp4"
    return r


def estado() -> dict:
    vivos = procesos()
    c = leer_cola()
    por_id = {j["id"]: j for j in c["trabajos"]}
    corridas = []
    for f in sorted(SAL.glob("*.log"), key=nacido, reverse=True):
        r = leer(f, vivos)
        j = por_id.get(r["id"])
        r["motor"] = r["params"].get("motor") or "wan"
        if j:
            r["prompt_es"], r["prompt_en"], r["semilla"], r["de_cola"] = j["prompt_es"], j["prompt_en"], j["semilla"], True
            if j.get("foto"):
                r["foto"] = f"/ref/{j['foto']}"
            if j.get("fin") == "detenido" and r["fase"] != "listo":
                r["fase"] = "detenido"
        corridas.append(r)
    return {"hora": time.strftime("%H:%M:%S"),
            "activa": next((r for r in corridas if "vivo" in r), None),
            "pendientes": [j for j in c["trabajos"] if j["estado"] in ("pendiente", "esperando")],
            "escenas": {j["id"]: {k: j.get(k) for k in ("estado", "motivo", "dur", "motor", "prompt_es")}
                        for j in c["trabajos"] if j.get("serie")},
            "terminadas": [r for r in corridas if "vivo" not in r][:40],
            "papelera": papelera_info(),
            "linea": linea_resuelta(corridas, c),
            "capacidades": capacidades()}


def mp4(nombre: str) -> Path | None:
    avi, out, directo = SAL / f"{nombre}.avi", SAL / f"{nombre}.visor.mp4", SAL / f"{nombre}.mp4"
    if not avi.exists():
        return directo if directo.exists() else None  # H3 ya entrega MP4 con sonido
    if not out.exists() or out.stat().st_mtime < avi.stat().st_mtime:
        lado = _json(SAL / f"{nombre.split('_')[0]}.json")
        filtro = ["-vf", INTERPOLA] if lado.get("liviano") else []
        if lado.get("via") == "sd":
            # El decodificador de H3 arma el video en bloques de 4 cuadros y en cada costura el color «salta»
            # (medido: el cambio entre cuadros se duplica cada 4 cuadros y el brillo cae 4 puntos de golpe).
            # deflicker iguala el brillo, atadenoise suaviza en el tiempo solo lo que tiembla, y un realce leve
            # devuelve la nitidez. Saltos en las costuras: 4,1 → 1,9; destello de brillo: 3,8 → 0,6; cuesta 0,1 s.
            cadena = [ESTABILIZA]
            if lado.get("escala"):   # H3 solo con procesador se generó a la mitad: vuelve al tamaño pedido
                cadena.append("scale=" + lado["escala"].replace("x", ":") + ":flags=lanczos")
            filtro = ["-vf", ",".join(cadena + [REALCE])]
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(avi), *filtro, "-c:v", "libx264", "-crf", "16",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)], check=True)
    return out


# modo liviano: el video sale con la mitad de cuadros; se estira al doble y se rellenan por movimiento
INTERPOLA = "setpts=2*PTS,minterpolate=fps=16:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"
# H3: estabiliza el color entre cuadros (antes de agrandar) y realza un poco después (filtros de ffmpeg 4.4 en adelante)
ESTABILIZA = "deflicker=size=7:mode=am,atadenoise=0a=0.05:0b=0.10:1a=0.05:1b=0.10:2a=0.05:2b=0.10:s=7"
REALCE = "unsharp=5:5:0.5:5:5:0.0,eq=contrast=1.03:saturation=1.04"


# ------------------------------------------------------------------ foto de referencia (solo H3)

REF = SAL / "ref"
TIPOS_FOTO = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def guardar_foto(datos: bytes, tipo: str) -> dict:
    ext = TIPOS_FOTO.get(tipo.split(";")[0].strip().lower())
    if not ext:
        return {"error": "Usa una foto JPG, PNG o WebP."}
    if not 1000 < len(datos) <= 25 * 2**20:
        return {"error": "La foto está vacía o pesa más de 25 MB."}
    REF.mkdir(exist_ok=True)
    f = REF / f"{hashlib.sha1(datos).hexdigest()[:14]}.{ext}"
    f.write_bytes(datos)
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", str(f)], capture_output=True, text=True)
    try:
        w, h = (int(x) for x in r.stdout.strip().split(",")[:2])
    except ValueError:
        f.unlink(missing_ok=True)
        return {"error": "No pude leer esa imagen. Prueba con otra."}
    return {"foto": f.name, "url": f"/ref/{f.name}", "ancho": w, "alto": h}


# ------------------------------------------------------------------ papelera (borrar con vuelta atrás)

PAP = SAL / "papelera"


def _marcar_cola(i: str, borrar: bool):
    with candado:
        c = leer_cola()
        for j in c["trabajos"]:
            if j["id"] == i:
                if borrar:
                    j["antes"], j["estado"] = j["estado"], "borrado"
                elif j["estado"] == "borrado":
                    j["estado"] = j.pop("antes", "listo")
        guardar_cola(c)


def borrar_video(i: str) -> str | None:
    """Mueve todo lo de una corrida a salidas/papelera/<id>/. No borra nada del disco."""
    if not re.fullmatch(r"\w+", i) or not (SAL / f"{i}.log").exists():
        return "Ese video ya no está en la lista."
    if any(k == i or k.startswith(i + "_") for k in procesos()):
        return "Ese video se está generando. Detenlo antes de borrarlo."
    d = PAP / i
    (d / "export").mkdir(parents=True, exist_ok=True)
    for pat in (f"{i}.*", f"{i}_*"):
        for f in SAL.glob(pat):
            if f.is_file():
                shutil.move(str(f), str(d / f.name))
        for f in (SAL / "export").glob(pat):
            shutil.move(str(f), str(d / "export" / f.name))
    _marcar_cola(i, True)
    return None


def restaurar_video(i: str) -> bool:
    d = PAP / i
    if not re.fullmatch(r"\w+", i) or not d.is_dir():
        return False
    (SAL / "export").mkdir(exist_ok=True)
    for f in (d / "export").glob("*"):
        shutil.move(str(f), str(SAL / "export" / f.name))
    for f in d.glob("*"):
        if f.is_file():
            shutil.move(str(f), str(SAL / f.name))
    shutil.rmtree(d)
    _marcar_cola(i, False)
    return True


def papelera_info() -> dict:
    ds = [d for d in PAP.glob("*") if d.is_dir()] if PAP.exists() else []
    peso = sum(f.stat().st_size for d in ds for f in d.rglob("*") if f.is_file())
    return {"n": len(ds), "mb": round(peso / 1e6, 1)}


def vaciar_papelera() -> int:
    """Borrado definitivo. Solo se llama cuando la persona lo confirma en la interfaz."""
    n = papelera_info()["n"]
    if PAP.exists():
        shutil.rmtree(PAP)
    with candado:
        c = leer_cola()
        c["trabajos"] = [j for j in c["trabajos"] if j["estado"] != "borrado"]
        guardar_cola(c)
    return n


def exportar(nombre: str, formato: str) -> tuple[Path, str, str] | None:
    """(archivo, tipo MIME, nombre de descarga). Los derivados se guardan en salidas/export/."""
    src = mp4(nombre)
    if not src:
        return None
    if formato == "mp4":
        return src, "video/mp4", f"{nombre}.mp4"
    d = SAL / "export"
    d.mkdir(exist_ok=True)
    if formato == "grande":   # el doble de tamaño; Wan (16 cps) se interpola a 32 cps, H3 ya viene a 24
        out = d / f"{nombre}_grande.mp4"
        fluido = "" if "_h3_" in nombre else "minterpolate=fps=32:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,"
        cmd = ["-vf", fluido + "scale=iw*2:ih*2:flags=lanczos", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p",
               "-c:a", "copy", "-movflags", "+faststart"]
        tipo = "video/mp4"
    elif formato == "mudo":   # el mismo video sin la pista de audio (no se vuelve a comprimir)
        out = d / f"{nombre}_sin_sonido.mp4"
        cmd = ["-c:v", "copy", "-an", "-movflags", "+faststart"]
        tipo = "video/mp4"
    elif formato == "gif":
        out = d / f"{nombre}.gif"
        cmd = ["-vf", "fps=12,scale=320:-2:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse", "-an"]
        tipo = "image/gif"
    else:
        return None
    if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), *cmd, str(out)], check=True)
    return out, tipo, out.name


# ------------------------------------------------------------------ video final: HD, Full HD o 4K con logo y etiqueta
# El navegador dibuja la capa (logo + «Generado con IA») en un PNG transparente del tamaño final; aquí solo se agranda
# el video y se le pone encima con ffmpeg. Así funciona igual en Windows, Mac y Linux, sin fuentes ni librerías extra
# (el ffmpeg de Homebrew y el 4.4.1 de Windows 7 pueden venir sin drawtext).
# 4K: si está Real-ESRGAN (ncnn + Vulkan, herramientas/realesrgan) se agranda cuadro a cuadro ×4; si no, lanczos.

SALIDAS_FINAL = {"hd": (720, 1280), "fhd": (1080, 1920), "4k": (2160, 3840)}
ESRGAN_DIR = RAIZ / "herramientas" / "realesrgan"
ESRGAN = ESRGAN_DIR / ("realesrgan-ncnn-vulkan.exe" if ES_WIN else "realesrgan-ncnn-vulkan")
FINALES: dict[str, dict] = {}
candado_final = threading.Lock()


def escalador_listo() -> bool:
    return ESRGAN.exists() and (ESRGAN_DIR / "models" / "realesrgan-x4plus.param").exists()


def medidas_final(src: Path, salida: str) -> tuple[int, int]:
    w, h = SALIDAS_FINAL[salida]
    s = _sondear(src)
    return (h, w) if s["w"] > s["h"] else (w, h)


def _png_medidas(png: bytes) -> tuple[int, int] | None:
    if len(png) < 24 or png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
        return None
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


def _fps(src: Path) -> str:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate",
                        "-of", "csv=p=0", str(src)], capture_output=True, text=True, check=True)
    return r.stdout.strip() or "24"


def _hacer_final(tid: str, nombre: str, salida: str, png: bytes | None):
    est = FINALES[tid]
    tmp = SAL / "export" / f"{tid}_cuadros"
    try:
        src = mp4(nombre)
        W, H = medidas_final(src, salida)
        d = SAL / "export"
        d.mkdir(exist_ok=True)
        out = d / f"{nombre}_{salida}{'_marca' if png else ''}.mp4"
        entradas, iv, ia = ["-i", str(src)], 0, 0
        if salida == "4k" and escalador_listo():
            est.update(fase="agrandando", detalle="Real-ESRGAN ×4, cuadro por cuadro")
            shutil.rmtree(tmp, ignore_errors=True)
            (tmp / "in").mkdir(parents=True)
            (tmp / "out").mkdir()
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), str(tmp / "in" / "%05d.png")], check=True)
            n = len(list((tmp / "in").glob("*.png")))
            proc = subprocess.Popen([str(ESRGAN), "-i", str(tmp / "in"), "-o", str(tmp / "out"), "-n", "realesrgan-x4plus",
                                     "-s", "4", "-f", "jpg", "-m", str(ESRGAN_DIR / "models")], cwd=ESRGAN_DIR,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_separado())
            est["pid"] = proc.pid
            while proc.poll() is None:
                est["progreso"] = round(0.9 * len(list((tmp / "out").glob("*.jpg"))) / max(1, n), 3)
                time.sleep(1)
            if proc.returncode == 0 and len(list((tmp / "out").glob("*.jpg"))) == n:
                entradas, iv, ia = ["-framerate", _fps(src), "-i", str(tmp / "out" / "%05d.jpg"), "-i", str(src)], 0, 1
            else:   # sin Vulkan o sin memoria de video: sigue con el agrandado simple
                est["aviso"] = "Real-ESRGAN no pudo correr en este equipo; se agrandó con el método simple."
        est.update(fase="armando", detalle=f"{W} × {H}", progreso=0.92)
        cadena = f"[{iv}:v]scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},setsar=1"
        if png:
            marca = d / f"{tid}_marca.png"
            marca.write_bytes(png)
            entradas += ["-i", str(marca)]
            k = entradas.count("-i") - 1
            filtro = f"{cadena}[v];[v][{k}:v]overlay=0:0:format=auto[o]"
        else:
            filtro = f"{cadena}[o]"
        subprocess.run(["ffmpeg", "-v", "error", "-y", *entradas, "-filter_complex", filtro, "-map", "[o]",
                        "-map", f"{ia}:a?", "-c:v", "libx264", "-crf", "17", "-preset", "medium", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)],
                       check=True, capture_output=True)
        est.update(fase="listo", progreso=1.0, archivo=out.name, url=f"/final/{out.name}", ancho=W, alto=H,
                   mb=round(out.stat().st_size / 2**20, 1))
    except (subprocess.CalledProcessError, OSError, StopIteration, ValueError) as e:
        err = getattr(e, "stderr", b"") or b""
        est.update(fase="error", error=(err.decode(errors="replace")[-300:] if err else str(e)[:300]))
    finally:
        est["fin"] = time.time()
        shutil.rmtree(tmp, ignore_errors=True)
        for f in (SAL / "export").glob(f"{tid}_marca.png"):
            f.unlink(missing_ok=True)


def _medir(src: Path) -> tuple[float, bool]:
    """(segundos, tiene sonido) leyendo la cabecera que imprime ffmpeg (ffprobe no siempre viene en Windows)."""
    err = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(src)], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    seg = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
    return seg, bool(re.search(r"Stream #\S+.*: Audio:", err))


def _hacer_musica(tid: str, nombre: str, estilo: str, modelo: str, mezcla: str):
    """Lyria por OpenRouter compone la música y ffmpeg la pone en el video (bajo el sonido de H3 o sola)."""
    est = FINALES[tid]
    try:
        src = mp4(nombre)
        seg, con_sonido = _medir(src)
        est.update(fase="componiendo", detalle=f"Lyria {modelo}", progreso=0.1)
        mp3, texto, costo = conectores.componer(estilo, seg, modelo)
        d = SAL / "musica"
        d.mkdir(exist_ok=True)
        pista = d / f"{nombre}_{tid}.mp3"
        pista.write_bytes(mp3)
        (d / f"{nombre}_{tid}.json").write_text(json.dumps({"estilo": estilo, "modelo": conectores.LYRIA.get(modelo),
                                                            "costo": costo, "texto": texto}, ensure_ascii=False))
        est.update(fase="mezclando", progreso=0.85, costo=costo)
        (SAL / "export").mkdir(exist_ok=True)
        out = SAL / "export" / f"{nombre}_musica.mp4"
        juntos = con_sonido and mezcla == "encima"
        fin = max(0.0, seg - 0.8)
        musica = f"[1:a]atrim=0:{seg:.3f},asetpts=PTS-STARTPTS,afade=t=out:st={fin:.3f}:d=0.8,volume={0.35 if juntos else 1}[m]"
        filtro = musica + (";[0:a][m]amix=inputs=2:duration=first:normalize=0[a]" if juntos else ";[m]anull[a]")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-i", str(pista), "-filter_complex", filtro,
                        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                        "-movflags", "+faststart", str(out)], check=True, capture_output=True)
        est.update(fase="listo", progreso=1.0, archivo=out.name, url=f"/final/{out.name}",
                   mb=round(out.stat().st_size / 2**20, 1))
    except conectores.ErrorConector as e:
        est.update(fase="error", error=str(e))
    except (subprocess.CalledProcessError, OSError, ValueError) as e:
        err = getattr(e, "stderr", b"") or b""
        est.update(fase="error", error=(err.decode(errors="replace")[-300:] if err else str(e)[:300]))
    finally:
        est["fin"] = time.time()


def crear_musica(d: dict) -> dict:
    nombre, estilo = str(d.get("nombre", "")), str(d.get("estilo", "")).strip()
    modelo = d.get("modelo") if d.get("modelo") in conectores.LYRIA else "clip"
    mezcla = d.get("mezcla") if d.get("mezcla") in ("encima", "sola") else "encima"
    if not re.fullmatch(r"[\w.\-]+", nombre) or not mp4(nombre):
        return {"error": "No encuentro ese video."}
    if not estilo:
        return {"error": "Describe la música (por ejemplo: piano suave y alegre)."}
    if not conectores.llave():
        return {"error": "Falta la llave de OpenRouter: ponla en Conectores."}
    with candado_final:
        if any(f["fase"] not in ("listo", "error") for f in FINALES.values()):
            return {"error": "Ya hay un video final o una música armándose. Espera a que termine."}
        tid = f"f{int(time.time() * 1000) % 10**10}"
        FINALES[tid] = {"id": tid, "nombre": nombre, "tipo": "musica", "fase": "empezando", "progreso": 0.0,
                        "inicio": time.time()}
    threading.Thread(target=_hacer_musica, args=(tid, nombre, estilo, modelo, mezcla), daemon=True).start()
    return {"ok": True, "id": tid}


def crear_final(d: dict) -> dict:
    nombre, salida = str(d.get("nombre", "")), str(d.get("salida", ""))
    if not re.fullmatch(r"[\w.\-]+", nombre) or salida not in SALIDAS_FINAL:
        return {"error": "Falta el video o la salida (hd, fhd o 4k)."}
    src = mp4(nombre)
    if not src:
        return {"error": "No encuentro ese video."}
    png = None
    if d.get("marca"):
        m = re.fullmatch(r"data:image/png;base64,([A-Za-z0-9+/=]+)", str(d["marca"]))
        try:
            png = base64.b64decode(m.group(1), validate=True) if m else None
        except ValueError:
            png = None
        if not png or len(png) > 25 * 2**20 or _png_medidas(png) != medidas_final(src, salida):
            return {"error": "La capa del logo no tiene el tamaño del video final."}
    with candado_final:
        if any(f["fase"] not in ("listo", "error") for f in FINALES.values()):
            return {"error": "Ya hay un video final armándose. Espera a que termine."}
        tid = f"f{int(time.time() * 1000) % 10**10}"
        FINALES[tid] = {"id": tid, "nombre": nombre, "salida": salida, "fase": "empezando", "progreso": 0.0,
                        "inicio": time.time()}
    threading.Thread(target=_hacer_final, args=(tid, nombre, salida, png), daemon=True).start()
    return {"ok": True, "id": tid}


# ------------------------------------------------------------------ línea de tiempo (escenas seguidas)
# linea.json guarda solo el orden: [{"uid", "id"}], donde id es la corrida (c018). Todo lo demás se resuelve
# en cada consulta a partir de las corridas y la cola, así una escena que se está generando pasa sola a «lista».

LINEA = RAIZ / "linea.json"
candado_linea = threading.Lock()
FUNDIDO = 0.35   # segundos que se superponen dos escenas en el fundido


def leer_linea() -> dict:
    d = _json(LINEA) if LINEA.exists() else {}
    return {"clips": [k for k in d.get("clips", []) if isinstance(k, dict) and "uid" in k and "id" in k],
            "transicion": d.get("transicion") if d.get("transicion") in ("corte", "fundido") else "corte"}


def guardar_linea(d: dict):
    tmp = LINEA.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    tmp.replace(LINEA)


def linea_resuelta(corridas: list, c: dict) -> dict:
    d = leer_linea()
    por_run, por_job = {r["id"]: r for r in corridas}, {j["id"]: j for j in c["trabajos"]}
    clips = []
    for k in d["clips"]:
        r, j = por_run.get(k["id"]), por_job.get(k["id"])
        e = {"uid": k["uid"], "id": k["id"]}
        if r and r.get("video") and "vivo" not in r:
            p = r["params"]
            fps, f = float(p.get("fps") or 16), int(p.get("cuadros") or 0)
            e.update(estado="listo", video=r["video"], nombre=r["nombre"], tira=f"/tira/{r['nombre']}.jpg",
                     dur=round(f / fps, 2) if f else 2.0, ancho=int(p.get("ancho") or 0), alto=int(p.get("alto") or 0),
                     motor=r["motor"], texto=r.get("prompt_es") or r.get("prompt_en") or "")
        elif (r and "vivo" in r) or (j and j["estado"] in ("pendiente", "en curso", "esperando")):
            q = j or {}
            m = q.get("motor") or (r or {}).get("motor") or "wan"
            e.update(estado="generando" if r and "vivo" in r else "espera", sigue=q.get("estado") == "esperando", motor=m,
                     dur=round(int(q.get("cuadros") or 33) / MOTORES[m]["fps"], 2),
                     ancho=q.get("ancho"), alto=q.get("alto"), texto=q.get("prompt_es") or q.get("prompt_en") or "")
        else:
            e.update(estado="falta", dur=2.0, texto=(j or {}).get("prompt_es") or "",
                     motivo="Está en la papelera" if j and j.get("estado") == "borrado"
                     else "Se canceló" if j and j.get("estado") == "cancelado" else "No se pudo generar")
        clips.append(e)
    return {"clips": clips, "transicion": d["transicion"]}


def nombre_de(i: str) -> str | None:
    """Nombre del video de una corrida (c018 → c018_h3_384x672_90f_4p)."""
    for f in sorted(SAL.glob(f"{i}_*")):
        if f.suffix == ".avi" or (f.suffix == ".mp4" and not f.name.endswith(".visor.mp4")):
            return f.stem
    return None


def tira(nombre: str) -> Path | None:
    """Seis cuadros del video en fila, para dibujar la escena en la línea de tiempo."""
    src = mp4(nombre)
    if not src:
        return None
    d = SAL / "tiras"
    d.mkdir(exist_ok=True)
    out = d / f"{nombre}.jpg"
    if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
        m = re.search(r"_(\d+)f_", nombre)
        cada = max(1, int(m.group(1)) // 6) if m else 4
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf",
                        f"select='not(mod(n\\,{cada}))',scale=-2:120,tile=6x1", "-frames:v", "1", "-q:v", "4", str(out)],
                       check=True)
    return out


def portada(nombre: str) -> Path | None:
    """Un cuadro del video (a los 0,4 s) como imagen liviana: la lista la muestra sin cargar el video."""
    src = mp4(nombre)
    if not src:
        return None
    d = SAL / "portadas"
    d.mkdir(exist_ok=True)
    out = d / f"{nombre}.jpg"
    if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "0.4", "-i", str(src), "-frames:v", "1",
                        "-vf", "scale=360:-2", "-q:v", "4", str(out)], check=True)
    return out


def guardar_linea_desde(d: dict) -> str | None:
    clips = d.get("clips")
    if not isinstance(clips, list) or len(clips) > 80:
        return "La línea no es válida."
    limpio = []
    for k in clips:
        if not (isinstance(k, dict) and re.fullmatch(r"[0-9a-z]{1,16}", str(k.get("uid", "")))
                and re.fullmatch(r"\w{1,40}", str(k.get("id", "")))):
            return "Hay una escena que no es válida."
        limpio.append({"uid": k["uid"], "id": k["id"]})
    t = d.get("transicion") if d.get("transicion") in ("corte", "fundido") else "corte"
    with candado_linea:
        guardar_linea({"clips": limpio, "transicion": t})
    return None


def continuar_escena(d: dict) -> dict:
    """Pone en la cola una escena nueva que empieza en el último cuadro de otra, y la mete justo después."""
    uid, es, en = str(d.get("uid", "")), str(d.get("prompt_es", "")).strip()[:1500], str(d.get("prompt_en", "")).strip()[:1500]
    try:
        dur = int(d.get("dur") or 4)
    except (TypeError, ValueError):
        dur = 4
    if dur not in MOTORES["h3"]["cuadros"]:
        return {"error": "Esa duración no está disponible."}
    if not es and not en:
        return {"error": "Cuenta qué pasa en la escena siguiente."}
    k = next((x for x in leer_linea()["clips"] if x["uid"] == uid), None)
    nombre = nombre_de(k["id"]) if k else None
    src = mp4(nombre) if nombre else None
    if not src:
        return {"error": "Esa escena todavía no tiene video."}
    if not en:
        t = traducir(es)
        if t.get("error"):
            return {"error": "El traductor no respondió. Abre Docker e inténtalo de nuevo."}
        en = t["en"]
    foto = foto_ultimo_cuadro(nombre)
    if foto.get("error"):
        return foto
    m = re.search(r"_(\d+)x(\d+)_", nombre)
    w, h = (int(m.group(1)), int(m.group(2))) if m else (384, 672)
    if (w, h) not in MOTORES["h3"]["tamanos"]:
        w, h = (672, 384) if w > h else (384, 672)
    j = crear_trabajo(es, en, "h3", w, h, dur, int.from_bytes(os.urandom(3), "big"), foto["foto"])
    with candado_linea:
        L = leer_linea()
        pos = next((i for i, x in enumerate(L["clips"]) if x["uid"] == uid), len(L["clips"]) - 1)
        L["clips"].insert(pos + 1, {"uid": os.urandom(5).hex(), "id": j["id"]})
        guardar_linea(L)
    return {"ok": True, "trabajo": j["id"], "foto": foto["url"]}


def foto_ultimo_cuadro(nombre: str) -> dict:
    """Guarda el último cuadro de un video como foto de referencia (para que la escena siguiente empiece ahí)."""
    src = mp4(nombre)
    if not src:
        return {"error": "Esa escena no tiene video."}
    REF.mkdir(exist_ok=True)
    cuadro = REF / f"_ultimo_{nombre}.jpg"
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-sseof", "-0.3", "-i", str(src), "-update", "1", "-q:v", "2",
                        str(cuadro)], capture_output=True)
    if r.returncode or not cuadro.exists():
        return {"error": "No se pudo leer el último cuadro."}
    foto = guardar_foto(cuadro.read_bytes(), "image/jpeg")
    cuadro.unlink(missing_ok=True)
    return foto


def crear_escenas(d: dict) -> dict:
    """Modo Escenas: varias escenas de una vez. Con «continuidad», cada una espera a la anterior y empieza en su
    último cuadro (solo H3). Se agregan a la línea de tiempo, nueva o al final."""
    motor = d.get("motor") if d.get("motor") in ("wan", "h3") else "h3"   # Paisajes: solo video suelto
    seguir = bool(d.get("continuidad"))
    if seguir:
        motor = "h3"
    try:
        w, h = int(d["ancho"]), int(d["alto"])
    except (KeyError, TypeError, ValueError):
        return {"error": "Falta el tamaño del video."}
    if (w, h) not in MOTORES[motor]["tamanos"]:
        return {"error": "Ese tamaño no está disponible para ese motor."}
    escenas = d.get("escenas")
    if not isinstance(escenas, list) or not 1 <= len(escenas) <= 20:
        return {"error": "Escribe entre 1 y 20 escenas."}
    listas = []
    for n, e in enumerate(escenas, 1):
        es = str((e or {}).get("es", "")).strip()[:1500]
        try:
            dur = int((e or {}).get("dur") or 2)
        except (TypeError, ValueError):
            dur = 2
        if not es:
            return {"error": f"La escena {n} está vacía."}
        if dur not in MOTORES[motor]["cuadros"]:
            return {"error": f"La escena {n} tiene una duración que ese motor no hace."}
        en = str((e or {}).get("en") or "").replace("<", "").replace(">", "").strip()[:1500]
        if not en:   # los ejemplos ya traen su inglés optimizado: no pasan por el traductor
            tr = traducir(es)
            if tr.get("error"):
                return {"error": "El traductor no respondió. Abre Docker e inténtalo de nuevo."}
            en = tr["en"]
        listas.append((es, en, dur))
    foto = str(d.get("foto") or "") or None
    if foto and (motor != "h3" or not re.fullmatch(r"[0-9a-f]{14}\.(jpg|png|webp)", foto) or not (REF / foto).exists()):
        return {"error": "La foto de inicio solo funciona con el motor de calidad (H3)."}
    if foto and not h3_foto_posible():
        return {"error": "La foto de inicio todavía no funciona con H3 en 2 pasos (pi-H3). Genera solo con texto."}
    sigue_de = str(d.get("sigue_de") or "") or None
    serie = str(d.get("serie") or "") or os.urandom(4).hex()
    if not re.fullmatch(r"[0-9a-f]{1,16}", serie):
        return {"error": "Serie no válida."}
    with candado:
        c = leer_cola()
        if sigue_de and not any(j["id"] == sigue_de for j in c["trabajos"]):
            sigue_de = None
        hechos = []
        for k, (es, en, dur) in enumerate(listas):
            j = {"id": f"c{c['siguiente']:03d}", "prompt_es": es, "prompt_en": en.replace("<", "").replace(">", ""),
                 "motor": motor, "ancho": w, "alto": h, "cuadros": MOTORES[motor]["cuadros"][dur], "dur": dur,
                 "semilla": int.from_bytes(os.urandom(3), "big"), "foto": foto if k == 0 and not sigue_de else None,
                 "estado": "pendiente", "creado": time.time(), "serie": serie}
            if d.get("liviano") and motor == "wan":
                j["liviano"] = True
            anterior = hechos[-1]["id"] if hechos else sigue_de
            if seguir and anterior:
                j["estado"], j["sigue_de"] = "esperando", anterior
            c["siguiente"] += 1
            c["trabajos"].append(j)
            hechos.append(j)
        guardar_cola(c)
    with candado_linea:
        L = leer_linea()
        nuevos = [{"uid": os.urandom(5).hex(), "id": j["id"]} for j in hechos]
        L["clips"] = nuevos if d.get("linea") == "nueva" else L["clips"] + nuevos
        guardar_linea(L)
    return {"ok": True, "serie": serie, "trabajos": [{"id": j["id"], "estado": j["estado"], "dur": j["dur"]} for j in hechos]}


def cambiar_texto(i: str, es: str) -> dict:
    es = es.strip()[:1500]
    if not es:
        return {"error": "La escena no puede quedar vacía."}
    tr = traducir(es)
    if tr.get("error"):
        return {"error": "El traductor no respondió."}
    with candado:
        c = leer_cola()
        j = next((x for x in c["trabajos"] if x["id"] == i), None)
        if not j or j["estado"] not in ("pendiente", "esperando"):
            return {"error": "Esa escena ya empezó; su texto no se puede cambiar."}
        j["prompt_es"], j["prompt_en"] = es, tr["en"].replace("<", "").replace(">", "")
        guardar_cola(c)
    return {"ok": True}


def _sondear(f: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
                        "-of", "json", str(f)], capture_output=True, text=True, check=True)
    d = json.loads(r.stdout)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    return {"w": int(v["width"]), "h": int(v["height"]), "dur": float(d["format"]["duration"]),
            "audio": any(s["codec_type"] == "audio" for s in d["streams"])}


def exportar_linea() -> dict:
    """Une las escenas listas, en orden, en un solo MP4 (corte o fundido). Va a salidas/export/linea_*.mp4."""
    L = leer_linea()
    fuentes = [mp4(n) for n in (nombre_de(k["id"]) for k in L["clips"]) if n]
    fuentes = [f for f in fuentes if f]
    if not fuentes:
        return {"error": "Agrega al menos una escena lista a la línea."}
    info = [_sondear(f) for f in fuentes]
    W, H = info[0]["w"], info[0]["h"]
    con_audio = any(i["audio"] for i in info)
    fundido = L["transicion"] == "fundido" and len(fuentes) > 1 and all(i["dur"] > 2 * FUNDIDO for i in info)
    ent, fil = [], []
    for n, (f, i) in enumerate(zip(fuentes, info)):
        ent += ["-i", str(f)]
        fil.append(f"[{n}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,"
                   f"fps=24,format=yuv420p,setsar=1,trim=0:{i['dur']:.3f},setpts=PTS-STARTPTS[v{n}]")
        if con_audio:
            if i["audio"]:
                fil.append(f"[{n}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad,"
                           f"atrim=0:{i['dur']:.3f},asetpts=PTS-STARTPTS[a{n}]")
            else:
                fil.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{i['dur']:.3f},aformat=sample_fmts=fltp:channel_layouts=stereo,"
                           f"asetpts=PTS-STARTPTS[a{n}]")
    if fundido:
        v, a, largo = "v0", "a0", info[0]["dur"]
        for n in range(1, len(info)):
            fil.append(f"[{v}][v{n}]xfade=transition=fade:duration={FUNDIDO}:offset={largo - FUNDIDO:.3f}[x{n}]")
            v = f"x{n}"
            if con_audio:
                fil.append(f"[{a}][a{n}]acrossfade=d={FUNDIDO}[y{n}]")
                a = f"y{n}"
            largo += info[n]["dur"] - FUNDIDO
        salida_v, salida_a = v, a
    else:
        pares = "".join(f"[v{n}]" + (f"[a{n}]" if con_audio else "") for n in range(len(info)))
        fil.append(f"{pares}concat=n={len(info)}:v=1:a={1 if con_audio else 0}[vf]" + ("[af]" if con_audio else ""))
        salida_v, salida_a = "vf", "af"
        largo = sum(i["dur"] for i in info)
    d = SAL / "export"
    d.mkdir(exist_ok=True)
    out = d / f"linea_{time.strftime('%Y%m%d-%H%M%S')}-{int(time.time() * 1000) % 1000:03d}.mp4"
    cmd = ["ffmpeg", "-v", "error", "-y", *ent, "-filter_complex", ";".join(fil), "-map", f"[{salida_v}]"]
    cmd += (["-map", f"[{salida_a}]", "-c:a", "aac", "-b:a", "160k"] if con_audio else ["-an"])
    cmd += ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        return {"error": "ffmpeg no pudo unir las escenas: " + r.stderr.strip()[-300:]}
    return {"ok": True, "archivo": out.name, "url": f"/exportar-linea/{out.name}", "seg": round(largo, 2),
            "escenas": len(info), "ancho": W, "alto": H}


estudio_voz = EstudioVoz(RAIZ, procesos, mp4)


# ------------------------------------------------------------------ página

def pagina() -> bytes:
    """ui.html se lee en cada pedido (se puede retocar sin reiniciar) y lleva el logo de JMD incrustado."""
    logo = (RAIZ / "jmd-logo.svg").read_text()
    logo = re.sub(r"<\?xml[^>]*\?>", "", logo)
    logo = re.sub(r'<svg ([^>]*?)width="\d+" height="\d+"([^>]*?) style="[^"]*"', r'<svg class="logo" \1\2', logo, count=1)
    return (RAIZ / "ui.html").read_text().replace("<!--LOGO-->", logo.strip()).encode()


# ------------------------------------------------------------------ servidor

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def enviar(self, cuerpo, tipo="application/json", codigo=200, descarga: str | None = None, cache: int = 0):
        if not isinstance(cuerpo, bytes):
            cuerpo = json.dumps(cuerpo, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        if descarga:
            self.send_header("Content-Disposition", f'attachment; filename="{descarga}"')
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", f"max-age={cache}" if cache else "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def foto_viva(self, rel: str):
        """Foto viva: página que anima fotos en el navegador. COOP/COEP para que el modelo use varios hilos."""
        f = (RAIZ / "foto-viva" / rel).resolve()
        if not str(f).startswith(str((RAIZ / "foto-viva").resolve())) or not f.is_file():
            return self.enviar({"error": "no encontrado"}, codigo=404)
        tipos = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".mjs": "text/javascript",
                 ".wasm": "application/wasm", ".onnx": "application/octet-stream", ".json": "application/json"}
        cuerpo = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", tipos.get(f.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store" if f.suffix in (".html", ".js") else "max-age=86400")
        self.end_headers()
        self.wfile.write(cuerpo)

    def enviar_archivo(self, f: Path, tipo: str, cache: int = 3600):
        """Sirve un archivo entero o el trozo que pide el navegador (Range), así un video no se baja dos veces."""
        largo = f.stat().st_size
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", "").strip())
        if not m or (not m.group(1) and not m.group(2)):
            self.send_response(200)
            ini, fin = 0, largo - 1
        else:
            if m.group(1):
                ini, fin = int(m.group(1)), int(m.group(2)) if m.group(2) else largo - 1
            else:
                ini, fin = max(0, largo - int(m.group(2))), largo - 1
            fin = min(fin, largo - 1)
            if ini > fin:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{largo}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {ini}-{fin}/{largo}")
        self.send_header("Content-Type", tipo)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(fin - ini + 1))
        self.send_header("Cache-Control", f"max-age={cache}")
        self.send_header("Last-Modified", self.date_time_string(int(f.stat().st_mtime)))
        self.end_headers()
        with open(f, "rb") as h:
            h.seek(ini)
            resta = fin - ini + 1
            while resta > 0:
                trozo = h.read(min(resta, 1 << 20))
                if not trozo:
                    break
                try:
                    self.wfile.write(trozo)
                except (BrokenPipeError, ConnectionResetError):
                    return
                resta -= len(trozo)

    def cuerpo(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return {}

    def do_GET(self):
        ruta = self.path.split("?")[0]
        if ruta == "/":
            return self.enviar(pagina(), "text/html; charset=utf-8")
        if ruta == "/voz/":
            estilos = re.search(r"<style>.*?</style>", (RAIZ / "ui.html").read_text(), re.S).group(0)
            pagina_voz = (RAIZ / "voz" / "ui.html").read_text().replace("<!--ESTILOS-->", estilos)
            return self.enviar(pagina_voz.encode(), "text/html; charset=utf-8")
        if ruta == "/api/agentes":
            return self.enviar(skill_agente("estado-skill"))
        if ruta == "/api/conectores":
            return self.enviar(conectores.estado())
        if ruta == "/api/voz/estado":
            return self.enviar(estudio_voz.estado())
        if ruta == "/api/voz/videos":
            return self.enviar({"videos": estudio_voz.videos()})
        if ruta.startswith("/voz/archivo/"):
            archivo = estudio_voz.archivo(ruta[len("/voz/archivo/"):])
            if archivo:
                return self.enviar_archivo(archivo, "audio/wav" if archivo.suffix == ".wav" else "video/mp4", cache=0)
            return self.enviar({"error": "No se encuentra ese archivo de voz."}, codigo=404)
        if ruta == "/api/estado":
            return self.enviar(estado())
        if ruta == "/foto-viva":
            self.send_response(301)
            self.send_header("Location", "/foto-viva/")
            self.end_headers()
            return
        m = re.fullmatch(r"/foto-viva/([\w\-./]*)", ruta)
        if m and ".." not in m.group(1):
            return self.foto_viva(m.group(1) or "index.html")
        m = re.fullmatch(r"/ref/([0-9a-f]{14}\.(jpg|png|webp))", ruta)
        if m and (REF / m.group(1)).exists():
            return self.enviar_archivo(REF / m.group(1), "image/" + m.group(2).replace("jpg", "jpeg"))
        if ruta == "/jmd-logo.svg":
            return self.enviar((RAIZ / "jmd-logo.svg").read_bytes(), "image/svg+xml", cache=86400)
        m = re.fullmatch(r"/api/final/(f\d+)", ruta)
        if m:
            f = FINALES.get(m.group(1))
            return self.enviar({k: v for k, v in f.items() if k != "pid"} if f else {"error": "no encontrado"},
                               codigo=200 if f else 404)
        m = re.fullmatch(r"/final/([\w.\-]+\.mp4)", ruta)
        if m and (SAL / "export" / m.group(1)).exists():
            f = SAL / "export" / m.group(1)
            if "ver" in self.path:
                return self.enviar_archivo(f, "video/mp4", cache=0)
            return self.enviar(f.read_bytes(), "video/mp4", descarga=m.group(1))
        if ruta == "/gsap.min.js":
            return self.enviar((RAIZ / "gsap.min.js").read_bytes(), "text/javascript", cache=86400)
        m = re.fullmatch(r"/exportar/([\w.\-]+)", ruta)
        if m:
            f = re.search(r"[?&]f=(\w+)", self.path)
            try:
                x = exportar(m.group(1), f.group(1) if f else "mp4")
            except subprocess.CalledProcessError:
                return self.enviar({"error": "No se pudo exportar el video."}, codigo=500)
            if x:
                return self.enviar(x[0].read_bytes(), x[1], descarga=x[2])
        m = re.fullmatch(r"/media/([\w.\-]+)\.mp4", ruta)
        if m:
            f = mp4(m.group(1))
            if f:
                return self.enviar_archivo(f, "video/mp4")
        m = re.fullmatch(r"/portada/([\w.\-]+)\.jpg", ruta)
        if m:
            try:
                f = portada(m.group(1))
            except subprocess.CalledProcessError:
                f = None
            if f:
                return self.enviar_archivo(f, "image/jpeg")
        m = re.fullmatch(r"/tira/([\w.\-]+)\.jpg", ruta)
        if m:
            try:
                f = tira(m.group(1))
            except subprocess.CalledProcessError:
                f = None
            if f:
                return self.enviar_archivo(f, "image/jpeg")
        m = re.fullmatch(r"/exportar-linea/(linea_[\d\-]+\.mp4)", ruta)
        if m and (SAL / "export" / m.group(1)).exists():
            descarga = None if "ver" in self.path else m.group(1)
            return self.enviar((SAL / "export" / m.group(1)).read_bytes(), "video/mp4", descarga=descarga)
        self.enviar({"error": "no encontrado"}, codigo=404)

    def do_PUT(self):
        if self.path == "/api/linea":
            err = guardar_linea_desde(self.cuerpo())
            return self.enviar({"error": err} if err else {"ok": True}, codigo=400 if err else 200)
        self.enviar({"error": "no encontrado"}, codigo=404)

    def do_POST(self):
        if self.path == "/api/foto":   # el cuerpo es la imagen tal cual, no JSON
            n = int(self.headers.get("Content-Length") or 0)
            if n > 26 * 2**20:
                return self.enviar({"error": "La foto pesa más de 25 MB."}, codigo=413)
            r = guardar_foto(self.rfile.read(n), self.headers.get("Content-Type", ""))
            return self.enviar(r, codigo=400 if "error" in r else 200)
        if self.path == "/api/foto-viva/guardar":   # el video que grabó Foto viva, tal cual, a salidas/foto-viva/
            n = int(self.headers.get("Content-Length") or 0)
            ext = {"video/mp4": "mp4", "video/webm": "webm"}.get(self.headers.get("Content-Type", "").split(";")[0])
            if not ext or not 1000 < n <= 200 * 2**20:
                return self.enviar({"error": "Ese video no se puede guardar."}, codigo=400)
            d = SAL / "foto-viva"
            d.mkdir(exist_ok=True)
            f = d / f"foto-viva-{time.strftime('%Y%m%d-%H%M%S')}.{ext}"
            f.write_bytes(self.rfile.read(n))
            return self.enviar({"ok": True, "archivo": str(f)})
        d = self.cuerpo()
        if self.path in ("/api/voz/generar", "/api/voz/unir"):
            try:
                if not isinstance(d, dict):
                    raise ValueError("Envía un objeto JSON.")
                r = estudio_voz.crear(d) if self.path.endswith("generar") else estudio_voz.unir(d)
                return self.enviar(r)
            except (ValueError, OSError, subprocess.SubprocessError) as e:
                return self.enviar({"error": str(e)[:400]}, codigo=400)
        if self.path == "/api/traducir":
            return self.enviar(traducir(str(d.get("es", ""))[:1500]))
        if self.path == "/api/cola":
            es, en = str(d.get("prompt_es", "")).strip()[:1500], str(d.get("prompt_en", "")).strip()[:1500]
            motor = d.get("motor", "wan")
            try:
                w, h, dur, s = int(d["ancho"]), int(d["alto"]), int(d["dur"]), int(d["semilla"])
            except (KeyError, TypeError, ValueError):
                return self.enviar({"error": "Faltan datos del trabajo."}, codigo=400)
            if not (en or es):
                return self.enviar({"error": "Escribe la escena antes de ponerla en la cola."}, codigo=400)
            m = MOTORES.get(motor)
            if not m or (w, h) not in m["tamanos"] or dur not in m["cuadros"] or not 0 <= s <= 2**31 - 1:
                return self.enviar({"error": "Motor, tamaño, duración o variante fuera de lo permitido."}, codigo=400)
            if motor == "h3" and max(w, h) == 1344 and not h3_maxima_posible():
                return self.enviar({"error": "El tamaño Máxima necesita una Mac con chip Apple o una tarjeta de video."}, codigo=400)
            if motor == "paisajes":
                from paisajes.motor import revisar
                if not paisajes_listo():
                    return self.enviar({"error": "Falta instalar el motor Paisajes (instalador → Paisajes)."}, codigo=400)
                if aviso := revisar(en or es):
                    return self.enviar({"error": aviso}, codigo=400)
            f = m["cuadros"][dur]
            foto = str(d.get("foto") or "")
            if foto and (motor != "h3" or not re.fullmatch(r"[0-9a-f]{14}\.(jpg|png|webp)", foto) or not (REF / foto).exists()):
                return self.enviar({"error": "La foto de referencia solo funciona con el motor de calidad (H3)."}, codigo=400)
            if foto and not h3_foto_posible():
                return self.enviar({"error": "La foto de inicio todavía no funciona con H3 en 2 pasos (pi-H3). Genera solo con texto."}, codigo=400)
            return self.enviar(crear_trabajo(es, en, motor, w, h, dur, s, foto or None, bool(d.get("liviano"))))
        if self.path == "/api/detener":
            vivos = procesos()
            with candado:
                c = leer_cola()
                for j in c["trabajos"]:
                    v = vivos.get(nombre_video(j))
                    if j["estado"] == "en curso" and v and v.get("pid"):  # solo trabajos que lanzó esta cola
                        j["fin"] = "detenido"
                        guardar_cola(c)
                        os.kill(v["pid"], signal.SIGTERM)
                        return self.enviar({"ok": True})
            return self.enviar({"error": "No hay un trabajo de la cola en curso."}, codigo=409)
        m = re.fullmatch(r"/api/video/(\w+)/restaurar", self.path)
        if m:
            return self.enviar({"ok": restaurar_video(m.group(1))})
        if self.path == "/api/escenas":
            r = crear_escenas(d)
            return self.enviar(r, codigo=400 if "error" in r else 200)
        m = re.fullmatch(r"/api/cola/(c\d+)/texto", self.path)
        if m:
            r = cambiar_texto(m.group(1), str(d.get("es", "")))
            return self.enviar(r, codigo=400 if "error" in r else 200)
        if self.path == "/api/conectores":   # la llave entra aquí y nunca vuelve a salir
            try:
                conectores.guardar_llave(None if (d or {}).get("borrar") else str((d or {}).get("llave", "")))
            except conectores.ErrorConector as e:
                return self.enviar({"error": str(e)}, codigo=400)
            return self.enviar(conectores.estado())
        if self.path == "/api/prompt":
            try:
                return self.enviar(conectores.mejorar_prompt(str((d or {}).get("es", "")), str((d or {}).get("motor", "wan"))))
            except conectores.ErrorConector as e:
                return self.enviar({"error": str(e)}, codigo=400)
        if self.path == "/api/musica":
            r = crear_musica(d if isinstance(d, dict) else {})
            return self.enviar(r, codigo=400 if "error" in r else 200)
        if self.path == "/api/agentes":
            ag = (d or {}).get("agente") if isinstance(d, dict) else None
            if ag not in ("claude", "deepseek", "codex"):
                return self.enviar({"error": "Elige Claude, DeepSeek o Codex."}, codigo=400)
            r = skill_agente("instalar-skill", "--agente", ag)
            return self.enviar(r, codigo=400 if "error" in r else 200)
        if self.path == "/api/final":
            r = crear_final(d if isinstance(d, dict) else {})
            return self.enviar(r, codigo=400 if "error" in r else 200)
        if self.path in ("/api/linea/continuar", "/api/linea/exportar"):
            try:
                r = continuar_escena(d) if self.path.endswith("continuar") else exportar_linea()
            except (subprocess.CalledProcessError, OSError, ValueError, StopIteration) as e:
                r = {"error": f"No se pudo: {e}"[:300]}
            return self.enviar(r, codigo=400 if "error" in r else 200)
        self.enviar({"error": "no encontrado"}, codigo=404)

    def do_DELETE(self):
        if self.path == "/api/papelera":
            return self.enviar({"ok": True, "borrados": vaciar_papelera()})
        m = re.fullmatch(r"/api/video/(\w+)", self.path)
        if m:
            err = borrar_video(m.group(1))
            return self.enviar({"error": err} if err else {"ok": True}, codigo=409 if err else 200)
        m = re.fullmatch(r"/api/cola/(c\d+)", self.path)
        if not m:
            return self.enviar({"error": "no encontrado"}, codigo=404)
        with candado:
            c = leer_cola()
            fuera = next((j for j in c["trabajos"] if j["id"] == m.group(1) and j["estado"] in ("pendiente", "esperando")), None)
            if fuera:
                for j in c["trabajos"]:
                    if j.get("sigue_de") == fuera["id"]:
                        j["sigue_de"] = fuera.get("sigue_de")
                        if not j["sigue_de"] and j["estado"] == "esperando":
                            j["estado"] = "pendiente"
                c["trabajos"].remove(fuera)
                guardar_cola(c)
        if fuera:
            with candado_linea:
                L = leer_linea()
                L["clips"] = [k for k in L["clips"] if k["id"] != fuera["id"]]
                guardar_linea(L)
        self.enviar({"ok": bool(fuera)})


if __name__ == "__main__":
    SAL.mkdir(exist_ok=True)
    threading.Thread(target=obrero, daemon=True).start()
    print(f"JM VideoGen en http://127.0.0.1:{PUERTO}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PUERTO), H).serve_forever()
