"""Qué decide `estado-paquete.py`, sobre paquetes sintéticos armados en el momento."""

from __future__ import annotations

import json
import os
import pathlib

import pytest

IDENT = {"cooperativa": "COOPERATIVA EJEMPLO (DEPARTAMENTO)", "departamento": "DEPARTAMENTO",
         "regimen": "propietarios", "mes_carga": "2026-12", "fecha_solicitud": "2026-11-20"}


@pytest.fixture(scope="module")
def ep(herramienta):
    return herramienta("estado-paquete")


@pytest.fixture(scope="module")
def catalogo(herramienta) -> dict:
    return herramienta("validar").CATALOGO


def ficha(catalogo: dict, unidad: str, sin: tuple[str, ...] = (), evaluada: bool = True) -> dict:
    """Una ficha mínima que valida: todos los controles del nivel, en revisión."""
    nivel = "C" if unidad == "cooperativa" else "S"
    ident = dict(IDENT, **({} if nivel == "C" else {"socio": int(unidad.split("-")[1])}))
    controles = {cid: {"estado": "revision_humana", "efecto": c.get("efecto"),
                       "decide": c.get("decide"), "hallazgo": "Sintético."}
                 for cid, c in catalogo.items() if cid.startswith(nivel) and cid not in sin}
    return {"schema_version": "1.2", "tipo": "cooperativa" if nivel == "C" else "socio",
            "generado": "2026-12-01T00:00:00Z", "actualizado": "2026-12-01T00:00:00Z",
            "identificacion": ident, "estado": {"resultado": "en_analisis", "ronda": 1},
            "documentos": {}, "controles": controles if evaluada else {}}


def escribir(ruta: pathlib.Path, datos: dict, mtime: float | None = None) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos), encoding="utf-8")
    if mtime is not None:
        os.utime(ruta, (mtime, mtime))


def paquete(tmp_path: pathlib.Path, ident: dict | None = None, leidas: tuple[str, ...] = ()) -> pathlib.Path:
    """`db/paquete.json` con un socio, y la lectura hecha de las unidades que se pidan."""
    escribir(tmp_path / "db/paquete.json",
             {"identificacion": IDENT if ident is None else ident, "inventario": {"socios": [99]}})
    for u in leidas:
        escribir(tmp_path / f"db/extraido/{u}/lectura.json", {"documentos": {}, "diferidos": []}, 1000)
    return tmp_path


def test_un_aviso_no_deja_la_ficha_sin_terminar(ep, catalogo, tmp_path) -> None:
    raiz = paquete(tmp_path, leidas=("cooperativa", "socio-99"))
    escribir(raiz / "db/cooperativa.json", ficha(catalogo, "cooperativa"), 2000)
    # S31 llegó al catálogo después: la ficha no lo trae y eso es un aviso.
    escribir(raiz / "db/socio-99.json", ficha(catalogo, "socio-99", sin=("S31",)), 2000)
    escribir(raiz / "db/manifiesto.json", {"archivos": []}, 2000)
    (raiz / "index.html").write_text("", encoding="utf-8")
    e = ep.estado(raiz)
    assert e["socios"]["hechos"] == [99]
    assert e["socios"]["con_avisos"] == [99]
    assert not e["socios"]["invalidos"]
    assert e["siguiente"] == "nada: el paquete está completo"


def test_falta_fundir_el_juicio(ep, catalogo, tmp_path) -> None:
    raiz = paquete(tmp_path, leidas=("cooperativa", "socio-99"))
    escribir(raiz / "db/cooperativa.json", ficha(catalogo, "cooperativa"), 2000)
    escribir(raiz / "db/socio-99.json", ficha(catalogo, "socio-99", evaluada=False), 2000)
    escribir(raiz / "db/evaluado/socio-99/juicio.json", {"controles": {}}, 3000)
    e = ep.estado(raiz)
    assert e["falta_fundir"]["evaluacion"] == ["socio-99"]
    assert e["siguiente"].startswith("falta fundir")
    assert "fusionar-evaluado.py" in e["siguiente"]


def test_falta_fundir_la_lectura(ep, catalogo, tmp_path) -> None:
    raiz = paquete(tmp_path, leidas=("cooperativa", "socio-99"))
    escribir(raiz / "db/cooperativa.json", ficha(catalogo, "cooperativa"), 2000)
    escribir(raiz / "db/socio-99.json", ficha(catalogo, "socio-99", evaluada=False), 500)
    e = ep.estado(raiz)
    assert e["falta_fundir"]["extraccion"] == ["socio-99"]
    assert e["siguiente"].startswith("falta fundir")


def test_lo_leido_sin_ficha_se_funde(ep, tmp_path) -> None:
    raiz = paquete(tmp_path, leidas=("cooperativa", "socio-99"))
    e = ep.estado(raiz)
    assert e["falta_fundir"]["lectura"] == ["cooperativa", "socio-99"]
    assert e["siguiente"].startswith("fundir lo leído de 2 unidad(es)")


def test_la_fecha_no_frena_la_lectura(ep, tmp_path) -> None:
    sin_fecha = {k: v for k, v in IDENT.items() if k != "fecha_solicitud"}
    e = ep.estado(paquete(tmp_path, ident=sin_fecha))
    assert e["siguiente"].startswith("leer 2 unidad(es)")
    assert "pedirle a la analista: fecha_solicitud" in e["siguiente"]


def test_la_fecha_bloquea_al_fundir(ep, tmp_path) -> None:
    sin_fecha = {k: v for k, v in IDENT.items() if k != "fecha_solicitud"}
    e = ep.estado(paquete(tmp_path, ident=sin_fecha, leidas=("cooperativa", "socio-99")))
    assert e["siguiente"].startswith("pedirle a la analista: fecha_solicitud")


def test_solo_lo_de_la_analista_no_es_una_ficha_evaluada(ep, catalogo, tmp_path) -> None:
    raiz = paquete(tmp_path, leidas=("cooperativa", "socio-99"))
    escribir(raiz / "db/cooperativa.json", ficha(catalogo, "cooperativa"), 2000)
    escribir(raiz / "db/manifiesto.json", {"archivos": []}, 2000)
    reextraida = ficha(catalogo, "socio-99", evaluada=False)
    reextraida["controles"] = {"S21": {"estado": "cumple", "efecto": catalogo["S21"].get("efecto"),
                                       "decide": catalogo["S21"].get("decide"), "hallazgo": "Lo vio.",
                                       "veredicto_analista": {"conforme": True}}}
    escribir(raiz / "db/socio-99.json", reextraida, 2000)
    e = ep.estado(raiz)
    assert e["socios"]["extraidos"] == [99]
    assert e["siguiente"].startswith("evaluar 1 socio(s) ya extraído(s)")
