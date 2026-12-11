"""Lo que comparten las herramientas, en un solo lugar.

Los scripts de esta carpeta llevan guión en el nombre (`estado-paquete.py`),
así que `import` no los alcanza. Antes cada uno traía su propia copia del
cargador; ahora todos llaman a `cargar_herramienta`.

Y las marcas de lo que tocó la analista, que tienen que leer igual los dos
fusionadores y `estado-paquete.py`: las de cada control y las de la ficha
entera. Y la huella de lo que se fundió en cada ficha.
"""

from __future__ import annotations

import datetime
import hashlib
import importlib.util
import json
import pathlib
import sys
from types import ModuleType

HERRAMIENTAS = pathlib.Path(__file__).resolve().parent
PLUGIN = HERRAMIENTAS.parent

_cargadas: dict[str, ModuleType] = {}


def cargar_herramienta(nombre: str) -> ModuleType:
    """Devuelve como módulo el script hermano `<nombre>.py`.

    `nombre` va sin extensión y con sus guiones: `cargar_herramienta("validar")`,
    `cargar_herramienta("estado-paquete")`. Cada script se carga una sola vez.
    """
    if nombre in _cargadas:
        return _cargadas[nombre]
    ruta = HERRAMIENTAS / f"{nombre}.py"
    if not ruta.is_file():
        raise FileNotFoundError(f"No existe la herramienta {ruta.name} en {HERRAMIENTAS}")
    # Los scripts se importan entre sí por nombre de archivo: la carpeta tiene
    # que estar en el camino también cuando quien carga es un test.
    if str(HERRAMIENTAS) not in sys.path:
        sys.path.insert(0, str(HERRAMIENTAS))
    spec = importlib.util.spec_from_file_location(nombre.replace("-", "_"), ruta)
    if spec is None or spec.loader is None:
        raise ImportError(f"No se puede cargar {ruta}")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    _cargadas[nombre] = modulo
    return modulo


# --- el área de lectura ------------------------------------------------------
#
# Lo que hay en la carpeta de un paquete no es todo recaudo. `db/` guarda lo que
# produce el análisis, y `Fuera del análisis/` lo que `apartar-sobrantes.py` sacó
# del medio —duplicados exactos y hojas en blanco— conservando adentro la ruta
# original. Ninguna de las dos es área de lectura: sus archivos no se cuentan,
# no se renderizan, no se hashean y ningún lector los nombra. Toda herramienta que
# recorra el paquete pregunta acá, en vez de repetir «¿empieza con db/?».

CARPETA_APARTADOS = "Fuera del análisis"
REGISTRO_APARTADOS = "apartados.json"
LEEME_APARTADOS = "LEEME.txt"


def en_area_de_lectura(ruta: pathlib.PurePath | str) -> bool:
    """Si una ruta relativa a la raíz del paquete es de donde se lee.

    Falso para todo lo que cuelga de `db/` o de `Fuera del análisis/`.
    """
    partes = pathlib.PurePosixPath(str(ruta).replace("\\", "/")).parts
    return not partes or partes[0] not in ("db", CARPETA_APARTADOS)


def esta_apartado(ruta: pathlib.PurePath | str) -> bool:
    """Si una ruta relativa a la raíz del paquete está en `Fuera del análisis/`."""
    partes = pathlib.PurePosixPath(str(ruta).replace("\\", "/")).parts
    return bool(partes) and partes[0] == CARPETA_APARTADOS


def ruta_original(ruta: str) -> str:
    """La ruta de antes de apartarse: `Fuera del análisis/95/a.jpg` -> `95/a.jpg`; las demás, igual."""
    r = str(ruta).replace("\\", "/")
    return r.split("/", 1)[1] if esta_apartado(r) and "/" in r else r


def archivos_de_documento(doc: dict) -> list[str]:
    """Las rutas (originales, sin repetir) de todos los archivos de todas las versiones de un documento de la ficha."""
    out: list[str] = []
    for ver in (doc or {}).get("versiones") or []:
        for a in (ver.get("archivos") or []) if isinstance(ver, dict) else []:
            r = ruta_original(a["ruta"]) if isinstance(a, dict) and a.get("ruta") else None
            if r and r not in out:
                out.append(r)
    return out


