# JM VideoGen

Estudio local para hacer videos cortos con IA en tu propia computadora, sin nube ni suscripciones. Escribes la escena en
español (o subes una foto), el estudio la traduce sin IA, la pone en una cola y te muestra el avance paso a paso.

## Qué trae

- **Dos motores de video**
  - **Rápido:** Wan 2.1 T2V 1.3B con [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp), solo
    con el procesador. LoRA CausVid de 4 pasos y decodificador TAEHV. Unos 2 GB de memoria, sin sonido.
  - **Calidad (opcional):** MiniMax H3 en MLX (Mac con chip Apple), con sonido y con foto de inicio. Vive en un
    proyecto aparte; ver «Motor de calidad» más abajo.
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
- En Windows, el motor es la versión oficial de stable-diffusion.cpp para procesador (`win-cpu-x64`). En Mac se usa
  un binario compilado para chip Apple y macOS 13.3 o más nuevo, publicado en las *Releases* de este repositorio.
- Mac con procesador Intel y Linux: usa la instalación manual de abajo.

### Instalación manual (Mac, Linux)

Necesitas git, cmake, un compilador de C++, ffmpeg, Python 3 y Docker.

```bash
git clone https://github.com/davrv93/jm-videogen.git
cd jm-videogen
./instalar.sh          # compila stable-diffusion.cpp y descarga unos 4 GB de modelos
python3 visor.py       # abre http://127.0.0.1:8794
```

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

El motor H3 corre con el Python de un proyecto aparte (`h3-reto-4gb`, MLX + GGUF de MiniMax H3), que no está en este
repositorio. Si lo tienes, indica dónde está con la variable `JMVG_H3` (por defecto `~/Downloads/h3-reto-4gb`). Sin
él, el estudio funciona con el motor rápido, el modo liviano y Foto viva.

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
sus repositorios. GSAP: licencia estándar de GreenSock. Revisa cada una antes de usarlas comercialmente.
