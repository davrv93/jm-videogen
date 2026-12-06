"""Motor «Paisajes»: MiniDance (120M, Apache-2.0) en procesador, 768 × 768 a 24 cps. Solo paisajes y naturaleza.

    paisajes/.venv/bin/python paisajes/motor.py --salida x.mp4 --progreso x.prog.json --fin x.fin.json --prompt "..."

Cadena (medida el 05-12-2026 en una Mac M4 Pro, ~17 s y < 1,3 GiB por proceso):
  1. texto: Qwen3-0.6B en un proceso aparte, así no se suma a la memoria del generador.
  2. difusión: compone a 256 (su tamaño de entrenamiento), 20 pasos; decodifica con TAEW2.2, agranda a 384 en
     píxeles, vuelve a codificar y refina la mitad final del ruido («hires fix»). 512 se rompe.
  3. 12 → 24 cps con minterpolate de ffmpeg, antes de agrandar.
  4. × 2 con Real-ESRGAN realesr-animevideov3 si está (herramientas/realesrgan); si no, lanczos + realce leve.
Escribe el avance en --progreso y el resultado en --fin con el mismo formato que H3 (visor.py los lee igual).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
PESOS = AQUI / "pesos"
ES_WIN = sys.platform.startswith("win")
VACIAS = set("""a an the of on in at to and with by from into onto over under its it is are as for near through across
along while very slowly gently softly small large big tall wide long short""".split())
LADO0, LADO, FUERZA, CFG, SHIFT = 256, 384, 0.5, 5.0, 3.0


def revisar(prompt: str) -> str:
    """Aviso si el prompt pide algo que MiniDance no aprendió (vocabulario.json: en cuántas de sus leyendas de
    entrenamiento aparece cada palabra; menos de 20 = no lo sabe dibujar). Cadena vacía = todo bien."""
    v = json.loads((AQUI / "vocabulario.json").read_text())["df"]
    raras = [w for w in re.findall(r"[a-z]+", prompt.lower())
             if len(w) > 2 and w not in VACIAS and w not in v and w.rstrip("s") not in v]
    return "" if not raras else (f"Paisajes no sabe dibujar: {', '.join(dict.fromkeys(raras))}. Solo hace paisajes y "
                                 "naturaleza; para animales, personas u objetos usa Rápido o Calidad.")


def listo() -> bool:
    return all((PESOS / f).exists() for f in ("minidance-base-sft.safetensors", "taew2_2.pth", "qwen3/model.safetensors"))


def esrgan() -> Path | None:
    d = RAIZ / "herramientas" / "realesrgan"
    b = d / ("realesrgan-ncnn-vulkan.exe" if ES_WIN else "realesrgan-ncnn-vulkan")
    return b if b.exists() and (d / "models" / "realesr-animevideov3-x2.param").exists() else None


def escribir(f: str, d: dict):
    if f:
        Path(f + ".tmp").write_text(json.dumps(d))
        os.replace(f + ".tmp", f)


def pico_gib() -> float | None:
    try:
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(r / 2**30 if sys.platform == "darwin" else r / 2**20, 2)
    except ImportError:   # Windows
        return None


# ------------------------------------------------------------------ etapas (cada una en su proceso)

def etapa_texto(a):
    import torch
    from transformers import AutoModel, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(str(PESOS / "qwen3"))
    m = AutoModel.from_pretrained(str(PESOS / "qwen3"), dtype=torch.bfloat16).eval()
    with torch.no_grad():
        out = []
        for t in (a.prompt, ""):
            x = tok([t + tok.eos_token], padding="longest", truncation=True, max_length=128, pad_to_multiple_of=32,
                    return_tensors="pt")
            out += [m(**x).last_hidden_state.float(), x.attention_mask.bool()]
    torch.save(out, Path(a.tmp) / "texto.pt")
    print(json.dumps({"pico_gib": pico_gib()}))


def etapa_difusion(a):
    import torch
    import torch.nn.functional as F
    sys.path.insert(0, str(AQUI))
    from dit import load_dit
    from taehv import TAEHV

    tmp = Path(a.tmp)
    y, m, y0, m0 = torch.load(tmp / "texto.pt")
    L = max(y.shape[1], y0.shape[1])
    y, m = F.pad(y, (0, 0, 0, L - y.shape[1])), F.pad(m, (0, L - m.shape[1]))
    y0, m0 = F.pad(y0, (0, 0, 0, L - y0.shape[1])), F.pad(m0, (0, L - m0.shape[1]))
    shift_t = lambda t: SHIFT * t / (1 + (SHIFT - 1) * t)
    ts1 = shift_t(torch.linspace(1, 0, a.pasos + 1))
    ts2 = torch.cat([torch.tensor([FUERZA]), ts1[ts1 < FUERZA]])
    total, hecho, t0 = len(ts1) + len(ts2) - 2, [0], time.time()

    @torch.no_grad()
    def muestrear(x, ts):   # Euler con guía; condicional e incondicional por separado (mitad de memoria)
        for i in range(len(ts) - 1):
            t = ts[i].expand(1)
            vc, vu = model(x, t, y, m).float(), model(x, t, y0, m0).float()
            x = x + (ts[i + 1] - ts[i]) * (vu + CFG * (vc - vu))
            hecho[0] += 1
            escribir(a.progreso, {"phase": "denoise", "step": hecho[0], "steps": total,
                                  "step_s": round((time.time() - t0) / hecho[0], 2)})
        return x

    model = load_dit(str(PESOS / "minidance-base-sft.safetensors"), "cpu")
    g = torch.Generator().manual_seed(a.semilla)
    z = muestrear(torch.randn((1, model.cfg.in_channels, a.latentes, LADO0 // 16, LADO0 // 16), generator=g), ts1)
    tae = TAEHV(str(PESOS / "taew2_2.pth")).eval()
    with torch.no_grad():   # hires fix en píxeles: agrandar el latente directo deja el follaje rayado
        px = tae.decode_video(z.permute(0, 2, 1, 3, 4), parallel=False, show_progress_bar=False)
        T = px.shape[1]
        px = F.interpolate(px.reshape(T, 3, LADO0, LADO0), size=(LADO, LADO), mode="bicubic",
                           align_corners=False).clamp(0, 1).reshape(1, T, 3, LADO, LADO)
        zu = tae.encode_video(px, parallel=False, show_progress_bar=False).permute(0, 2, 1, 3, 4)
    n2 = torch.randn(zu.shape, generator=torch.Generator().manual_seed(a.semilla + 1))
    z = muestrear((1 - FUERZA) * zu + FUERZA * n2, ts2)
    del model
    escribir(a.progreso, {"phase": "decode_video", "step": total, "steps": total})
    with torch.no_grad():
        v = tae.decode_video(z.permute(0, 2, 1, 3, 4), parallel=False, show_progress_bar=False)[0]
    v = (v.permute(0, 2, 3, 1).clamp(0, 1) * 255).byte().numpy()
    (tmp / "in").mkdir()
    # 12 → 24 cps antes de agrandar (si se agranda primero, el cuadro inventado sale blando)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{LADO}x{LADO}",
                    "-r", "12", "-i", "-", "-vf", "minterpolate=fps=24:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1",
                    str(tmp / "in" / "%04d.png")], input=v.tobytes(), check=True)
    print(json.dumps({"pico_gib": pico_gib(), "cuadros": int(v.shape[0])}))


# ------------------------------------------------------------------ orquestador (sin torch: casi no ocupa memoria)

HIJO = None


def detener(*_):
    """«Detener» del estudio manda SIGTERM a este proceso: que no quede la etapa en curso trabajando sola."""
    if HIJO and HIJO.poll() is None:
        HIJO.kill()
    raise SystemExit(1)


def generar(a):
    import signal
    signal.signal(signal.SIGTERM, detener)
    t0, fases, tmp = time.time(), {}, Path(tempfile.mkdtemp(prefix="paisajes_"))
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    yo = [sys.executable, str(Path(__file__).resolve()), "--tmp", str(tmp), "--salida", a.salida]
    picos = []
    try:
        def etapa(nombre, *extra):
            global HIJO
            HIJO = subprocess.Popen([*yo, "--etapa", nombre, *extra, "--prompt", a.prompt], stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, env=env, encoding="utf-8", errors="replace")
            out, err = HIJO.communicate()
            if HIJO.returncode:
                raise RuntimeError(err.strip().splitlines()[-1] if err.strip() else f"falló {nombre}")
            picos.append(json.loads(out.strip().splitlines()[-1]).get("pico_gib"))
        escribir(a.progreso, {"phase": "text"})
        etapa("texto")
        fases["text_s"] = time.time() - t0
        t1 = time.time()
        etapa("difusion", "--progreso", a.progreso, "--pasos", str(a.pasos), "--latentes", str(a.latentes),
              "--semilla", str(a.semilla))
        fases["denoise_s"] = time.time() - t1
        t2 = time.time()
        (tmp / "out").mkdir()
        b, ok = esrgan(), False
        if b:
            r = subprocess.run([str(b), "-i", str(tmp / "in"), "-o", str(tmp / "out"), "-n", "realesr-animevideov3",
                                "-s", "2", "-m", str(b.parent / "models")], capture_output=True, cwd=b.parent)
            ok = r.returncode == 0 and len(list((tmp / "out").glob("*.png"))) == len(list((tmp / "in").glob("*.png")))
        entrada, vf = (tmp / "out", "null") if ok else (tmp / "in", "scale=768:768:flags=lanczos,unsharp=5:5:0.5")
        escribir(a.progreso, {"phase": "mux"})
        Path(a.salida).parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "24", "-i", str(entrada / "%04d.png"), "-vf", vf,
                        "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart", a.salida],
                       check=True)
        fases["decode_video_s"] = time.time() - t2
        escribir(a.fin, {"ok": True, "fases": fases, "total_seg": round(time.time() - t0, 1),
                         "pico_gib": max([p for p in picos if p] or [0]) or None,
                         "agrandador": "realesr-animevideov3 x2" if ok else "lanczos"})
    except Exception as e:
        escribir(a.fin, {"ok": False, "error": str(e)[-300:], "fases": fases, "total_seg": round(time.time() - t0, 1)})
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", required=True)
    ap.add_argument("--progreso", default="")
    ap.add_argument("--fin", default="")
    ap.add_argument("--semilla", type=int, default=0)
    ap.add_argument("--pasos", type=int, default=20, help="12 se rompe (sale azul); 20 ≈ 30")
    ap.add_argument("--latentes", type=int, default=9, help="9 = 33 cuadros (63 a 24 cps); 13 = 49 (97)")
    ap.add_argument("--etapa", default="", choices=["", "texto", "difusion"])
    ap.add_argument("--tmp", default="")
    ap.add_argument("--prompt", required=True)   # al final: así «ps» deja leer los demás argumentos
    a = ap.parse_args()
    {"texto": etapa_texto, "difusion": etapa_difusion}.get(a.etapa, generar)(a)


if __name__ == "__main__":
    main()