def leer_apartados(raiz: pathlib.Path | str) -> list[dict]:
    """Los renglones de `Fuera del análisis/apartados.json`; [] si no hay registro."""
    p = pathlib.Path(raiz) / CARPETA_APARTADOS / REGISTRO_APARTADOS
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = d.get("apartados") if isinstance(d, dict) else None
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def rutas_apartadas(raiz: pathlib.Path | str) -> set[str]:
    """Las rutas ORIGINALES de lo apartado: lo que un fragmento puede seguir nombrando."""
    return {x["ruta_original"] for x in leer_apartados(raiz) if x.get("ruta_original")}


# --- lo que tocó la analista -----------------------------------------------
#
# El plugin propone y la analista decide. Lo que ella decidió en el visor no se
# regenera desde ningún fragmento, así que ningún script que vuelva a fundir una
# ficha lo puede pisar. Las marcas son las que deja el visor y documenta
# `referencia/ficha-json.md`; están acá para que los fusionadores y
# `estado-paquete.py` lean lo mismo.


def campo_con_trabajo(campo: dict | None) -> bool:
    """Si un `campos_analista.<id>` tiene algo que puso la analista.

    Cargó el dato de GAPEV/SIGB, dijo si cumple, o dejó un comentario. Un campo
    recién armado por `preevaluar.py` —etiqueta, sistema, `cargado: false`— no.
    """
    if not isinstance(campo, dict):
        return False
    return (
        bool(campo.get("cargado"))
        or campo.get("conforme") is not None
        or bool(str(campo.get("comentario") or "").strip())
    )


def lo_decidio_la_analista(control: dict | None, campo: dict | None = None) -> str | None:
    """Por qué un control lleva una decisión de la analista, o None.

    - `veredicto_analista.conforme`: dijo si cumple un control que la regla no cerró;
    - `decision_analista`: aceptó, editó o descartó el texto de la observación;
    - `observacion.enviada`: la observación ya le llegó a la cooperativa;
    - `campos_analista.<id>` cargado y con `conforme`: trajo el dato y dijo si cumple.
    """
    if not isinstance(control, dict):
        return None
    veredicto = control.get("veredicto_analista") or {}
    if veredicto.get("conforme") is not None:
        return "la analista dijo si cumple"
    accion = (control.get("decision_analista") or {}).get("accion")
    if accion:
        return f"la analista dejó la observación {accion}"
    enviada = (control.get("observacion") or {}).get("enviada")
    if enviada:
        return f"la observación se envió el {enviada}"
    if isinstance(campo, dict) and campo.get("cargado") and campo.get("conforme") is not None:
        return f"la analista cargó el dato de {campo.get('sistema') or 'otro sistema'} y dijo si cumple"
    return None


def con_lo_del_catalogo(control: dict, cat: dict | None) -> dict:
    """Una copia de `control` con `efecto` y `decide` tomados del catálogo.

    Un control que decidió la analista se congela en lo suyo —el estado, la
    observación, su decisión—, pero `efecto` y `decide` no son de ella ni del
    agente: son del catálogo. Si el catálogo los cambió después, la ficha tiene
    que decir los de hoy, o `validar.py` la da por inválida.
    """
    out = dict(control)
    if cat:
        out["efecto"] = cat.get("efecto")
        out["decide"] = cat.get("decide")
    return out


def marcas_de_la_ficha(ficha: dict) -> dict:
    """Lo que la analista decidió sobre la ficha entera, y que ningún fragmento regenera.

    - `observaciones_libres`: las escribe ella en el visor porque ningún control
      las produjo, y llevan `enviada` cuando ya le llegaron a la cooperativa;
    - `estado.resultado: anulado`: el único resultado que se pone a mano. Los
      otros —`ok`, `observado`, `detenido`— el visor los recalcula de los
      controles cada vez que abre la ficha, así que conservarlos sería
      conservar una cuenta hecha sobre la lectura anterior.
    """
    out: dict = {}
    libres = [o for o in (ficha.get("observaciones_libres") or []) if isinstance(o, dict)]
    if libres:
        out["observaciones_libres"] = libres
    if (ficha.get("estado") or {}).get("resultado") == "anulado":
        out["resultado"] = "anulado"
    return out


