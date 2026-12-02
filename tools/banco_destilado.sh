#!/bin/bash
# Compara el motor actual (Wan 1.3B Q4_K_S + LoRA CausVid) con Wan 1.3B destilado de fábrica (Q3_K_M), mismo texto
# y misma semilla. Una prueba a la vez. Resultados en salidas/banco_destilado/ (videos, logs y resumen.tsv).
set -u
R="$(cd "$(dirname "$0")/.." && pwd)"
B="$R/sdcpp/build/bin/sd-cli"
O="$R/salidas/banco_destilado"; mkdir -p "$O"
P="A golden retriever puppy runs across a green garden lawn toward the camera, a wooden fence in the background, sunny afternoon, realistic video."
S=2711; W=320; H=576
comun=(-M vid_gen --backend cpu --tae "$R/modelos/taew2_1.safetensors" --t5xxl "$R/modelos/umt5-xxl-encoder-Q3_K_M.gguf"
       --cfg-scale 1.0 --sampling-method euler -W $W -H $H --seed $S --mmap --vae-tiling --vae-tile-size 192 --temporal-tiling -v)
correr () {  # nombre cuadros [args...]
  local n=$1 f=$2; shift 2
  local t=$(( (f - 1) / 4 + 1 ))
  /usr/bin/time -l "$B" "${comun[@]}" --video-frames $f --extra-tiling-args "temporal_tile_frames=$t,temporal_tile_overlap=1" \
    "$@" -o "$O/$n.avi" > "$O/$n.log" 2>&1
  local seg=$(grep -E "^ *[0-9.]+ real" "$O/$n.log" | awk '{print $1}')
  local pico=$(grep "peak memory footprint" "$O/$n.log" | awk '{printf "%.2f", $1/1073741824}')
  local rss=$(grep "maximum resident set size" "$O/$n.log" | awk '{printf "%.2f", $1/1073741824}')
  printf "%s\t%s\t%s\t%s\n" "$n" "$seg" "$pico" "$rss" >> "$O/resumen.tsv"
}
printf "prueba\tsegundos\tpico_GiB\trss_GiB\n" > "$O/resumen.tsv"
correr A_actual_4p 33 --diffusion-model "$R/modelos/Wan2.1-T2V-1.3B-calibrated-Q4_K_S.gguf" \
  --lora-model-dir "$R/loras" -p "$P <lora:causvid_1_3b:1.0>" --flow-shift 8.0 --steps 4
correr B_destilado_4p 33 --diffusion-model "$R/modelos/destilado/wan2.1-t2v-1.3b-4step-distill-Q3_K_M.gguf" \
  -p "$P" --flow-shift 7.0 --steps 4
correr C_destilado_3p 33 --diffusion-model "$R/modelos/destilado/wan2.1-t2v-1.3b-4step-distill-Q3_K_M.gguf" \
  -p "$P" --flow-shift 7.0 --steps 3
correr D_destilado_3p_17c 17 --diffusion-model "$R/modelos/destilado/wan2.1-t2v-1.3b-4step-distill-Q3_K_M.gguf" \
  -p "$P" --flow-shift 7.0 --steps 3
# D tiene la mitad de cuadros: se rellena por interpolación para que dure lo mismo que los demás (2 s)
/opt/homebrew/bin/ffmpeg -v error -y -i "$O/D_destilado_3p_17c.avi" -vf "setpts=2*PTS,minterpolate=fps=16:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1" \
  -c:v libx264 -crf 16 -pix_fmt yuv420p "$O/D_interpolado.mp4"
for f in A_actual_4p B_destilado_4p C_destilado_3p; do
  /opt/homebrew/bin/ffmpeg -v error -y -i "$O/$f.avi" -c:v libx264 -crf 16 -pix_fmt yuv420p "$O/$f.mp4"; done
echo listo >> "$O/resumen.tsv"
