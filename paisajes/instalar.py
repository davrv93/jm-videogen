"""python paisajes/instalar.py — entorno y pesos del motor Paisajes (~1,9 GB: torch CPU + 1,7 GB de modelos).

Funciona en Windows 10+, Mac y Linux con Python 3.10–3.13 de 64 bits. Todo queda dentro de paisajes/.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
HF = "https://huggingface.co"
ARCHIVOS = [  # (url, destino) — MiniDance Apache-2.0, TAEW2.2 MIT, Qwen3-0.6B Apache-2.0
    (f"{HF}/JuniverseLi/MiniDance/resolve/main/minidance-base-sft.safetensors", "minidance-base-sft.safetensors"),
    ("https://github.com/madebyollin/taehv/raw/011dfc2112197741c540e0bdd5b7b67bcc930771/taew2_2.pth", "taew2_2.pth"),
] + [(f"{HF}/Qwen/Qwen3-0.6B/resolve/main/{f}", f"qwen3/{f}") for f in
     ("config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "vocab.json", "merges.txt")]


def python_valido() -> list[str]:
    candidatos = [[sys.executable]] + [[p] for n in ("python3.12", "python3.11", "python3.13", "python3.10", "python3")
                                       if (p := shutil.which(n))]
    if os.name == "nt" and shutil.which("py"):
        candidatos += [["py", "-3.12"], ["py", "-3.11"], ["py", "-3.13"], ["py", "-3.10"]]
    for cmd in candidatos:
        r = subprocess.run(cmd + ["-c", "import sys,struct; sys.exit(not ((3,10)<=sys.version_info[:2]<=(3,13) "
                                  "and struct.calcsize('P')==8))"], capture_output=True)
        if r.returncode == 0:
            return cmd
    raise RuntimeError("Instala Python 3.10–3.13 de 64 bits (con venv y pip) y vuelve a intentar.")


def bajar(url: str, f: Path):
    import urllib.request
    if f.exists() and f.stat().st_size > 0:
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".parte")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as o:
        shutil.copyfileobj(r, o, 1 << 20)
    tmp.replace(f)
    print("listo:", f.relative_to(AQUI), flush=True)


def main():
    if sys.platform == "win32" and sys.getwindowsversion().major < 10:
        raise SystemExit("El motor Paisajes requiere Windows 10 o posterior.")
    py = AQUI / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not py.exists():
        subprocess.run(python_valido() + ["-m", "venv", str(AQUI / ".venv")], check=True)
    pip = [str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q"]
    # en Windows y Linux el torch por defecto trae CUDA (2–3 GB); el de CPU pesa ~200 MB y es el que usa el motor
    subprocess.run(pip + ["torch"] + ([] if sys.platform == "darwin" else
                                      ["--index-url", "https://download.pytorch.org/whl/cpu"]), check=True)
    subprocess.run(pip + ["transformers>=4.56", "safetensors", "numpy", "tqdm"], check=True)
    for url, dst in ARCHIVOS:
        bajar(url, AQUI / "pesos" / dst)
    subprocess.run([str(py), "-c", "import torch, transformers, safetensors"], check=True)
    print("Paisajes instalado.", flush=True)


if __name__ == "__main__":
    main()
