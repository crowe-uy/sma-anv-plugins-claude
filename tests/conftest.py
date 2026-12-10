"""Lo que comparten los tests.

Los datos de prueba son siempre sintéticos o salen de
`referencia/ejemplo-socio.json`, que está anonimizado. Nunca de `casos/`.
"""

from __future__ import annotations

import pathlib
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins/anv-subsidios"
HERRAMIENTAS = PLUGIN / "herramientas"

# `comun` y `publicar` se importan por nombre.
for carpeta in (HERRAMIENTAS, REPO):
    if str(carpeta) not in sys.path:
        sys.path.insert(0, str(carpeta))


@pytest.fixture(scope="session")
def plugin() -> pathlib.Path:
    """La carpeta del plugin."""
    return PLUGIN


@pytest.fixture(scope="session")
def herramienta():
    """Carga un script de `herramientas/` como módulo: `herramienta("validar")`."""
    from comun import cargar_herramienta

    return cargar_herramienta