def ficha_evaluada(ficha: dict) -> bool:
    """Si a la ficha ya la fundió un evaluador.

    No alcanza con que tenga controles: una ficha re-extraída con `--forzar`
    conserva los que decidió la analista y nada más, y esa todavía hay que
    evaluarla.
    """
    campos = ficha.get("campos_analista") or {}
    return any(lo_decidio_la_analista(c, campos.get(cid)) is None for cid, c in (ficha.get("controles") or {}).items())


# --- lo que se fundió en cada ficha ------------------------------------------
#
# Una ficha se arma en dos pasos: `fusionar-extraido.py` funde lo que leyó el
# lector y `fusionar-evaluado.py` le suma la ronda de evaluación —el
# `mecanico.json` de `preevaluar.py` y el `juicio.json` del agente—. Si faltaba
# fundir algo, o si un juicio era de la lectura que tiene la ficha, se decidía
# comparando fechas de archivo: una copia sin preservarlas lo daba vuelta y
# mandaba a `--forzar`, y un juicio hecho sobre la lectura anterior se fundía
# igual.
#
# Ahora se compara CONTENIDO. Cada fusionador deja en
# `db/evaluado/<unidad>/fundido.json` la huella de lo que fundió:
#
#   lectura   la de los fragmentos de `db/extraido/<unidad>/` que están en la
#             ficha (la escribe `fusionar-extraido.py`);
#   juicio    la del `juicio.json` que está en la ficha, o null si la ficha
#             todavía no tiene ninguno (la escribe `fusionar-evaluado.py`).
#
# Vive en `db/evaluado/` y no al lado de los fragmentos porque ahí todo `*.json`
# se toma por un fragmento, ni suelto en `db/` porque ahí todo `*.json` se toma
# por una ficha; y se archiva con el resto de la corrida en
# `preparar-paquete.py --rehacer`. La ficha no lo lleva: su esquema no tiene
# dónde, y no hace falta que lo tenga.

FUNDIDO = "fundido.json"

# Sin huella —fichas fundidas antes de que existiera `fundido.json`— se sigue
# mirando la fecha, pero con margen: una copia deja todos los archivos de `db/`
# a segundos unos de otros, y una relectura de verdad llega horas después de
# fundir. Diez minutos no los cruza una copia.
TOLERANCIA_COPIA = 600


def huella(obj) -> str:
    """Huella del CONTENIDO de un objeto JSON: no cambia con el formato ni con la fecha del archivo."""
    texto = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:16]


def huella_lectura(db: pathlib.Path, unidad: str) -> str | None:
    """Huella de lo que leyeron los lectores de una unidad, o None si no leyó nadie.

    Es la de todos sus fragmentos juntos, `{nombre de archivo: contenido}`: la
    misma que calcula `fusionar-extraido.py` sobre lo que funde.
    """
    carpeta = pathlib.Path(db) / "extraido" / unidad
    archivos = sorted(carpeta.glob("*.json")) if carpeta.is_dir() else []
    if not archivos:
        return None
    fragmentos: dict = {}
    for p in archivos:
        try:
            fragmentos[p.name] = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            # Un fragmento roto también es contenido: si lo arreglan, cambia.
            fragmentos[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            fragmentos[p.name] = None
    return huella(fragmentos)


def leer_fundido(db: pathlib.Path, unidad: str) -> dict:
    """Lo que dice `fundido.json` de una unidad; {} si no hay (ficha de antes de que existiera)."""
    p = pathlib.Path(db) / "evaluado" / unidad / FUNDIDO
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def anotar_fundido(db: pathlib.Path, unidad: str, **campos) -> None:
    """Suma `campos` a `fundido.json` de la unidad, con la fecha."""
    p = pathlib.Path(db) / "evaluado" / unidad / FUNDIDO
    d = leer_fundido(db, unidad)
    d.update(campos)
    d["fecha"] = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def version_vigente() -> str:
    """La versión vigente del esquema de ficha: el destino de la última migración.

    No hay una constante que pueda quedar atrás: se lee de los nombres de
    `esquema/migraciones/<desde>-a-<hasta>.py`.
    """
    destinos = [
        p.stem.split("-a-")[-1] for p in (PLUGIN / "esquema/migraciones").glob("*-a-*.py") if not p.name.startswith("_")
    ]
    if not destinos:
        return "1.0"
    return max(destinos, key=lambda v: tuple(int(x) for x in v.split(".")))
