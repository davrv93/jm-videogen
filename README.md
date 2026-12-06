# JM VideoGen

Estudio local para hacer videos cortos con IA en tu propia computadora, sin nube ni suscripciones. Escribes la escena en
español (o subes una foto), el estudio la traduce sin IA, la pone en una cola y te muestra el avance paso a paso.

## Qué trae

- **Dos motores de video**
  - **Rápido:** Wan 2.1 T2V 1.3B con [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp), solo
    con el procesador. LoRA CausVid de 4 pasos y decodificador TAEHV. Unos 2 GB de memoria, sin sonido.
  - **Calidad (opcional):** MiniMax H3, con sonido y con foto de inicio. En **Windows** lo instala el instalador
    (stable-diffusion.cpp con la cuantización de JMD Learning); en Mac se usa H3 UltraLite (MLX). Ver «Motor de
    calidad» más abajo.
- **Tres modos:** Exprés (escribe y listo), Paso a paso (eliges motor, texto, inglés, formato y variante) y
  **Escenas**: escribes una historia en partes y cada escena empieza en el último cuadro de la anterior.
- **Modo liviano · PC de 4 GB:** genera la mitad de los cuadros y rellena el resto por interpolación. En una Mac M4
  Pro, 2 s a 320×576 pasaron de 3 min 31 s y 2,3 GB a 1 min 47 s y 1,3 GB.
- **Línea de tiempo:** junta escenas, las reordenas arrastrando, «Sigue» genera la continuación desde el último
  cuadro, y se exporta un solo MP4 con corte o fundido.
- **Foto viva** (`/foto-viva/`): para PCs básicas. No genera video: calcula la profundidad de tu foto
  (Depth Anything V2 Small, 27 MB, en el navegador) y mueve la cámara en 2.5D con efectos (brillitos, hojas, confeti,
  nieve, lluvia, luz). Un video de 4 s sale en segundos, incluso con el procesador frenado 6 veces.
- **Traductor sin IA:** Apertium (español → inglés por reglas) dentro de Docker y sin red, más un glosario propio.
- **Interfaz:** HTML, CSS y JavaScript puros con GSAP, sonidos de arpa hechos en el navegador (sin archivos), modo
  claro y oscuro, y portadas para que la lista de videos no se trabe al hacer scroll.

## Instalar (Windows y Mac, con doble clic)

1. Descarga el proyecto: botón verde **Code → Download ZIP** en GitHub, y descomprímelo donde quieras guardar el
   estudio (necesita unos 5 GB libres).
2. Abre el instalador:
   - **Windows:** doble clic en `Instalar JM VideoGen.bat`. Si tu PC no tiene Python, baja uno portátil (11 MB)
     dentro de la carpeta; no instala nada en el sistema ni pide permisos de administrador.
   - **Mac (chip Apple):** doble clic en `Instalar JM VideoGen.command`. La primera vez macOS puede bloquearlo:
     clic derecho → **Abrir**. Si falta Python, macOS ofrece instalar sus herramientas.
3. Se abre una página en tu navegador que:
   - **escanea tu equipo** (sistema, procesador, núcleos, memoria, disco, tarjeta gráfica, AVX2, Docker y ffmpeg);
   - te dice **qué modos podrás usar** y cuánto tardaría cada uno (estimación);
   - marca **qué instalar** y muestra el **progreso** de cada descarga (si se corta, al reintentar sigue donde quedó):
     el motor (stable-diffusion.cpp ya compilado), ffmpeg, los modelos de Wan (unos 4 GB), Foto viva y el traductor.
4. Al terminar, **Abrir JM VideoGen**. Después lo abres con `JM VideoGen` (.bat en Windows, .command en Mac) dentro
   de la carpeta del estudio.

Notas:
- El traductor español → inglés necesita **Docker Desktop** abierto. Sin él, escribe la escena en inglés en
  «Paso a paso».
