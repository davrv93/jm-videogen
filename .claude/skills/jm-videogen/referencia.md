# Agregar funciones a JM VideoGen

Las líneas exactas cambian: córrelas con `jmvg.py mapa`. Aquí está **qué** tocar y **por qué**.

## Un motor nuevo (el caso más común)

Copia el patrón de `paisajes/`, que es el más corto:

```
<motor>/motor.py      orquestador sin torch + etapas pesadas en procesos aparte (--etapa ...)
<motor>/instalar.py   venv propio + pip + pesos a <motor>/pesos/ (idempotente)
<motor>/LICENSE-*.txt licencias del código y pesos que copies
```

**Contrato con el estudio** (lo lee `leer_h3` en `visor.py`):

- Argumentos: `--salida <ruta.mp4> --progreso <id>.prog.json --fin <id>.fin.json ... --prompt "<texto>"`.
  El prompt va **al final**: así `ps` deja leer los demás argumentos.
- `prog.json` mientras trabaja: `{"phase": "text" | "denoise" | "decode_video" | "mux", "step": n, "steps": total,
  "step_s": segundos_por_paso}`. Escríbelo con archivo temporal + `os.replace` (el estudio lo lee en cualquier momento).
- `fin.json` al terminar: `{"ok": true, "fases": {"text_s", "denoise_s", "decode_video_s"}, "total_seg", "pico_gib"}`
  o `{"ok": false, "error": "..."}`. Sin `fin.json` y sin proceso vivo, el estudio lo muestra como detenido.
- Debe atender `SIGTERM` («Detener») y matar su etapa hija. En Windows solo muere el orquestador: dilo.
- Salida: MP4 H.264 `yuv420p` con `+faststart`, nombre que da `nombre_video()`.

**Enganches en `visor.py`:**

1. `MOTORES["<id>"]`: `tamanos` permitidos, `cuadros` por duración (`dur` → cuadros reales) y `fps`.
2. `capacidades()`: `"<id>": <id>_listo()` (venv + pesos presentes). La UI esconde el motor si es `false`.
3. `nombre_video()` (etiqueta y pasos) y `archivo_video()` (`.mp4` directo).
4. `lanzar()`: escribe `SAL/<id>.json` con `{"motor": "<id>", ...}`, borra prog/fin viejos, `Popen` con
   `**_separado()` y registra en `LANZADOS` (Windows no tiene `ps`).
5. `procesos()`: reconoce su línea de `ps` (nombre del script + ` --salida `).
6. `leer()`: manda `motor == "<id>"` a `leer_h3`.
7. `/api/cola`: validaciones propias (como el filtro de vocabulario de Paisajes) devuelven `{"error": "..."}` 400
   con un texto que diga qué hacer.

**Enganches en `ui.html`:** tarjeta `<label class="motor <clase>" hidden>` en Exprés y en Paso a paso, `MOTOR`,
`TAM`, `segundos()`, reglas en `pintarForm()` (duraciones y tamaños que aplican) y mostrarla en
`aplicarCapacidades()`. Etiquetas del historial: `etqs()` y la lista «En espera».

**Instalador (`instalador/instalar.py`):** en `componentes()` un `{"id", "nombre", "mb", "archivos": [], "script":
"<motor>/instalar.py"}` y en `escanear()` cómo se sabe que está `listo`.

**README:** sección con tabla medida (tiempo y pico de memoria por duración, equipo y fecha), y la licencia.

## Conectores (con internet)

`conectores.py` (solo biblioteca estándar) guarda la llave en `.env` (600, fuera de git) y llama a OpenRouter.
Un conector nuevo sigue el mismo patrón:

- La llave nunca vuelve a la interfaz ni a los registros: `estado()` solo dice si está.
- Errores con texto para la persona (401: llave vencida; 402: sin saldo).
- `JMVG_OPENROUTER_BASE` cambia la URL: así se prueba con un servidor falso sin gastar saldo.
- Trabajos largos (como la música) van en un hilo, registrados en `FINALES`, y se siguen con `GET /api/final/<id>`.
- Rutas: `GET/POST /api/conectores`, `POST /api/prompt`, `POST /api/musica`.
- En la interfaz, lo que necesita llave se esconde o avisa según `capacidades.openrouter`.
- Agrega su orden en `jmvg.py` para que un agente lo pueda usar.

## Otras funciones

- **Ruta nueva**: `do_GET` / `do_POST` en `visor.py`. Valida todo lo que llega (tamaños, nombres con `re.fullmatch`,
  rutas dentro de `salidas/`), responde con `self.enviar(...)` y errores 400 con texto para la persona.
- **Componente del instalador** sin script: `archivos: [(url, destino, modo)]`; modos `""` (archivo),
  `zip:<carpeta>`, `ziparbol:<carpeta>`. El instalador ya reanuda y salta lo que existe.
- **Opción de interfaz**: estado en `S`, se pinta en `pintarForm()`; nada de `alert/confirm/prompt` nativos:
  usa `brindis()` o los diálogos de la página. Revisa tema claro y oscuro.

## Lista final

- [ ] `jmvg.py verificar` sin fallas.
- [ ] Prueba real medida (no estimada) en este equipo; los otros sistemas, marcados como «sin probar».
- [ ] Pesos y entornos en `.gitignore`; licencias anotadas.
- [ ] `jmvg.py config` muestra el componente nuevo como instalado.
