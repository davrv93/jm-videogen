"""API de voz: un trabajo a la vez y exportación sin tocar los videos originales."""
import copy
import json
import os
import re
import subprocess
import threading
import time
import uuid
import wave
from pathlib import Path

from .generar import backend

VOCES = ("Ryan", "Aiden", "Vivian", "Serena", "Uncle_Fu", "Dylan", "Eric", "Ono_Anna", "Sohee")


class EstudioVoz:
    def __init__(self, raiz, ocupado, buscar_video):
        self.raiz = Path(raiz)
        self.aqui = self.raiz / "voz"
        self.salidas = self.raiz / "salidas" / "voz"
        self.ocupado = ocupado
        self.buscar_video = buscar_video
        self.hardware = threading.Lock()
        self.lock = threading.Lock()
        self.actual = None

    def estado(self):
        py = self.aqui / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        try:
            conf = json.loads((self.aqui / "instalado.json").read_text())
            tamanos = [t for t in conf.get("tamanos", []) if t in ("0.6B", "1.7B")
                       and (self.aqui / "modelos" / (backend() + "-" + t) / "config.json").is_file()]
        except (OSError, ValueError):
            tamanos = []
        with self.lock:
            actual = copy.deepcopy(self.actual)
        return {"instalado": py.is_file() and bool(tamanos), "tamanos": tamanos,
                "backend": backend(), "voces": VOCES, "trabajo": actual}

    def crear(self, datos):
        texto = str(datos.get("texto", "")).strip()
        estilo = str(datos.get("estilo", "")).strip()
        voz, tamano = datos.get("voz", "Ryan"), datos.get("tamano", "1.7B")
        if not texto or len(texto) > 2500 or len(estilo) > 500:
            raise ValueError("Escribe entre 1 y 2500 caracteres; el estilo admite hasta 500.")
        if voz not in VOCES or tamano not in ("0.6B", "1.7B"):
            raise ValueError("La voz o el tamaño no son válidos.")
        estado = self.estado()
        if not estado["instalado"] or tamano not in estado["tamanos"]:
            raise ValueError("Instala ese modelo con Python 3.11–3.13: python voz/instalar.py --tamano " + tamano)
        with self.lock:
            if self.actual and self.actual["estado"] in ("esperando", "generando"):
                raise ValueError("Ya hay una voz en curso. Espera a que termine.")
            trabajo = {"id": uuid.uuid4().hex, "estado": "esperando", "inicio": time.time()}
            self.actual = trabajo
        threading.Thread(target=self._generar, args=(trabajo["id"], texto, voz, estilo, tamano), daemon=True).start()
        return {"id": trabajo["id"]}

    def _cambiar(self, **campos):
        with self.lock:
            self.actual.update(campos)

    def _generar(self, identificador, texto, voz, estilo, tamano):
        salida = self.salidas / (identificador + ".wav")
        try:
            # El mismo candado protege el arranque del motor de video en visor.py.
            while True:
                self.hardware.acquire()
                try:
                    if not self.ocupado():
                        break
                except Exception:
                    self.hardware.release()
                    raise
                self.hardware.release()
                time.sleep(2)
            try:
                self._cambiar(estado="generando")
                self.salidas.mkdir(parents=True, exist_ok=True)
                py = self.aqui / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                peticion = {"texto": texto, "voz": voz, "estilo": estilo, "tamano": tamano, "salida": str(salida)}
                with (self.salidas / (identificador + ".log")).open("w", encoding="utf-8") as log:
                    r = subprocess.run([str(py), str(self.aqui / "generar.py")],
                                       input=json.dumps(peticion), text=True, encoding="utf-8",
                                       stdout=log, stderr=log, timeout=3600)
                if r.returncode or not salida.is_file():
                    raise RuntimeError("Qwen no pudo generar la voz. Revisa salidas/voz/" + identificador + ".log")
                with wave.open(str(salida)) as wav:
                    dur = wav.getnframes() / wav.getframerate()
                self._cambiar(estado="listo", url="/voz/archivo/" + salida.name, dur=round(dur, 2))
            finally:
                self.hardware.release()
        except Exception as e:
            salida.unlink(missing_ok=True)
            self._cambiar(estado="error", error=str(e)[:400])

    def archivo(self, nombre):
        if not re.fullmatch(r"[0-9a-f]{32}(?:-[0-9a-f]{8})?\.(?:wav|mp4)", nombre):
            return None
        p = self.salidas / nombre
        return p if p.is_file() else None

    def videos(self):
        # Incluye clips exportados por la línea de tiempo y las salidas de los motores.
        sal = self.raiz / "salidas"
        archivos = list(sal.glob("*.avi")) + list(sal.glob("*.mp4")) + list((sal / "export").glob("linea_*.mp4"))
        normalizar = lambda p: p.stem[:-6] if p.stem.endswith(".visor") else p.stem
        nombres = sorted({normalizar(p) for p in archivos},
                         key=lambda n: max((p.stat().st_mtime for p in archivos
                                            if normalizar(p) == n), default=0), reverse=True)
        return nombres[:100]

    def unir(self, d):
        identificador, nombre = str(d.get("id", "")), str(d.get("video", ""))
        if not re.fullmatch(r"[0-9a-f]{32}", identificador) or not re.fullmatch(r"[\w.\-]+", nombre):
            raise ValueError("Elige una voz y un video válidos.")
        audio = self.archivo(identificador + ".wav")
        if not audio:
            raise ValueError("No se encuentra esa voz. Genera una primero.")
        if nombre not in self.videos():
            raise ValueError("No se encuentra el video seleccionado.")
        exportado = self.raiz / "salidas" / "export" / (nombre + ".mp4")
        video = exportado if re.fullmatch(r"linea_[\d-]+", nombre) and exportado.is_file() else self.buscar_video(nombre)
        if not video:
            raise ValueError("No se pudo abrir ese video.")
        with wave.open(str(audio)) as wav:
            dur_audio = wav.getnframes() / wav.getframerate()
        info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(video)],
                              capture_output=True, text=True, check=True, timeout=30)
        dur_video = float(json.loads(info.stdout)["format"]["duration"])
        if dur_audio > dur_video + 0.15:
            raise ValueError(f"La voz dura {dur_audio:.1f} s y el video {dur_video:.1f} s. Acorta el texto o exporta más escenas; no se recortó la voz.")
        salida = self.salidas / (identificador + "-" + uuid.uuid4().hex[:8] + ".mp4")
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-i", str(audio),
                            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-af", "apad",
                            "-c:a", "aac", "-b:a", "192k", "-t", str(dur_video),
                            "-movflags", "+faststart", str(salida)], capture_output=True, check=True, timeout=300)
        except Exception:
            salida.unlink(missing_ok=True)
            raise
        return {"url": "/voz/archivo/" + salida.name}
