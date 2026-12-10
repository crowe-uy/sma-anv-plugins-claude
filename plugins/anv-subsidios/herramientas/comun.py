"""Lo que comparten las herramientas, en un solo lugar.

Los scripts de esta carpeta llevan guión en el nombre (`estado-paquete.py`),
así que `import` no los alcanza. Antes cada uno traía su propia copia del
cargador; ahora todos llaman a `cargar_herramienta`.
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
