"""python voz/instalar.py [--tamano 0.6B|1.7B] [--cpu]. Python 3.11–3.13."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from generar import backend, modelo


def instalar(tamano, cpu=False):
    if sys.platform == "win32" and sys.getwindowsversion().major < 10:
        raise RuntimeError("La generación de voz requiere Windows 10 o posterior.")
    aqui = Path(__file__).resolve().parent
    entorno = aqui / ".venv"
    motor = backend()
    candidatos = [[sys.executable]] + [[p] for n in ("python3.12", "python3.13", "python3.11") if (p := shutil.which(n))]
    if os.name == "nt" and shutil.which("py"):
        candidatos += [["py", "-3.12"], ["py", "-3.13"], ["py", "-3.11"]]
    for cmd in candidatos:
        r = subprocess.run(cmd + ["-c", "import sys,struct; sys.exit(not ((3,11)<=sys.version_info[:2]<=(3,13) and struct.calcsize('P')==8))"], capture_output=True)
        if r.returncode == 0:
            subprocess.run(cmd + ["-m", "venv", str(entorno)], check=True)
            break
    else:
        raise RuntimeError("Instala Python 3.11, 3.12 o 3.13 de 64 bits (con venv y pip) y vuelve a intentar.")
    py = entorno / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    def ejecutar(*args):
        subprocess.run([str(py), *args], check=True)
    ejecutar("-m", "pip", "install", "--upgrade", "pip")
    if motor == "mlx":
        ejecutar("-m", "pip", "install", "mlx-audio==0.6.9", "soundfile", "huggingface_hub")
    else:
        # CUDA se puede instalar previamente siguiendo pytorch.org; --cpu reduce la descarga.
        paquetes = ["-m", "pip", "install", "torch", "torchaudio"]
        if cpu:
            paquetes += ["--index-url", "https://download.pytorch.org/whl/cpu"]
        ejecutar(*paquetes)
        ejecutar("-m", "pip", "install", "qwen-tts==0.1.1", "soundfile", "huggingface_hub")
    destino = aqui / "modelos" / (motor + "-" + tamano)
    # La instrucción de descarga corre en el entorno nuevo, no en el Python del estudio.
    codigo = "from huggingface_hub import snapshot_download; import sys; snapshot_download(sys.argv[1], local_dir=sys.argv[2])"
    ejecutar("-c", codigo, modelo(tamano, motor), str(destino))
    if motor == "torch":
        # Qwen carga este tokenizador por su id, por eso también debe quedar en la caché.
        ejecutar("-c", "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen3-TTS-Tokenizer-12Hz')")
    ejecutar("-c", "import soundfile; " + ("import mlx_audio" if motor == "mlx" else "import qwen_tts"))
    listo = aqui / "instalado.json"
    anterior = json.loads(listo.read_text()) if listo.exists() else {}
    tamanos = sorted(set(anterior.get("tamanos", []) + [tamano]))
    temporal = listo.with_suffix(".tmp")
    temporal.write_text(json.dumps({"backend": motor, "tamanos": tamanos}), encoding="utf-8")
    temporal.replace(listo)
    print("Voz instalada. Abre JM VideoGen → Voz en español.", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tamano", choices=["0.6B", "1.7B"], default="1.7B")
    p.add_argument("--cpu", action="store_true")
    args = p.parse_args()
    try:
        instalar(args.tamano, args.cpu)
    except (RuntimeError, subprocess.CalledProcessError) as e:
        p.exit(1, f"No se pudo instalar la voz: {e}\n")
