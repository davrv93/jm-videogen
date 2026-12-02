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

## Archivos

| Archivo | Para qué |
|---|---|
| `visor.py` | Servidor: cola, progreso, traducción, línea de tiempo, escenas, exportar y Foto viva |
| `ui.html` | La interfaz del estudio |
| `foto-viva/` | La página que anima fotos en el navegador |
| `motores/h3_correr.py` | Lanza un clip de H3 (motor de calidad) |
| `traductor/Dockerfile` | Imagen de Apertium para traducir sin internet |
| `tools/captura.mjs` | Pruebas sin ventana (Chrome headless): capturas, modo oscuro (`OSCURO=1`), PC lenta (`LENTO=6`) |
| `tools/banco_*.sh` | Bancos de tiempo y memoria de Wan |
| `instalar.sh` | Compila y descarga todo lo que no va en el repositorio (instalación manual) |
| `instalador/` | Instalador con interfaz web para Windows y Mac (`instalar.py`, `ui.html`, `preparar-windows.ps1`) |
| `Instalar JM VideoGen.bat` / `.command` | Doble clic para instalar en Windows / Mac |

## Licencias de lo que se descarga

Wan 2.1 y Depth Anything V2 Small: Apache-2.0. umT5 (GGUF de city96), TAEHV (madebyollin) y la LoRA CausVid: según
sus repositorios. Los pesos de MiniMax H3: MiniMax H3 Community License. Qwen3-VL-4B: Apache-2.0. GSAP: licencia estándar de GreenSock. Revisa cada una antes de usarlas comercialmente.
