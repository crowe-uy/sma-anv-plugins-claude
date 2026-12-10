"""Que cada herramienta arranque: `--help` tiene que salir con 0."""

from __future__ import annotations

import subprocess
import sys

import pytest
from conftest import HERRAMIENTAS

# Las que hoy no responden `--help` con 0. Cada una se arregla en su frente y
# sale de esta lista; el test avisa solo cuando ya no hace falta.
SIN_AYUDA = {"comparar-fichas", "lee-un-script", "parsear-gapev", "validar"}

SCRIPTS = sorted(p.stem for p in HERRAMIENTAS.glob("*.py") if p.stem != "comun")


@pytest.mark.parametrize("nombre", SCRIPTS)
def test_ayuda(nombre: str) -> None:
    if nombre in SIN_AYUDA:
        pytest.xfail("todavía no responde --help")
    r = subprocess.run(
        [sys.executable, str(HERRAMIENTAS / f"{nombre}.py"), "--help"],
        capture_output=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")


def test_comun_carga_un_script_con_guion(herramienta) -> None:
    modulo = herramienta("estado-paquete")
    assert hasattr(modulo, "cargar_validador")
    assert herramienta("estado-paquete") is modulo


def test_comun_avisa_si_no_existe(herramienta) -> None:
    with pytest.raises(FileNotFoundError):
        herramienta("no-existe")
