"""Worker aislado: recibe JSON por stdin y guarda un WAV; libera el modelo al salir."""
import json
import os
import platform
import sys
from pathlib import Path


def backend():
    return "mlx" if sys.platform == "darwin" and platform.machine().lower() in ("arm64", "aarch64") else "torch"


def modelo(tamano, motor=None):
    motor = motor or backend()
    return (("mlx-community/" if motor == "mlx" else "Qwen/")
            + f"Qwen3-TTS-12Hz-{tamano}-CustomVoice" + ("-bf16" if motor == "mlx" else ""))


def generar(d):
    import numpy as np
    import soundfile as sf

    motor = backend()
    ruta = Path(__file__).parent / "modelos" / (motor + "-" + d["tamano"])
    if not (ruta / "config.json").exists():
        raise RuntimeError("Falta el modelo. Ejecuta voz/instalar.py con el tamaño elegido.")
    # No se descarga nada al generar. La instalación baja también el tokenizador.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    if motor == "mlx":
        import mlx.core as mx
        from mlx_audio.tts.utils import load_model
        m = load_model(str(ruta))
        partes, sr = [], None
        for r in m.generate_custom_voice(text=d["texto"], speaker=d["voz"], language="Spanish",
                                         instruct=d.get("estilo", ""), max_tokens=4096):
            partes.append(np.asarray(r.audio.astype(mx.float32)))
            sr = r.sample_rate
        if not partes:
            raise RuntimeError("Qwen no devolvió audio.")
        audio = np.concatenate(partes)
    else:
        import torch
        from qwen_tts import Qwen3TTSModel
        cuda = torch.cuda.is_available()
        dtype = (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16) if cuda else torch.float32
        m = Qwen3TTSModel.from_pretrained(str(ruta), device_map="cuda:0" if cuda else "cpu",
                                         dtype=dtype, attn_implementation="eager")
        wavs, sr = m.generate_custom_voice(text=d["texto"], language="Spanish", speaker=d["voz"],
                                           instruct=d.get("estilo", ""), max_new_tokens=4096)
        audio = np.asarray(wavs[0], dtype=np.float32)
    if not audio.size or not np.isfinite(audio).all():
        raise RuntimeError("El audio generado está vacío o contiene valores inválidos.")
    sf.write(d["salida"], audio, sr, subtype="PCM_16")


if __name__ == "__main__":
    try:
        generar(json.load(sys.stdin))
    except Exception as e:
        print(f"No se pudo generar la voz: {e}", file=sys.stderr)
        sys.exit(1)