- En Windows, el motor es stable-diffusion.cpp `0915ceb` con el parche de lectura por bloques, compilado por GitHub
  Actions (`.github/workflows/motor-windows.yml`) y publicado en el release `motor-0915ceb-jm1`. Trae el runtime de
  Visual C++ dentro: no hace falta instalar el *Visual C++ Redistributable*. En Mac se usa un binario compilado para
  chip Apple y macOS 13.3 o más nuevo, publicado en las *Releases* de este repositorio.
- **Versiones de Windows** (solo de 64 bits):

  | | Windows 10 y 11 | Windows 8.1 | Windows 7 y 8 |
  |---|---|---|---|
  | Foto viva | sí | sí | sí |
  | Motor rápido (Wan) | sí | sí | sí, con un motor aparte (un solo .exe, solo AVX) |
  | H3 con sonido | sí | sí | no |
  | Python portátil | 3.12 | 3.12 | 3.8 (el último que corre ahí) |
  | ffmpeg | el actual | el actual | 4.4.1 |

  En Windows 7 y 8 el instalador abre Chrome, Edge o Firefox si los encuentra, porque la interfaz no funciona en
  Internet Explorer; el último Chrome para esas versiones es el 109, y la interfaz funciona en él. Si Python no
  arranca en Windows 7, falta la actualización KB2533623 de Microsoft. Si la descarga de Python falla (Windows 7 sin
  TLS 1.2), el instalador dice qué archivo bajar con el navegador y dónde dejarlo.
- Mac con procesador Intel y Linux: usa la instalación manual de abajo.

### Instalación manual (Mac, Linux)

Necesitas git, cmake, un compilador de C++, ffmpeg, Python 3 y Docker.

```bash
git clone https://github.com/davrv93/jm-videogen.git
cd jm-videogen
./instalar.sh          # compila stable-diffusion.cpp y descarga unos 4 GB de modelos
./instalar.sh h3       # opcional: H3 con sonido (14 GB) y, en Linux con Vulkan, el motor con tarjeta de video
python3 visor.py       # abre http://127.0.0.1:8794
```

En Linux, para usar la tarjeta de video con H3 instala antes `libvulkan-dev` y `glslc` (Ubuntu/Debian) y el
controlador de tu tarjeta; `./instalar.sh h3` compila el motor con Vulkan en `motor-gpu/`.

### Traductor sin Docker

Si no tienes Docker Desktop, puedes usar `traductor/traducir_local.py`. Usa el modelo OPUS-MT español → inglés
(CC-BY 4.0) con CTranslate2: ocupa unos 300 MB, corre sin internet y traduce una frase en menos de un segundo.

1. Dentro de `traductor/`, crea un entorno e instala lo que necesita: `python -m venv venv` y luego
   `venv/bin/pip install ctranslate2 sacremoses subword-nmt` (en Windows, `venv\Scripts\pip`).
2. Descarga `https://argos-net.com/v1/translate-es_en-1_9.argosmodel` (es un ZIP) y descomprímelo dentro de
   `traductor/`. Debe quedar la carpeta `traductor/translate-es_en-1_9/`.
3. Crea `traductor/local.json` con rutas completas:
   `{"comando": ["/ruta/traductor/venv/bin/python", "/ruta/traductor/traducir_local.py"]}`.
4. Reinicia JM VideoGen. Si existe `local.json`, el estudio usa este traductor en lugar de Docker.

## Motor de calidad (H3, opcional)

### Windows

El instalador lo ofrece como «Motor de calidad H3 con sonido» (unos 14,4 GB) junto con el «Motor con tarjeta de video»
(stable-diffusion.cpp `win-vulkan-x64`, sirve para NVIDIA, AMD e Intel). Usa la receta de H3 UltraLite en formatos
que lee stable-diffusion.cpp:

