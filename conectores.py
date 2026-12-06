"""Conectores opcionales de JM VideoGen (con internet y con costo). Solo biblioteca estándar.

- OpenRouter: escribe el prompt en inglés optimizado para cada motor (texto, centavos de dólar por mil prompts).
- Lyria 3 por OpenRouter: compone música para un video y la mezcla con ffmpeg (clip ~US$ 0,04; pro ~US$ 0,08).

La llave vive en `.env` del estudio (OPENROUTER_API_KEY=..., permisos 600, fuera de git) o en la variable de
entorno del mismo nombre. Nunca se devuelve ni se imprime: solo se informa si está o no.
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
ENV = RAIZ / ".env"
BASE = os.environ.get("JMVG_OPENROUTER_BASE", "https://openrouter.ai/api/v1").rstrip("/")
MODELO_TEXTO = os.environ.get("JMVG_MODELO_TEXTO", "deepseek/deepseek-v3.2")
LYRIA = {"clip": "google/lyria-3-clip-preview", "pro": "google/lyria-3-pro-preview"}
FORMATO_LLAVE = re.compile(r"sk-or-[A-Za-z0-9_\-]{20,200}")


class ErrorConector(Exception):
    pass


def llave() -> str:
    k = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if k:
        return k
    try:
        for linea in ENV.read_text(encoding="utf-8").splitlines():
            if linea.startswith("OPENROUTER_API_KEY="):
                return linea.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def estado() -> dict:
    return {"openrouter": bool(llave()), "desde": "variable de entorno" if os.environ.get("OPENROUTER_API_KEY") else
            ".env del estudio" if llave() else None, "modelo_texto": MODELO_TEXTO, "lyria": LYRIA}


def guardar_llave(k: str | None):
    """k=None la borra. Reescribe solo la línea de la llave y deja el resto del .env igual."""
    if k is not None and not FORMATO_LLAVE.fullmatch(k.strip()):
        raise ErrorConector("Esa no parece una llave de OpenRouter (empieza con sk-or-).")
    lineas = [l for l in (ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else [])
              if not l.startswith("OPENROUTER_API_KEY=")]
    if k is not None:
        lineas.append(f"OPENROUTER_API_KEY={k.strip()}")
    tmp = ENV.with_suffix(".tmp")
    tmp.write_text("\n".join(lineas) + ("\n" if lineas else ""), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:   # Windows: los permisos los da la carpeta del usuario
        pass
    os.replace(tmp, ENV)


def _pedir(cuerpo: dict, stream: bool = False, timeout: int = 60):
    k = llave()
    if not k:
        raise ErrorConector("Falta la llave de OpenRouter: ponla en Conectores.")
    req = urllib.request.Request(f"{BASE}/chat/completions", data=json.dumps(cuerpo).encode(), headers={
        "Authorization": f"Bearer {k}", "Content-Type": "application/json", "X-Title": "JM VideoGen"})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        try:
            detalle = json.loads(e.read().decode()).get("error", {}).get("message", "")
        except ValueError:
            detalle = ""
        raise ErrorConector({401: "OpenRouter rechazó la llave (¿venció o la rotaste?).",
                             402: "La cuenta de OpenRouter no tiene saldo."}.get(e.code, f"OpenRouter respondió {e.code}. {detalle}".strip()))
    except (urllib.error.URLError, TimeoutError) as e:
        raise ErrorConector(f"No hubo conexión con OpenRouter: {e}")


# ------------------------------------------------------------------ prompt optimizado

RECETA = {
    "wan": "Wan 2.1 1.3B (text to video, 16 fps, 2 s). One main subject and one clear action. Name the subject, the "
           "action, the place, the camera (close-up, tracking shot, wide shot) and the light. Under 45 words.",
    "h3": "MiniMax H3 (text to video with sound, 24 fps). One main subject and one clear action; subject, action, place, "
          "camera and light, then a final sentence 'With the sound of ...' describing the audio. Under 55 words.",
    "paisajes": "MiniDance, a tiny model trained ONLY on nature and landscape footage. Never mention animals, people, "
                "vehicles, buildings, text or cartoons. Describe the landscape like a stock-footage caption: viewpoint "
                "(aerial view, low angle, high vantage point), main elements with colors, sky and light. Under 30 words.",
}


def mejorar_prompt(es: str, motor: str) -> dict:
    """Español → prompt en inglés optimizado para el motor. Devuelve {"en", "costo"}."""
    es = es.strip()[:1500]
    if not es:
        raise ErrorConector("Escribe primero la escena.")
    r = _pedir({"model": MODELO_TEXTO, "temperature": 0.4, "max_tokens": 200, "messages": [
        {"role": "system", "content": "You write prompts for a local video generation model. Model: "
         + RECETA.get(motor, RECETA["wan"]) + " Translate the user's idea from Spanish and keep its meaning; add only "
         "visual detail that helps. Keep it family-friendly. Reply with the English prompt only, no quotes."},
        {"role": "user", "content": es}]})
    with r:
        d = json.loads(r.read())
    en = ((d.get("choices") or [{}])[0].get("message") or {}).get("content", "").strip().strip('"')
    if not en:
        raise ErrorConector("El modelo no devolvió texto.")
    return {"en": en.replace("<", "").replace(">", "")[:1500], "costo": (d.get("usage") or {}).get("cost"),
            "modelo": MODELO_TEXTO}


# ------------------------------------------------------------------ música con Lyria

def componer(estilo: str, segundos: float, modelo: str = "clip") -> tuple[bytes, str, float | None]:
    """Pide a Lyria una pieza instrumental. Devuelve (mp3, texto, costo en US$)."""
    estilo = estilo.strip()[:600]
    if not estilo:
        raise ErrorConector("Describe la música (por ejemplo: piano suave y alegre).")
    prompt = (f"Instrumental background music for a {max(1, round(segundos))}-second video: {estilo}. "
              "No vocals. Start right away, no long intro.")
    r = _pedir({"model": LYRIA.get(modelo, LYRIA["clip"]), "modalities": ["text", "audio"], "audio": {"format": "mp3"},
                "stream": True, "messages": [{"role": "user", "content": prompt}]}, stream=True, timeout=300)
    partes, texto, costo = [], [], None
    with r:
        for linea in r:
            linea = linea.decode(errors="replace").strip()
            if not linea.startswith("data:"):
                continue
            dato = linea[5:].strip()
            if dato == "[DONE]":
                break
            try:
                trozo = json.loads(dato)
            except ValueError:
                continue
            if trozo.get("error"):
                raise ErrorConector("Lyria: " + str(trozo["error"].get("message", trozo["error"]))[:300])
            costo = (trozo.get("usage") or {}).get("cost", costo)
            for c in trozo.get("choices", []):
                delta = c.get("delta") or {}
                audio = delta.get("audio") or {}
                partes.append(audio.get("data") or "")
                texto.append(delta.get("content") or audio.get("transcript") or "")
    mp3 = base64.b64decode("".join(partes)) if any(partes) else b""
    if not mp3:
        raise ErrorConector("Lyria no devolvió audio. " + "".join(texto)[:200])
    return mp3, "".join(texto).strip(), costo
