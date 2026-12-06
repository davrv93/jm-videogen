#!/usr/bin/env python3
"""jmvg.py: herramienta de la skill jm-videogen (Claude Code, Codex, DeepSeek/dsh, OpenCode).

Solo biblioteca estándar, Python 3.8+, igual en Windows, Mac y Linux. Todas las órdenes son idempotentes:
correrlas dos veces deja el mismo resultado y no pisan trabajo local.

    python jmvg.py traer      [--dir D]   clona el repo o lo pone al día (solo avance rápido; nunca pisa cambios)
    python jmvg.py config     [--dir D]   lee la configuración de ESTE equipo y la guarda en config-equipo.json
    python jmvg.py mapa       [--dir D]   dónde se engancha una función nueva (líneas leídas del código actual)
    python jmvg.py verificar  [--dir D]   compila el Python, revisa el JS de las páginas y que la skill esté al día
    python jmvg.py instalar-skill [--agente claude|deepseek|codex]   copia la skill a ~/.claude, ~/.dsh o ~/.codex
    python jmvg.py estado-skill           en qué agentes está instalada y si está al día

Conducir el estudio (habla con su API en http://127.0.0.1:8794; JMVG_URL para otro puerto):
    python jmvg.py abrir                  arranca el estudio si no está corriendo
    python jmvg.py estudio                qué se genera, qué espera, últimos videos y capacidades
    python jmvg.py prompt "texto" --motor wan|h3|paisajes      inglés optimizado con OpenRouter (con costo)
    python jmvg.py crear --es "texto" [--en "..."|--ia] [--motor wan] [--dur 2] [--tam chico] [--ori v] [--esperar]
    python jmvg.py esperar c012           hasta que el video termine (listo, error o detenido)
    python jmvg.py musica c012 --estilo "piano suave" [--modelo clip|pro] [--mezcla encima|sola]   Lyria (con costo)
    python jmvg.py final c012 --salida hd|fhd|4k                 agranda sin logo
    python jmvg.py conectores             si OpenRouter tiene llave (la llave la pone la persona en la interfaz)
    python jmvg.py detener                detiene el trabajo de la cola en curso
"""
from __future__ import annotations

import argparse
import filecmp
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = "https://github.com/davrv93/jm-videogen.git"
SKILL = Path(__file__).resolve().parent.parent          # carpeta de la skill (SKILL.md + scripts/)
RECUERDO = Path.home() / ".jmvg.json"                    # dónde quedó el repo en este equipo


def es_repo(d: Path) -> bool:
    return (d / "visor.py").is_file() and (d / "instalador" / "instalar.py").is_file()


def buscar_repo(pedido: str | None) -> Path:
    """--dir, luego JMVG_DIR, luego el repo que contiene esta skill, luego el recordado, luego rutas habituales."""
    if pedido:   # lo pedido manda, exista o no (traer lo clona ahí)
        return Path(pedido).expanduser().resolve()
    cand = [os.environ.get("JMVG_DIR")]
    if es_repo(SKILL.parents[2]):
        cand.append(str(SKILL.parents[2]))
    try:
        cand.append(json.loads(RECUERDO.read_text()).get("dir"))
    except (OSError, ValueError):
        pass
    h = Path.home()
    cand += [str(h / "jm-videogen"), str(h / "Downloads" / "jm-videogen"), str(h / "Downloads" / "wan-cpu-4gb")]
    for c in cand:
        if c and es_repo(Path(c).expanduser()):
            return Path(c).expanduser().resolve()
    return Path(pedido or os.environ.get("JMVG_DIR") or h / "jm-videogen").expanduser().resolve()


def recordar(d: Path):
    nuevo = json.dumps({"dir": str(d)})
    if not RECUERDO.exists() or RECUERDO.read_text() != nuevo:
        RECUERDO.write_text(nuevo)


