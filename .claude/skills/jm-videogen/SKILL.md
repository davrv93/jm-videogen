---
name: jm-videogen
description: "Trabaja en JM VideoGen (estudio local de video con IA: motores Rápido/Wan, Calidad/H3 y Paisajes/MiniDance, voz, Foto viva, video final 4K, conectores OpenRouter y Lyria) en cualquier computadora Windows, Mac o Linux. Conduce el estudio de forma agéntica (crear videos, esperar, prompt optimizado con IA, música con Lyria, video final). Baja o actualiza el repo davrv93/jm-videogen sin pisar cambios, lee la configuración real del equipo (sistema, RAM, GPU, componentes instalados, capacidades del estudio en marcha) y guía para agregar funciones nuevas (un motor, una ruta, un componente del instalador, una opción de la interfaz) con verificación. Úsala SIEMPRE que pidan instalar, actualizar, revisar o extender JM VideoGen, «¿qué puede correr esta PC?», «agrega un motor/función al estudio», «baja el repo de videogen», «genera un video de…», «ponle música con Lyria» o «/jm-videogen». Sirve igual para Claude, Codex, DeepSeek (dsh) y OpenCode."
---

# JM VideoGen: traer, leer el equipo y extender

Todo pasa por **un script** con biblioteca estándar de Python (3.8+). Cada orden es **idempotente**: repetirla no
cambia nada si ya está hecho, y nunca borra ni pisa trabajo local.

```bash
J=<carpeta de esta skill>/scripts/jmvg.py      # dentro del repo: .claude/skills/jm-videogen/scripts/jmvg.py
python3 $J traer          # clona en ~/jm-videogen o actualiza (solo avance rápido)
python3 $J config         # equipo + componentes + capacidades → config-equipo.json
python3 $J mapa           # dónde se engancha cada cosa, con la línea actual
python3 $J verificar      # Python compila, JS válido, copias de la skill al día
python3 $J instalar-skill # copia la skill a ~/.claude, ~/.codex y ~/.dsh (las que existan)
```

## Conducir el estudio (agéntico)

El estudio corre en `http://127.0.0.1:8794` y el script habla con su API. Todo responde JSON.

```bash
python3 $J abrir                                   # lo arranca si no está (idempotente)
python3 $J estudio                                 # qué genera, qué espera, últimos videos, capacidades
python3 $J crear --es "Un colibrí frente a una flor roja" --motor wan --esperar
python3 $J crear --es "Olas al atardecer" --motor paisajes --dur 4 --ia --esperar
python3 $J esperar c012                            # hasta listo / error / detenido
python3 $J prompt "Un gatito persigue un ovillo" --motor h3     # inglés optimizado (OpenRouter)
python3 $J musica c012 --estilo "piano suave y alegre" [--modelo pro] [--mezcla sola]
python3 $J final c012 --salida fhd                 # HD, Full HD o 4K, sin logo
python3 $J conectores                              # ¿hay llave de OpenRouter?
python3 $J detener
```

- **Elige el motor con `estudio` → `capacidades`**: `paisajes` solo para naturaleza (rechaza animales, personas y
  vehículos), `h3` para calidad y sonido (lento sin GPU), `wan` para todo lo demás en procesador.
- **Sin `--en` ni `--ia`** el texto pasa por el traductor local (Apertium en Docker); si `traductor` es `false`,
  escribe tú el inglés en `--en` o usa `--ia`.
- **Un solo trabajo a la vez**: la cola los hace en orden. `crear --esperar` bloquea hasta el final; para varios
  videos, crea todos sin `--esperar` y luego `esperar` cada id.
- **Con costo (OpenRouter)**: `prompt`, `crear --ia` (fracción de centavo) y `musica` (Lyria clip ~US$ 0,04, pro
  ~US$ 0,08). Si la persona no pidió explícitamente música o IA, pregúntale antes de gastar. Nunca generes imágenes
  por OpenRouter.
- **La llave de OpenRouter la pone la persona** en la interfaz (botón *Conectores*) o en la variable
  `OPENROUTER_API_KEY`. Tú no la pidas por chat, no la pases por la línea de comandos y no la leas del `.env`.

En Windows usa `py -3` o `python` en vez de `python3`. El repo se busca solo (`--dir`, `JMVG_DIR`, el repo que
contiene la skill, el último usado en `~/.jmvg.json`, `~/jm-videogen`, `~/Downloads/wan-cpu-4gb`).

## Flujo

1. **`traer`**. Lee el JSON: `clonado`, `actualizado`, `al_dia`, `no_actualizado` (cambios locales que chocan: no
   los borres; avisa al usuario), `sin_git` o `sin_upstream`. Después de `clonado`, la instalación de modelos y
   motores la hace el usuario con «Instalar JM VideoGen» (doble clic) o `python instalador/instalar.py`.
2. **`config`** antes de proponer nada. Lo que el equipo no tiene no se ofrece: un motor sin componente instalado,
   H3 sin GPU, el traductor sin Docker. Si el estudio está en marcha (puerto 8794), `capacidades` es la verdad.
3. Para **agregar una función**, lee `referencia.md` (contrato de motores y lista de enganches) y corre `mapa`.
4. Al terminar, **`verificar`** y una prueba real (ver abajo). Luego, si cambiaste la skill, `instalar-skill`.

## Reglas que no se negocian

- **Windows, Mac y Linux.** Nada que dependa de un solo sistema sin alternativa: rutas con `Path`, `.exe` en
  Windows, `Scripts/python.exe` vs `bin/python`, sin `bash` en lo que corre el usuario. Si no lo pudiste probar en
  un sistema, dilo.
- **`visor.py` no lleva dependencias**: solo biblioteca estándar. Lo pesado (torch, modelos) va en un proceso aparte
  con su propio entorno (como `paisajes/.venv` o `voz/.venv`).
- **Instaladores idempotentes**: no bajan lo que ya está, descargan a `.parte` y renombran, y todo queda dentro de la
  carpeta del componente. Pesos y entornos van al `.gitignore`.
- **No inventes resultados.** Tiempos, memoria y calidad se miden en el equipo; si es una estimación, se dice.
- **Licencias**: nada de pesos solo no comerciales (CC-BY-NC, etc.) en la distribución. Anota la licencia en el README.
- **Sin diálogos nativos ni ventanas visibles en las pruebas**: Chrome sin ventana (headless) para la interfaz.
- **Nunca imprimas secretos** (claves que empiecen con `sk-`, tokens, `.env`).
- **Commits**: solo los archivos que tocaste (`git add <archivo>`, nunca `git add -A`), y solo si el usuario lo pide.
  Puede haber otra sesión trabajando en el mismo repo.

## Probar de verdad

- Motor nuevo: córrelo solo (`--salida x.mp4 --progreso p.json --fin f.json --prompt ...`), luego por la cola:
  `POST /api/cola` y mira `GET /api/estado` hasta `listo`; revisa el MP4 con `ffprobe` y mira un cuadro.
- Interfaz: abre `http://127.0.0.1:8794/` en Chrome sin ventana, sin errores de JS, y mira la captura.
- Reinicia el estudio para cargar `visor.py` nuevo solo si no hay un trabajo en curso (`activa` en `/api/estado`).
