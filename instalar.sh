#!/usr/bin/env bash
# Instala JM VideoGen: compila stable-diffusion.cpp, descarga los modelos y prepara el traductor y Foto viva.
# Requisitos: git, cmake, un compilador de C++, ffmpeg, Docker (para el traductor) y unos 5 GB libres.
#   ./instalar.sh
set -euo pipefail
cd "$(dirname "$0")"
falta() { command -v "$1" >/dev/null || { echo "Falta $1. Instálalo y vuelve a correr este script."; exit 1; }; }
for p in git cmake ffmpeg curl python3; do falta "$p"; done
bajar() { [ -s "$2" ] && { echo "  ya está: $2"; return; }; echo "  bajando $2"; curl -fL --retry 3 -o "$2.parcial" "$1" && mv "$2.parcial" "$2"; }

echo "1/4 stable-diffusion.cpp (el motor rápido, solo procesador)"
if [ ! -x sdcpp/build/bin/sd-cli ]; then
  [ -d sdcpp ] || git clone https://github.com/leejet/stable-diffusion.cpp sdcpp
  git -C sdcpp checkout -q 0915ceb && git -C sdcpp submodule update --init --recursive
  cmake -S sdcpp -B sdcpp/build -DCMAKE_BUILD_TYPE=Release -DSD_BUILD_SHARED_LIBS=OFF
  cmake --build sdcpp/build -j"$(python3 -c 'import os;print(max(1,(os.cpu_count() or 2)//2))')" --target sd-cli
fi

echo "2/4 modelos de Wan 2.1 1.3B (unos 4 GB)"
mkdir -p modelos loras
bajar https://huggingface.co/off-grid-ai/Wan2.1-T2V-1.3B-GGUF/resolve/main/Wan2.1-T2V-1.3B-calibrated-Q4_K_S.gguf modelos/Wan2.1-T2V-1.3B-calibrated-Q4_K_S.gguf
bajar https://huggingface.co/city96/umt5-xxl-encoder-gguf/resolve/main/umt5-xxl-encoder-Q3_K_M.gguf modelos/umt5-xxl-encoder-Q3_K_M.gguf
bajar https://github.com/madebyollin/taehv/raw/refs/heads/main/safetensors/taew2_1.safetensors modelos/taew2_1.safetensors
bajar https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/Wan21_CausVid_bidirect2_T2V_1_3B_lora_rank32.safetensors loras/causvid_1_3b.safetensors

echo "3/4 Foto viva (modelo de profundidad y motor ONNX para el navegador)"
mkdir -p foto-viva/modelo foto-viva/ort
bajar https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_quantized.onnx foto-viva/modelo/profundidad.onnx
for f in ort.wasm.min.js ort-wasm-simd-threaded.wasm ort-wasm-simd-threaded.mjs; do
  bajar "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.20.1/dist/$f" "foto-viva/ort/$f"; done

echo "4/4 traductor español → inglés (Apertium, sin IA ni internet)"
if command -v docker >/dev/null && docker info >/dev/null 2>&1; then docker build -q -t apertium-es-en traductor >/dev/null && echo "  imagen apertium-es-en lista"
else echo "  Docker no está abierto: el traductor queda pendiente (docker build -t apertium-es-en traductor)."; fi

echo
echo "Listo. Arranca el estudio con:  python3 visor.py   y abre http://127.0.0.1:8794"
