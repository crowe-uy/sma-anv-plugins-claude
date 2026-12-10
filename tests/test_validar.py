"""`validar.py` sobre lo que escribe el lector, con el paquete todavía sin fecha."""

from __future__ import annotations

import pathlib

import pytest
import sintetico as s


@pytest.mark.parametrize("falta", [("fecha_solicitud",), ("mes_carga",), ("fecha_solicitud", "mes_carga")])
def test_sin_fecha_el_lector_puede_validar_su_fragmento(tmp_path: pathlib.Path, falta: tuple[str, ...]) -> None:
    # La fecha se le pide a la analista en paralelo con la lectura: que todavía
    # no esté no es un error del fragmento, y el lector no tiene cómo corregirlo.
    raiz = s.paquete(tmp_path, ident={k: v for k, v in s.IDENT.items() if k not in falta})
    s.leido(raiz, "socio-99", s.lectura_f21())
    r = s.correr("validar", "--extraccion", "-v", str(raiz / "db/extraido/socio-99/lectura.json"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "✓ lectura.json" in r.stdout
    # Se dice, como nota: no es del fragmento, pero tampoco se calla.
    assert all(k in r.stdout for k in falta)


def test_un_fragmento_con_otro_problema_sigue_fallando(tmp_path: pathlib.Path) -> None:
    raiz = s.paquete(tmp_path, ident={k: v for k, v in s.IDENT.items() if k != "fecha_solicitud"})
    lectura = s.lectura_f21()
    s.leido(raiz, "socio-99", lectura)
    lectura["documentos"]["f21"]["versiones"][0]["datos"]["egresos"]["confianza"] = 0.5   # sin motivo_baja
    s.escribir(raiz / "db/extraido/socio-99/lectura.json", lectura)
    r = s.correr("validar", "--extraccion", str(raiz / "db/extraido/socio-99/lectura.json"))
    assert r.returncode == 1
    assert "motivo_baja" in r.stdout
    assert "fecha_solicitud" not in r.stdout


def test_una_ficha_sin_fecha_sigue_sin_validar(tmp_path: pathlib.Path) -> None:
    # Lo que se afloja es para el fragmento. La ficha sí tiene que traerla.
    f = s.ficha({}, "socio-99", evaluada=False)
    del f["identificacion"]["fecha_solicitud"]
    s.escribir(tmp_path / "db/socio-99.json", f)
    r = s.correr("validar", "--extraccion", str(tmp_path / "db/socio-99.json"))
    assert r.returncode == 1
    assert "fecha_solicitud" in r.stdout