| Pieza | Archivo | Tamaño |
|---|---|---|
| Modelo de difusión | `minimax_h3_fl2va_pruned-Q3_K.gguf` (PurpleBlazey) | 8,7 GB |
| Adaptador de 2 pasos | `pi_h3_2step_adapter.safetensors` ([pi-H3](https://huggingface.co/Lakonik/pi-H3), Stanford y Luma AI) | 0,5 GB |
| Lector de texto | Qwen3-VL-4B-Instruct `Q3_K_M` (unsloth), en lugar del lector de 32B | 2,1 GB |
| Proyección del lector | `clipproj.safetensors` (ClipProj v3 MLP, del release `cuantizado-v1` de h3-ultralite) | 0,5 GB |
| Decodificador de video | Sol-H3-VAE int8 (Comfy-Org) | 2,0 GB |
| Decodificador de audio | `minimax_h3_audio_vae_fp32` (Comfy-Org) | 0,6 GB |

Quedan en `modelos/h3/`. Qué esperar:

- **Con tarjeta de video**, stable-diffusion.cpp corta el modelo en partes y lo va leyendo del disco: no necesita
  tenerlo entero en memoria.
- **Solo con el procesador**, el motor compilado con `instalar.sh` (Linux y Mac) lleva el parche
  `motores/sdcpp-segmentos-cpu.patch`: lee el modelo del disco por bloques y genera con **unos 3 GB de RAM** (prueba:
  1 s a 192×352 con un tope de 2,5 GB, 75 s por paso en un procesador de 12 núcleos). Conviene un disco SSD/NVMe.
  El `sd-cli.exe` oficial de Windows todavía no lo trae: ahí necesita unos 10 GB libres (16 GB de RAM con Chrome y
  Docker cerrados). El estudio genera a la mitad del tamaño y lo agranda al armar el MP4.

### Mac

Usa [H3 UltraLite](https://github.com/davrv93/h3-ultralite) (MLX, aprovecha la GPU de la Mac). Indica dónde está su
proyecto con la variable `JMVG_H3` (por defecto `~/Downloads/h3-reto-4gb`). Con `JMVG_H3_SD=1` y las piezas de arriba
en `modelos/h3/`, el estudio usa el camino de Windows también en la Mac.

Sin H3, el estudio funciona con el motor rápido, el modo liviano y Foto viva.

## Video final: HD, Full HD o 4K con logo y «Generado con IA»

En cada video listo: **Exportar → Video final**. Eliges el tamaño (HD 720 × 1280, Full HD 1080 × 1920 o 4K
2160 × 3840; en horizontal, al revés), el logo (JMD Learning, el tuyo o ninguno, arriba a la izquierda o a la
derecha) y el texto de la etiqueta de abajo. El sonido se conserva. Funciona igual en Windows, Mac y Linux: el
navegador dibuja la capa del logo y la etiqueta, y ffmpeg agranda el video y la pone encima.

**Para que se vea nítido en Full HD o 4K, genera el video en tamaño Máxima (768 × 1344).** Agrandar uno de
512 × 896 no recupera el detalle que H3 no generó: el pelaje, los bigotes y los ojos se ven blandos. Medido el
05-12-2026 con el mismo prompt y 4 pasos en una Mac M4 Pro:

| Generado en | 2,3 s de video tardan | Pico de memoria | En Full HD |
|---|---|---|---|
| 512 × 896 (Grande) | 9 min 39 s | 4,2 GiB | blando |
| 768 × 1344 (Máxima) | 23 min 31 s | 5,6 GiB | nítido |

- El tamaño Máxima aparece solo en una Mac con chip Apple (H3 UltraLite) o con tarjeta de video (Vulkan). Solo con
  procesador, H3 genera a la mitad del tamaño y Máxima tardaría horas sin verse mejor.
- **4K** usa Real-ESRGAN (`realesrgan-x4plus`) cuadro por cuadro si está instalado («Agrandador 4K» en el
  instalador; necesita Vulkan). Si no está o no puede correr, se agranda con el método simple y el estudio lo avisa.
  Real-ESRGAN afila los bordes pero alisa texturas finas: no sustituye a generar en Máxima.

## Motor Paisajes (MiniDance, opcional)

Un tercer motor para PCs básicas: **solo paisajes y naturaleza** (mar, bosques, montañas, cascadas, cielos), sin
animales, personas ni vehículos, porque MiniDance no entrenó con ellos. Si el texto los pide, el estudio lo avisa
antes de ponerlo en la cola. Sale cuadrado, de 768 × 768 a 24 cuadros por segundo, sin sonido, de 2 o 4 s.

Medido el 05-12-2026 en una Mac M4 Pro, solo con procesador:

| Duración | Tarda | Pico de memoria |
|---|---|---|
| 2 s (63 cuadros) | 19 s | 1,28 GiB |
| 4 s (95 cuadros) | 22 s | 1,48 GiB |

Se instala con el instalador («Motor Paisajes») o con `python paisajes/instalar.py`: un entorno de Python 3.10–3.13
con torch para procesador y 1,7 GB de modelos, todo dentro de `paisajes/`. Cómo trabaja, en `paisajes/motor.py`.
Si está el «Agrandador 4K» usa Real-ESRGAN para el último ×2; si no, un agrandado simple.

## Ideas de ejemplo e «Instalar en mi agente»

- **Ideas**: debajo del texto, en Exprés y en Paso a paso, hay ejemplos con el inglés ya escrito para el modelo (qué se
  ve, qué se mueve, cámara y luz). Cambian según el motor; con H3 se les suma el sonido. En Escenas hay historias de
  tres escenas que describen al mismo sujeto igual en cada una, para que la continuidad se sostenga. Los ejemplos no
  pasan por el traductor, así que funcionan sin Docker. Los de Paisajes se probaron uno por uno con su semilla.
- **Mi agente** (arriba): copia la skill `jm-videogen` a Claude (`~/.claude/skills`), DeepSeek (`~/.dsh/skills`) o
  Codex (`~/.codex/skills`). Dice si ya está y si hay una versión nueva.

## Conectores: OpenRouter y Lyria (opcionales, con costo)

Botón **Conectores** (arriba): pega la llave de OpenRouter; queda solo en `.env` de esta computadora (fuera de git) y
no se vuelve a mostrar. Con la llave aparecen:

- **Escribir el inglés con IA**, junto a las ideas: escribe el prompt optimizado para el motor elegido
  (`deepseek/deepseek-v3.2`, una fracción de centavo). Sirve también sin Docker.
- **Exportar → Música con Lyria**: Lyria 3 compone música instrumental y el estudio la pone en el video, bajo el
  sonido de H3 o sola. Clip ~US$ 0,04; Pro ~US$ 0,08.

Para agentes: `jmvg.py crear | esperar | prompt | musica | final | estudio` (ver la skill `jm-videogen`).

## Archivos

| Archivo | Para qué |
|---|---|
| `visor.py` | Servidor: cola, progreso, traducción, línea de tiempo, escenas, exportar y Foto viva |
| `ui.html` | La interfaz del estudio |
| `foto-viva/` | La página que anima fotos en el navegador |
| `motores/h3_correr.py` | Lanza un clip de H3 (motor de calidad) |
| `paisajes/` | Motor Paisajes: `motor.py`, `instalar.py`, `dit.py` (MiniDance) y `taehv.py` (TAEW2.2) |
| `traductor/Dockerfile` | Imagen de Apertium para traducir sin internet |
| `tools/captura.mjs` | Pruebas sin ventana (Chrome headless): capturas, modo oscuro (`OSCURO=1`), PC lenta (`LENTO=6`) |
| `tools/banco_*.sh` | Bancos de tiempo y memoria de Wan |
| `instalar.sh` | Compila y descarga todo lo que no va en el repositorio (instalación manual) |
| `instalador/` | Instalador con interfaz web para Windows y Mac (`instalar.py`, `ui.html`, `preparar-windows.ps1`) |
| `Instalar JM VideoGen.bat` / `.command` | Doble clic para instalar en Windows / Mac |

## Licencias de lo que se descarga

Wan 2.1 y Depth Anything V2 Small: Apache-2.0. umT5 (GGUF de city96), TAEHV (madebyollin) y la LoRA CausVid: según
sus repositorios. Los pesos de MiniMax H3: MiniMax H3 Community License. Qwen3-VL-4B: Apache-2.0. Real-ESRGAN: BSD-3-Clause. MiniDance (código y pesos) y Qwen3-0.6B: Apache-2.0; TAEW2.2: MIT. GSAP: licencia estándar de GreenSock. Revisa cada una antes de usarlas comercialmente.


## Voz en español (Qwen3-TTS, Mac / Windows / Linux)

Abre **Voz en español** en el encabezado del estudio (`http://127.0.0.1:8794/voz/`).
Permite generar narración, escucharla, descargar un WAV y exportar una copia del video
con la nueva voz. Reemplaza la pista de sonido original. No genera ambientes ni música,
ni sincroniza los labios. Si la voz es más larga que el video, avisa sin cortarla.

Instala desde la carpeta del proyecto (también aparece como componente opcional en el instalador web):

```bash
python3 voz/instalar.py                 # Mac / Linux; modelo 1.7B
# Windows, con Python 3.12 instalado:
py -3.12 voz/instalar.py
# Menos memoria, menor control de interpretación:
python3 voz/instalar.py --tamano 0.6B
# Windows / Linux con CPU; evita descargar las librerías CUDA:
python3 voz/instalar.py --tamano 0.6B --cpu
```

Necesita Python 3.11, 3.12 o 3.13 de 64 bits, con venv y pip, y ffmpeg/ffprobe en PATH
(o instalados por el estudio). El instalador busca una versión compatible si el Python
que abre el estudio es otro. La primera instalación requiere internet y varios GB de
disco. Los pesos y el entorno quedan en `voz/`, fuera de git. Después genera sin internet.

- **Mac con chip Apple:** MLX-Audio y pesos BF16, sin cuantización de 4 bits.
- **Windows 10/11 y Linux:** Qwen3-TTS oficial con PyTorch. CPU en float32;
  NVIDIA CUDA en BF16 o FP16 si la instalación de PyTorch detecta una GPU compatible.
  Para CUDA sigue el selector oficial de https://pytorch.org/get-started/locally/ antes
  de instalar la voz (usa `voz/.venv` como entorno). AMD/Intel usan CPU en esta integración.
- **Mac Intel:** el mismo camino PyTorch en CPU, sujeto a disponibilidad de sus paquetes.

El modelo 1.7B necesita más memoria que el pequeño; esta función no promete funcionar
en PCs de 4 GB. El estudio serializa sus generaciones de video y voz y libera el modelo
al terminar cada narración. Las generaciones externas al estudio no comparten el candado.
Las voces admiten español, pero el acento varía entre voces; el control de interpretación
se ofrece con 1.7B. Los pesos Qwen3-TTS están publicados bajo Apache-2.0.

Los WAV, videos con voz y registros quedan en `salidas/voz/`. El estado del trabajo actual
vive en memoria; los archivos se conservan al reiniciar. La interfaz muestra el trabajo
de la sesión actual. Una generación de voz tiene un límite de una hora por trabajo.

Validación sin descargar modelos: `python3 -m unittest voz.test_estudio -v`.
Las pruebas de exportación requieren ffmpeg/ffprobe; las pruebas de plataformas simulan
la selección de motor y no sustituyen una prueba de inferencia en cada sistema.

Validado el 02-12-2026 en Mac con chip Apple: MLX-Audio 0.6.9, Qwen3-TTS
1.7B CustomVoice BF16, generación local de una narración en español (3,92 s,
24 kHz) y exportación de un MP4 con esa pista. Cinco pruebas automatizadas pasan.
La inferencia en Windows y Linux todavía debe validarse en equipos reales.
