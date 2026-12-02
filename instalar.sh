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
PARCHE="$PWD/motores/sdcpp-segmentos-cpu.patch"   # lee el modelo de H3 por bloques también en el procesador
if [ -d sdcpp ] && ! git -C sdcpp apply --reverse --check "$PARCHE" 2>/dev/null; then
  rm -f sdcpp/build/bin/sd-cli   # compilado sin el parche: se vuelve a compilar
fi
if [ ! -x sdcpp/build/bin/sd-cli ]; then
  [ -d sdcpp ] || git clone https://github.com/leejet/stable-diffusion.cpp sdcpp
  git -C sdcpp checkout -q 0915ceb && git -C sdcpp submodule update --init --recursive
  git -C sdcpp apply --reverse --check "$PARCHE" 2>/dev/null || git -C sdcpp apply "$PARCHE"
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

if [ "${1:-}" = "h3" ]; then
  # H3 con sonido por stable-diffusion.cpp (la receta de H3 UltraLite; probada el 02-12-2026 con sd.cpp 0915ceb).
  # Unos 14 GB; si se corta, se vuelve a correr y cada archivo sigue donde quedó.
  echo "5/5 motor de calidad H3 con sonido (unos 14 GB)"
  bajar_r() { [ -s "$2" ] && { echo "  ya está: $2"; return; }; echo "  bajando $2"
              curl -fL --retry 5 --retry-delay 5 -C - -o "$2.parcial" "$1" && mv "$2.parcial" "$2"; }
  HF=https://huggingface.co; D=modelos/h3; mkdir -p "$D"
  # H3 en 2 pasos: H3 «pruned» Q3_K + adaptador pi-H3 (el estudio lo corre con motores/h3-pih3.dgl)
  bajar_r $HF/PurpleBlazey/Minimax-H3-pruned-GGUF/resolve/main/minimax_h3_fl2va_pruned-Q3_K.gguf "$D/minimax_h3_fl2va_pruned-Q3_K.gguf"
  bajar_r $HF/Lakonik/pi-H3/resolve/main/pi_h3_2step_adapter/diffusion_pytorch_model.safetensors "$D/pi_h3_2step_adapter.safetensors"
  bajar_r $HF/unsloth/Qwen3-VL-4B-Instruct-GGUF/resolve/main/Qwen3-VL-4B-Instruct-Q3_K_M.gguf "$D/qwen3vl_4b-Q3_K_M.gguf"
  bajar_r https://github.com/davrv93/h3-ultralite/releases/download/cuantizado-v1/clipproj.safetensors "$D/clipproj.safetensors"
  bajar_r $HF/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_sol_vae_int8_convrot.safetensors "$D/minimax_h3_sol_vae_int8_convrot.safetensors"
  bajar_r $HF/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_audio_vae_fp32.safetensors "$D/minimax_h3_audio_vae_fp32.safetensors"
  # Con tarjeta de video, sd.cpp corta el modelo en partes y lo lee del disco; sin ella necesita ~10 GB de RAM libres.
  if [ "$(uname)" = "Linux" ] && [ ! -x motor-gpu/sd-cli ]; then
    if command -v glslc >/dev/null && { [ -e /usr/include/vulkan/vulkan.h ] || pkg-config --exists vulkan 2>/dev/null; }; then
      echo "  compilando el motor con tarjeta de video (Vulkan)"
      cmake -S sdcpp -B sdcpp/build-vulkan -DCMAKE_BUILD_TYPE=Release -DSD_VULKAN=ON -DSD_BUILD_SHARED_LIBS=OFF
      cmake --build sdcpp/build-vulkan -j"$(python3 -c 'import os;print(max(1,(os.cpu_count() or 2)//2))')" --target sd-cli
      mkdir -p motor-gpu && cp sdcpp/build-vulkan/bin/sd-cli motor-gpu/
      if motor-gpu/sd-cli --list-devices 2>/dev/null | grep -qi vulkan; then echo "  tarjeta de video lista (Vulkan)"
      else echo "  Vulkan no ve ninguna tarjeta: revisa el controlador. Mientras tanto, H3 usará el procesador."; fi
    else
      echo "  Sin Vulkan: H3 usará el procesador (lento, ~10 GB de RAM libres). Si tienes tarjeta de video:"
      echo "    sudo apt install -y libvulkan-dev glslc   y vuelve a correr  ./instalar.sh h3"
    fi
  fi
fi

echo
echo "Listo. Arranca el estudio con:  python3 visor.py   y abre http://127.0.0.1:8794"
[ "${1:-}" = "h3" ] || echo "Para el motor de calidad H3 con sonido (unos 14 GB):  ./instalar.sh h3"
