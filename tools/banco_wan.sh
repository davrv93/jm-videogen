#!/bin/bash
# Banco de pruebas de Wan en CPU: misma escena y semilla, un cambio por corrida. No toca la cola ni la interfaz.
#   bash tools/banco_wan.sh            -> salidas/banco/<nombre>.{log,avi} y salidas/banco/resumen.tsv
cd "$(dirname "$0")/.." || exit 1
export PATH="/opt/homebrew/bin:$PATH"
B=salidas/banco; mkdir -p "$B"
P="Outdoors, in a sunny backyard garden with a green lawn and a wooden fence. Side view of a single fluffy golden retriever puppy running across the lawn from left to right, ears flopping, happy open mouth. Realistic nature documentary footage, shallow depth of field, detailed fur, camera follows the puppy."

corre() {  # nombre, fuerza del LoRA, pasos, banderas extra...
  local n=$1 f=$2 s=$3; shift 3
  [ -f "$B/$n.avi" ] && return
  /usr/bin/time -l ./sdcpp/build/bin/sd-cli -M vid_gen --backend cpu \
    --diffusion-model modelos/Wan2.1-T2V-1.3B-calibrated-Q4_K_S.gguf --tae modelos/taew2_1.safetensors \
    --t5xxl modelos/umt5-xxl-encoder-Q3_K_M.gguf --lora-model-dir loras -p "$P <lora:causvid_1_3b:$f>" \
    --cfg-scale 1.0 --sampling-method euler --flow-shift 8.0 --steps "$s" -W 320 -H 576 --video-frames 17 \
    --seed 2711 --mmap --vae-tiling --vae-tile-size 192 --temporal-tiling \
    --extra-tiling-args temporal_tile_frames=5,temporal_tile_overlap=1 -v "$@" -o "$B/$n.avi" > "$B/$n.log" 2>&1
}

echo "nucleos: rendimiento $(sysctl -n hw.perflevel0.physicalcpu), eficiencia $(sysctl -n hw.perflevel1.physicalcpu)" > "$B/maquina.txt"
corre base        1.0 4
corre hilos_p     1.0 4 -t "$(sysctl -n hw.perflevel0.physicalcpu)"
corre pasos3      1.0 3
corre lora07      0.7 4
corre lora_inmed  1.0 4 --lora-apply-mode immediately
corre flash       1.0 4 --flash-attn on

printf "prueba\ttotal_s\ttexto_s\tdifusion_s\tarmar_s\tpico_gib\tok\n" > "$B/resumen.tsv"
for f in base hilos_p pasos3 lora07 lora_inmed flash; do
  L="$B/$f.log"
  tot=$(grep -E "^ +[0-9.]+ real" "$L" | awk '{print $1}')
  tex=$(grep -oE "condition graph completed, taking [0-9]+" "$L" | awk '{printf "%.1f", $NF/1000}')
  dif=$(grep -oE "sampling completed, taking [0-9.]+" "$L" | awk '{print $NF}')
  arm=$(grep -oE "decode graph completed, taking [0-9.]+" "$L" | awk '{print $NF}')
  pic=$(grep -E "peak memory footprint" "$L" | awk '{printf "%.2f", $1/1073741824}')
  ok=no; [ -f "$B/$f.avi" ] && ok=si
  printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\n" "$f" "$tot" "$tex" "$dif" "$arm" "$pic" "$ok" >> "$B/resumen.tsv"
done
# tira comparativa: una fila por prueba, 5 cuadros
ins=(); filt=""; i=0
for f in base hilos_p pasos3 lora07 lora_inmed flash; do
  [ -f "$B/$f.avi" ] || continue
  ins+=(-i "$B/$f.avi"); filt+="[$i:v]select='not(mod(n\,4))',scale=180:-2,tile=5x1[f$i];"; i=$((i+1))
done
juntar=""; for k in $(seq 0 $((i-1))); do juntar+="[f$k]"; done
ffmpeg -v error -y "${ins[@]}" -filter_complex "${filt}${juntar}vstack=inputs=$i" -frames:v 1 "$B/tira.jpg"
cat "$B/maquina.txt" "$B/resumen.tsv"