def git(d: Path, *a: str, ok=False) -> str:
    r = subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode and not ok:
        raise RuntimeError(f"git {' '.join(a)}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout.strip("\n")


def salir(d: dict, codigo: int = 0):
    print(json.dumps(d, ensure_ascii=False, indent=1))
    sys.exit(codigo)


# ------------------------------------------------------------------ traer

def traer(a):
    d = buscar_repo(a.dir)
    hay_git = shutil.which("git") is not None
    if not d.exists() or not any(d.iterdir()):
        if hay_git:
            subprocess.run(["git", "clone", "--depth", "50", REPO, str(d)], check=True)
        else:   # sin git: el zip de la rama main (después no se puede actualizar solo)
            zf = Path(tempfile.mkdtemp()) / "repo.zip"
            urllib.request.urlretrieve("https://codeload.github.com/davrv93/jm-videogen/zip/refs/heads/main", zf)
            shutil.unpack_archive(str(zf), str(zf.parent))
            shutil.move(str(next(p for p in zf.parent.iterdir() if p.is_dir())), str(d))
        recordar(d)
        salir({"accion": "clonado", "dir": str(d), "siguiente": "python instalador/instalar.py (o doble clic en Instalar JM VideoGen)"})
    if not es_repo(d):
        salir({"accion": "error", "dir": str(d), "motivo": "la carpeta existe y no es JM VideoGen; usa --dir"}, 1)
    recordar(d)
    if not hay_git or not (d / ".git").exists():
        salir({"accion": "sin_git", "dir": str(d), "motivo": "no hay git: no se actualiza para no pisar nada"})
    rama = git(d, "rev-parse", "--abbrev-ref", "HEAD")
    if not git(d, "rev-parse", "--abbrev-ref", "@{u}", ok=True):
        salir({"accion": "sin_upstream", "dir": str(d), "rama": rama, "motivo": "la rama no sigue a origin"})
    git(d, "fetch", "--quiet")
    atras = int(git(d, "rev-list", "--count", "HEAD..@{u}") or 0)
    adelante = int(git(d, "rev-list", "--count", "@{u}..HEAD") or 0)
    sucio = [l[3:] for l in git(d, "status", "--porcelain", "--untracked-files=no").splitlines()]
    info = {"dir": str(d), "rama": rama, "atras": atras, "adelante": adelante, "cambios_locales": sucio}
    if atras == 0:
        salir({"accion": "al_dia", **info, "commit": git(d, "log", "-1", "--format=%h %s")})
    r = subprocess.run(["git", "-C", str(d), "merge", "--ff-only", "@{u}"], capture_output=True, text=True)
    if r.returncode:   # git no toca nada si los cambios locales chocan o la historia se separó
        salir({"accion": "no_actualizado", **info, "motivo": (r.stderr or r.stdout).strip()[-400:],
               "que_hacer": "guarda o confirma los cambios locales (no los borres) y vuelve a correr traer"}, 1)
    salir({"accion": "actualizado", **info, "commit": git(d, "log", "-1", "--format=%h %s")})


# ------------------------------------------------------------------ config

def config(a):
    d = buscar_repo(a.dir)
    if not es_repo(d):
        salir({"error": f"no encuentro el repo en {d}; corre primero: jmvg.py traer"}, 1)
    recordar(d)
    codigo = ("import json, sys; sys.path.insert(0, 'instalador'); import instalar; "
              "e = instalar.escanear(); print(json.dumps(e, ensure_ascii=False))")
    r = subprocess.run([sys.executable, "-c", codigo], cwd=d, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    if r.returncode:
        salir({"error": "el escáner del instalador falló", "detalle": r.stderr.strip()[-600:]}, 1)
    e = json.loads(r.stdout.strip().splitlines()[-1])
    visor = d / "visor.py"
    motores = re.findall(r'^\s+"(\w+)": \{"tamanos"', visor.read_text(encoding="utf-8"), re.M)
    estudio = None
    try:   # el estudio en marcha dice lo que de verdad puede usar ahora
        with urllib.request.urlopen("http://127.0.0.1:8794/api/estado", timeout=2) as resp:
            estudio = json.loads(resp.read()).get("capacidades")
    except Exception:
        pass
    hay_git = shutil.which("git") and (d / ".git").exists()
    cfg = {
        "dir": str(d),
        "equipo": e["equipo"],
        "python_skill": platform.python_version(),
        "git": {"rama": git(d, "rev-parse", "--abbrev-ref", "HEAD", ok=True),
                "commit": git(d, "log", "-1", "--format=%h %s", ok=True),
                "cambios_locales": len(git(d, "status", "--porcelain", ok=True).splitlines())} if hay_git else None,
        "motores_en_codigo": motores,
        "componentes": {k["id"]: bool(k.get("listo")) for k in e["componentes"]},
        "modos": {m["id"]: m["estado"] for m in e["modos"]},
        "estudio_en_marcha": estudio is not None,
        "capacidades": estudio,
    }
    f = d / "config-equipo.json"
    nuevo = json.dumps(cfg, ensure_ascii=False, indent=1)
    if not f.exists() or f.read_text(encoding="utf-8") != nuevo:
        f.write_text(nuevo, encoding="utf-8")
    print(nuevo if a.json else resumen(cfg))


def resumen(c: dict) -> str:
    e = c["equipo"]
    si = lambda b: "sí" if b else "no"
    l = [f"Repo: {c['dir']}" + (f"  ({c['git']['rama']}, {c['git']['commit']}, {c['git']['cambios_locales']} cambios locales)"
                                if c["git"] else ""),
         f"Equipo: {e['sistema']} {e['arquitectura']}, {e['procesador']}, {e['nucleos']} núcleos, {e['ram_gb']} GB RAM, "
         f"{e['disco_libre_gb']} GB libres, GPU: {e['gpu'] or 'ninguna'}, ffmpeg {si(e['ffmpeg'])}, docker {e['docker']}",
         "Motores en el código: " + ", ".join(c["motores_en_codigo"]),
         "Componentes instalados: " + ", ".join(f"{k} {si(v)}" for k, v in c["componentes"].items()),
         "Modos posibles: " + ", ".join(f"{k}={v}" for k, v in c["modos"].items()),
         "Estudio en marcha (8794): " + (", ".join(f"{k}={v}" for k, v in c["capacidades"].items()) if c["capacidades"] else "no"),
         f"Guardado en {Path(c['dir']) / 'config-equipo.json'}"]
    return "\n".join(l)


# ------------------------------------------------------------------ mapa

PUNTOS = [   # (archivo, patrón, para qué) — se buscan en el código actual, así las líneas nunca quedan viejas
    ("visor.py", r"^MOTORES = ", "motores: tamaños, duraciones (dur → cuadros) y fps"),
    ("visor.py", r"^def capacidades", "qué puede este equipo (la UI esconde lo que no hay)"),
    ("visor.py", r"^def nombre_video", "nombre del archivo de salida por motor"),
    ("visor.py", r"^def lanzar\(", "cómo se lanza cada motor (proceso aparte)"),
    ("visor.py", r"^def procesos\(", "detectar motores vivos (ps; en Windows, LANZADOS)"),
    ("visor.py", r"^def leer_h3", "lector del protocolo <id>.prog.json / <id>.fin.json"),
    ("visor.py", r"^def leer\(", "a qué lector va cada corrida"),
    ("visor.py", r'self.path == "/api/cola"', "validación al poner en la cola"),
    ("visor.py", r"    def do_GET", "rutas GET"),
    ("visor.py", r"    def do_POST", "rutas POST"),
    ("ui.html", r'<fieldset class="motores">', "tarjetas de motor (Exprés)"),
    ("ui.html", r"^const MOTOR=", "nombres de motor"),
    ("ui.html", r"^const TAM=", "tamaños por motor"),
    ("ui.html", r"^function segundos", "tiempo estimado por motor"),
    ("ui.html", r"^function pintarForm", "qué opciones se ven según el motor"),
    ("ui.html", r"^function aplicarCapacidades", "mostrar u ocultar según capacidades"),
    ("instalador/instalar.py", r"^def componentes", "componentes que ofrece el instalador"),
    ("instalador/instalar.py", r"^def escanear", "lectura del equipo y marcado de 'listo'"),
    ("instalador/instalar.py", r"^def instalar\(", "cómo se instala cada componente"),
    ("paisajes/motor.py", r"^def generar", "motor de referencia: orquestador + etapas + prog/fin"),
]


def mapa(a):
    d = buscar_repo(a.dir)
    for f, pat, que in PUNTOS:
        p = d / f
        n = next((i for i, l in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if re.search(pat, l)), None) \
            if p.exists() else None
        print(f"{f}:{n if n else '¿?'}\t{que}")


# ------------------------------------------------------------------ verificar

def verificar(a):
    d = buscar_repo(a.dir)
    fallas, notas = [], []
    pys = [*sorted(d.glob("*.py")), *sorted((d / "instalador").glob("*.py")), *sorted((d / "paisajes").glob("*.py")),
           *sorted((d / "motores").glob("*.py")), *sorted((d / "voz").glob("*.py")), Path(__file__)]
    for p in pys:
        try:   # compile() y no py_compile: no escribe .pyc en ningún lado
            compile(p.read_text(encoding="utf-8"), str(p), "exec")
        except SyntaxError as e:
            fallas.append(f"{p.relative_to(d) if d in p.parents else p}:{e.lineno}: {e.msg}")
    node = shutil.which("node")
    for h in [d / "ui.html", d / "instalador" / "ui.html", *sorted((d / "voz").glob("*.html"))]:
        if not h.exists():
            continue
        js = "\n".join(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", h.read_text(encoding="utf-8"), re.S))
        if not js.strip():
            continue
        if not node:
            notas.append(f"sin node: no se revisó el JS de {h.name}")
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".mjs" if "import " in js else ".js", delete=False,
                                         encoding="utf-8") as t:
            t.write(js)
        r = subprocess.run([node, "--check", t.name], capture_output=True, text=True)
        os.unlink(t.name)
        if r.returncode:
            fallas.append(f"{h.relative_to(d)}: {r.stderr.strip().splitlines()[-1][:200] if r.stderr.strip() else 'JS inválido'}")
    canon = d / ".claude" / "skills" / "jm-videogen"
    for destino in destinos():
        if destino.exists() and canon.exists() and not iguales(canon, destino):
            notas.append(f"la copia de la skill en {destino} está vieja: corre instalar-skill")
    salir({"ok": not fallas, "revisados_py": len(pys), "fallas": fallas, "notas": notas}, 1 if fallas else 0)


# ------------------------------------------------------------------ instalar-skill

AGENTES = {"claude": ".claude", "deepseek": ".dsh", "codex": ".codex"}   # agente → carpeta en el inicio del usuario


def destino(agente: str) -> Path:
    return Path.home() / AGENTES[agente] / "skills" / "jm-videogen"


def destinos() -> list[Path]:
    return [destino(a) for a, base in AGENTES.items() if (Path.home() / base).is_dir()]


def iguales(x: Path, y: Path) -> bool:
    c = filecmp.dircmp(x, y, ignore=["__pycache__"])
    if c.left_only or c.right_only or c.diff_files or c.funny_files:
        return False
    return all(iguales(x / s, y / s) for s in c.common_dirs)


def estado_skill(a=None) -> dict:
    r = {}
    for ag, base in AGENTES.items():
        dst = destino(ag)
        r[ag] = {"presente": (Path.home() / base).is_dir(), "instalada": (dst / "SKILL.md").is_file(),
                 "al_dia": dst.is_dir() and iguales(SKILL, dst), "ruta": str(dst)}
    if a is not None:
        salir(r)
    return r


def instalar_skill(a):
    """Sin --agente: los agentes que ya existen en este equipo. Con --agente: ese, aunque falte su carpeta."""
    hechos = {}
    for dst in ([destino(x) for x in a.agente] if a.agente else destinos()):
        if dst.exists() and iguales(SKILL, dst):
            hechos[str(dst)] = "al_dia"
            continue
        if dst.exists():
            shutil.rmtree(dst)   # solo la carpeta de esta skill, que es una copia generada
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(SKILL, dst, ignore=shutil.ignore_patterns("__pycache__"))
        hechos[str(dst)] = "copiada"
    if es_repo(SKILL.parents[2]):   # así la copia sabe dónde está el estudio de este equipo
        recordar(SKILL.parents[2])
    salir({"skill": str(SKILL), "destinos": hechos or "no hay ~/.claude, ~/.codex ni ~/.dsh en este equipo"})


# ------------------------------------------------------------------ conducir el estudio (API HTTP local)

URL = os.environ.get("JMVG_URL", "http://127.0.0.1:8794").rstrip("/")
TAM = {"wan": {"chico": (320, 576), "grande": (480, 832)},
       "h3": {"chico": (384, 672), "grande": (512, 896), "maxima": (768, 1344)},
       "paisajes": {"chico": (768, 768)}}


def api(ruta: str, cuerpo: dict | None = None, timeout: int = 120) -> dict:
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(URL + ruta, data=datos, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:   # el estudio responde {"error": "..."} con 400/404/409
        try:
            return json.loads(e.read())
        except ValueError:
            return {"error": f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError) as e:
        return {"error": f"el estudio no responde en {URL} ({e}); corre: jmvg.py abrir"}


def ok_o_salir(r: dict) -> dict:
    if isinstance(r, dict) and r.get("error"):
        salir({"error": r["error"]}, 1)
    return r


def abrir(a):
    if "error" not in api("/api/conectores", timeout=3):
        salir({"accion": "ya_abierto", "url": URL})
    d = buscar_repo(None)
    if not es_repo(d):
        salir({"error": "no encuentro el repo; corre: jmvg.py traer"}, 1)
    extra = {"creationflags": 0x00000200 | 0x00000008} if os.name == "nt" else {"start_new_session": True}
    log = open(d / "visor.log", "a")
    subprocess.Popen([sys.executable, str(d / "visor.py")], cwd=d, stdout=log, stderr=subprocess.STDOUT, **extra)
    for _ in range(40):
        time.sleep(0.5)
        if "error" not in api("/api/conectores", timeout=2):
            salir({"accion": "abierto", "url": URL})
    salir({"error": "el estudio no arrancó; mira visor.log"}, 1)


def corrida(r: dict) -> dict:
    v = r.get("video")
    return {k: x for k, x in {"id": r.get("id"), "fase": r.get("fase"), "motor": r.get("motor"), "nombre": r.get("nombre"),
                              "prompt_es": r.get("prompt_es"), "segundos": r.get("total_seg"), "pico_gib": r.get("pico_gb"),
                              "video": URL + v if v else None, "error": r.get("error")}.items() if x is not None}


def estudio(a):
    e = ok_o_salir(api("/api/estado"))
    act = e.get("activa")
    salir({"activa": {**corrida(act), "paso": act.get("paso"), "vivo": act.get("vivo")} if act else None,
           "pendientes": [{"id": j["id"], "motor": j.get("motor"), "prompt_es": j.get("prompt_es")} for j in e.get("pendientes", [])],
           "ultimos": [corrida(r) for r in e.get("terminadas", [])[:a.n]], "capacidades": e.get("capacidades")})


def prompt(a):
    salir(ok_o_salir(api("/api/prompt", {"es": a.texto, "motor": a.motor})))


def crear(a):
    if a.motor not in TAM or a.tam not in TAM[a.motor]:
        salir({"error": f"tamaños de {a.motor}: {', '.join(TAM.get(a.motor, {}))}"}, 1)
    en = a.en
    if not en:
        r = ok_o_salir(api("/api/prompt", {"es": a.es, "motor": a.motor}) if a.ia else api("/api/traducir", {"es": a.es}))
        en = r.get("en", "")
    w, h = TAM[a.motor][a.tam]
    if a.ori == "h":
        w, h = h, w
    dur = 2 if a.motor == "paisajes" and a.dur not in (2, 4) else a.dur
    j = ok_o_salir(api("/api/cola", {"motor": a.motor, "prompt_es": a.es, "prompt_en": en, "ancho": w, "alto": h,
                                     "dur": dur, "semilla": a.semilla if a.semilla is not None else int.from_bytes(os.urandom(3), "big"),
                                     "liviano": a.liviano}))
    if not a.esperar:
        salir({"id": j["id"], "estado": j["estado"], "prompt_en": en, "siguiente": f"jmvg.py esperar {j['id']}"})
    a.id, a.max = j["id"], a.max
    esperar(a)


def esperar(a):
    fin = time.time() + a.max
    while time.time() < fin:
        e = api("/api/estado")
        if e.get("error"):
            time.sleep(5)
            continue
        r = next((x for x in e.get("terminadas", []) if x.get("id") == a.id), None)
        if r and r.get("fase") in ("listo", "error", "detenido"):
            salir(corrida(r), 0 if r["fase"] == "listo" else 1)
        time.sleep(5)
    salir({"id": a.id, "fase": "sigue", "motivo": f"pasaron {a.max} s; vuelve a correr esperar"}, 2)


def nombre_de(ref: str) -> str:
    if not re.fullmatch(r"c\d+", ref):
        return ref
    e = ok_o_salir(api("/api/estado"))
    r = next((x for x in e.get("terminadas", []) if x.get("id") == ref and x.get("video")), None)
    if not r:
        salir({"error": f"{ref} no tiene video listo"}, 1)
    return r["nombre"]


def seguir_final(tid: str, maximo: int):
    fin = time.time() + maximo
    while time.time() < fin:
        s = api(f"/api/final/{tid}")
        if s.get("fase") in ("listo", "error"):
            if s.get("url"):
                s["url"] = URL + s["url"]
            salir(s, 0 if s["fase"] == "listo" else 1)
        time.sleep(2)
    salir({"id": tid, "fase": "sigue"}, 2)


def musica(a):
    r = ok_o_salir(api("/api/musica", {"nombre": nombre_de(a.video), "estilo": a.estilo, "modelo": a.modelo, "mezcla": a.mezcla}))
    seguir_final(r["id"], a.max)


def final(a):
    r = ok_o_salir(api("/api/final", {"nombre": nombre_de(a.video), "salida": a.salida, "marca": None}))
    seguir_final(r["id"], a.max)


def conectores_estado(a):
    salir(ok_o_salir(api("/api/conectores")))


def detener(a):
    salir(api("/api/detener", {}))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="orden", required=True)
    for n in ("traer", "config", "mapa", "verificar"):
        p = sub.add_parser(n)
        p.add_argument("--dir", default=None, help="carpeta del repo (si no, se busca sola)")
        if n == "config":
            p.add_argument("--json", action="store_true", help="todo en JSON")
    p = sub.add_parser("instalar-skill")
    p.add_argument("--agente", action="append", choices=sorted(AGENTES), help="claude, deepseek o codex (repetible)")
    sub.add_parser("estado-skill")
    for n in ("abrir", "conectores", "detener"):
        sub.add_parser(n)
    p = sub.add_parser("estudio")
    p.add_argument("-n", type=int, default=5, help="cuántos videos terminados mostrar")
    p = sub.add_parser("prompt")
    p.add_argument("texto")
    p.add_argument("--motor", default="wan", choices=sorted(TAM))
    p = sub.add_parser("crear")
    p.add_argument("--es", required=True, help="la escena en español")
    p.add_argument("--en", default="", help="inglés ya escrito (si no, se traduce)")
    p.add_argument("--ia", action="store_true", help="inglés optimizado con OpenRouter en vez del traductor")
    p.add_argument("--motor", default="wan", choices=sorted(TAM))
    p.add_argument("--dur", type=int, default=2)
    p.add_argument("--tam", default="chico", choices=["chico", "grande", "maxima"])
    p.add_argument("--ori", default="v", choices=["v", "h"])
    p.add_argument("--semilla", type=int, default=None)
    p.add_argument("--liviano", action="store_true", help="Wan en modo liviano (PC de 4 GB)")
    p.add_argument("--esperar", action="store_true")
    p.add_argument("--max", type=int, default=3600, help="segundos máximos de espera")
    p = sub.add_parser("esperar")
    p.add_argument("id")
    p.add_argument("--max", type=int, default=3600)
    p = sub.add_parser("musica")
    p.add_argument("video", help="id (c012) o nombre del video")
    p.add_argument("--estilo", required=True)
    p.add_argument("--modelo", default="clip", choices=["clip", "pro"])
    p.add_argument("--mezcla", default="encima", choices=["encima", "sola"])
    p.add_argument("--max", type=int, default=600)
    p = sub.add_parser("final")
    p.add_argument("video")
    p.add_argument("--salida", default="fhd", choices=["hd", "fhd", "4k"])
    p.add_argument("--max", type=int, default=3600)
    a = ap.parse_args()
    {"traer": traer, "config": config, "mapa": mapa, "verificar": verificar,
     "instalar-skill": instalar_skill, "estado-skill": estado_skill, "abrir": abrir, "estudio": estudio,
     "prompt": prompt, "crear": crear, "esperar": esperar, "musica": musica, "final": final,
     "conectores": conectores_estado, "detener": detener}[a.orden](a)


if __name__ == "__main__":
    main()
