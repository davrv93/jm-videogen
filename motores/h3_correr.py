"""Lanza un clip de MiniMax H3 para JM VideoGen (motor de calidad, con sonido, usa la GPU de la Mac).

Se ejecuta con el Python del proyecto H3 (`~/Downloads/h3-reto-4gb/.venv/bin/python`), no con el del sistema:

    python h3_correr.py --salida X.mp4 --progreso X.prog.json --fin X.fin.json \
        --ancho 384 --alto 672 --segundos 2.33 --semilla 2711 --prompt "..."

Receta: GGUF base de Abiray + LoRA LightX2V de 4 pasos v1.3 (fc1 con las mitades cambiadas), shift 6/3.
El avance (fase, paso, bloque) lo escribe el propio motor en --progreso; al terminar se escribe --fin con
tiempos por fase y el pico de memoria real del proceso.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

RETO = Path(os.environ.get("JMVG_H3", Path.home() / "Downloads" / "h3-reto-4gb"))
sys.path.insert(0, str(RETO))
sys.path.insert(0, str(RETO / "alternativa"))

from base_gguf import BASE, arreglar_formas  # noqa: E402

arreglar_formas()

from h3ul import lora as L  # noqa: E402
from h3ul.pipeline import Pipeline, Request  # noqa: E402
from reto.memoria import medir  # noqa: E402

LORA4 = RETO / "alternativa" / "loras" / "minimax_h3_fl2v_turbo_4step_v1.3_768p_bf16.safetensors"


def foto_a_latente(foto: str, ancho: int, alto: int, salida: str):
    """Lleva la foto al tamaño del video (recorte centrado, fondo blanco si trae transparencia) y la codifica
    con el VAE como UN cuadro. Ese latente entra al modelo como guía anclada en el cuadro 0."""
    import gc
    import subprocess

    import mlx.core as mx
    import numpy as np
    from h3ul.vae_enc import VideoEncoder

    filtro = (f"[1:v]scale={ancho}:{alto}:force_original_aspect_ratio=increase:flags=lanczos,"
              f"crop={ancho}:{alto}[f];[0:v][f]overlay=shortest=1,format=rgb24")
    crudo = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=white:s={ancho}x{alto}", "-i", foto,
                            "-filter_complex", filtro, "-frames:v", "1", "-f", "rawvideo", "-"],
                           capture_output=True, check=True).stdout
    cuadro = np.frombuffer(crudo, np.uint8).reshape(1, alto, ancho, 3)
    enc = VideoEncoder()
    z = enc.encode(cuadro)
    mx.eval(z)
    np.save(salida, np.array(z, dtype=np.float32))
    del enc, z
    gc.collect()
    mx.clear_cache()


def main():
    ap = argparse.ArgumentParser()
    for k in ("salida", "progreso", "fin", "prompt"):
        ap.add_argument(f"--{k}", required=True)
    ap.add_argument("--ancho", type=int, required=True)
    ap.add_argument("--alto", type=int, required=True)
    ap.add_argument("--segundos", type=float, required=True)
    ap.add_argument("--semilla", type=int, required=True)
    ap.add_argument("--pasos", type=int, default=4)
    ap.add_argument("--foto", help="imagen que será el primer cuadro del video (FL2VA)")
    a = ap.parse_args()

    t0 = time.time()
    fin = {"ok": False, "error": None}
    try:
        L.FC1_MITADES_CAMBIADAS = True
        pipe = Pipeline(RETO / "models", dit_file=str(BASE))
        pipe.progress_file = a.progreso
        pipe.max_swap_gib = 15.0   # tope autorizado por el dueño para H3 el 29-11-2026
        pipe.min_free_gib = 3.0    # el motor pide 6 GiB libres por defecto; aquí el disco suele tener ~7
        guia = None
        if a.foto:   # antes de cargar el DiT, para no sumar memorias
            guia = str(Path(a.progreso).with_suffix("")) + ".guia.npy"
            foto_a_latente(a.foto, a.ancho, a.alto, guia)
        pipe.load_dit("stream")
        pipe.dit.w.loras = [(L.LoraFile(LORA4), 1.0)]
        req = Request(prompt=a.prompt, width=a.ancho, height=a.alto, seconds=a.segundos, steps=a.pasos,
                      seed=a.semilla, shift_video=6.0, shift_audio=3.0, dit_mode="stream", out=a.salida, guide=guia)
        rep = pipe.generate(req, keep_dit=False)
        fin.update(ok=bool(rep.ok), error=rep.error, cuadros=rep.frames, fases=rep.phases,
                   seg_pasos=[round(s, 1) for s in rep.step_seconds])
    except Exception as e:  # que el visor siempre tenga un final que leer
        fin["error"] = f"{type(e).__name__}: {e}"
    fin["total_seg"] = round(time.time() - t0, 1)
    try:
        fin["pico_gib"] = round(medir()["pico_gib"], 2)
    except Exception:
        fin["pico_gib"] = None
    Path(a.fin).write_text(json.dumps(fin, default=str))
    print(json.dumps(fin, default=str), flush=True)
    sys.exit(0 if fin["ok"] else 1)


if __name__ == "__main__":
    main()
