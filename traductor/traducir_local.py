"""Traductor español → inglés sin Docker y sin internet, para JM VideoGen.

Usa el modelo OPUS-MT es→en (Helsinki-NLP, CC-BY 4.0) empaquetado por Argos Translate, con CTranslate2.
Lee el español por la entrada estándar y escribe el inglés por la salida estándar.

Instalación (dentro de la carpeta traductor/):
    python -m venv venv
    venv/bin/pip install ctranslate2 sacremoses subword-nmt          (Windows: venv\\Scripts\\pip ...)
    descargar https://argos-net.com/v1/translate-es_en-1_9.argosmodel y descomprimirlo aquí
        → queda la carpeta traductor/translate-es_en-1_9/
    crear traductor/local.json:  {"comando": ["<ruta>/venv/bin/python", "<ruta>/traducir_local.py"]}
Prueba:
    echo "Un perrito corre por el parque." | venv/bin/python traducir_local.py
"""
import logging
import re
import sys
from pathlib import Path

import ctranslate2
from sacremoses import MosesDetokenizer, MosesPunctNormalizer, MosesTokenizer
from subword_nmt.apply_bpe import BPE

ctranslate2.set_log_level(logging.ERROR)
AQUI = Path(__file__).resolve().parent
M = next((d for d in sorted(AQUI.glob("translate-es_en-*")) if (d / "model" / "model.bin").exists()), None)
if M is None:
    sys.exit("Falta el modelo: descomprime translate-es_en-1_9.argosmodel dentro de la carpeta traductor/.")

norm, tok, detok = MosesPunctNormalizer(lang="es"), MosesTokenizer(lang="es"), MosesDetokenizer(lang="en")
with open(M / "bpe.model", encoding="utf-8") as f:
    bpe = BPE(f)
tr = ctranslate2.Translator(str(M / "model"), device="cpu", compute_type="int8")

sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
texto = sys.stdin.read().strip()
frases = [f for f in re.split(r"(?<=[.!?;])\s+", texto) if f.strip()]
if not frases:
    sys.exit(0)
lotes = [bpe.segment_tokens(tok.tokenize(norm.normalize(f), escape=False)) for f in frases]
res = tr.translate_batch(lotes, beam_size=2)
print(" ".join(detok.detokenize(" ".join(r.hypotheses[0]).replace("@@ ", "").split()) for r in res))
