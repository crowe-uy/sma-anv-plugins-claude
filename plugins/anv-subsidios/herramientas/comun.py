"""Lo que comparten las herramientas, en un solo lugar.

Los scripts de esta carpeta llevan guión en el nombre (`estado-paquete.py`),
así que `import` no los alcanza. Antes cada uno traía su propia copia del
cargador; ahora todos llaman a `cargar_herramienta`.

Y las marcas de lo que tocó la analista, que tienen que leer igual los dos
fusionadores y `estado-paquete.py`: las de cada control y las de la ficha
entera.
"""

from __future__ import annotations

import importlib.util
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
    return (bool(campo.get("cargado")) or campo.get("conforme") is not None
            or bool(str(campo.get("comentario") or "").strip()))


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
    return any(lo_decidio_la_analista(c, campos.get(cid)) is None
               for cid, c in (ficha.get("controles") or {}).items())
