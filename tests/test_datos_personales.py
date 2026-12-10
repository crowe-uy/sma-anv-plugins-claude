"""Las dos barreras de datos personales: el anonimizador y la guarda.

Las cédulas y los nombres de acá son inventados.
"""

from __future__ import annotations

import json

import publicar

# Se arma en partes para que la guarda no la encuentre en ESTE archivo: es
# justamente la que tiene que cazar cuando aparece en uno publicado.
CEDULA_INVENTADA = "-".join(["4.555.666", "7"])


def _contexto(tokens: set[str]) -> dict:
    return {"ci": {}, "nom": {}, "orden": sorted(tokens, key=len, reverse=True)}


def test_anonimizar_enmascara_valores(herramienta) -> None:
    gf = herramienta("generar-ficha")
    ficha = {"nombre": "Fulana Mengana", "nota": f"Fulana presentó la cédula {CEDULA_INVENTADA}"}
    tokens: set[str] = set()
    gf.recolectar_nombres(ficha, tokens)
    salida = json.dumps(gf.anonimizar(ficha, _contexto(tokens)), ensure_ascii=False)
    assert "Fulana" not in salida
    assert "Mengana" not in salida
    assert CEDULA_INVENTADA not in salida


def test_anonimizar_enmascara_claves_armadas_con_datos(herramienta) -> None:
    gf = herramienta("generar-ficha")
    ficha = {"nombre": "Fulana Mengana", "por_integrante": {"Fulana": {"meses": 3}, CEDULA_INVENTADA: {"meses": 1}}}
    tokens: set[str] = set()
    gf.recolectar_nombres(ficha, tokens)
    salida = gf.anonimizar(ficha, _contexto(tokens))
    claves = set(salida["por_integrante"])
    assert "Fulana" not in claves
    assert CEDULA_INVENTADA not in claves
    assert len(claves) == 2, "dos integrantes distintos no pueden fundirse en una clave"


def test_anonimizar_no_toca_las_claves_del_esquema(herramienta) -> None:
    gf = herramienta("generar-ficha")
    # «Sol» es un nombre y también el arranque de `solicitud`.
    ficha = {"nombre": "Sol", "solicitud": {"S01": 1, "f21.nucleo": 2, "fecha_solicitud": "2026-01-01"}}
    tokens: set[str] = set()
    gf.recolectar_nombres(ficha, tokens)
    salida = gf.anonimizar(ficha, _contexto(tokens))
    assert set(salida) == {"nombre", "solicitud"}
    assert set(salida["solicitud"]) == {"S01", "f21.nucleo", "fecha_solicitud"}


def test_la_guarda_ve_una_cedula_usada_como_clave(tmp_path) -> None:
    archivo = tmp_path / "ficha.json"
    archivo.write_text(json.dumps({CEDULA_INVENTADA: {"meses": 3}}), encoding="utf-8")
    assert publicar.revisar(archivo)


def test_la_guarda_deja_pasar_las_cedulas_del_ejemplo(tmp_path) -> None:
    archivo = tmp_path / "ficha.json"
    archivo.write_text(json.dumps({"ci": "1.234.567-0"}), encoding="utf-8")
    assert publicar.revisar(archivo) == []


def test_el_ejemplo_publicado_pasa_la_guarda(plugin) -> None:
    assert publicar.revisar(plugin / "referencia/ejemplo-socio.json") == []
