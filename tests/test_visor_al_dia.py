"""El visor se regenera cuando las fichas cambiaron, y una ficha nueva nace en la versión vigente."""

from __future__ import annotations

import os

import comun


def _paquete(tmp_path):
    (tmp_path / "db").mkdir()
    ficha = tmp_path / "db" / "socio-01.json"
    ficha.write_text("{}", encoding="utf-8")
    visor = tmp_path / "db" / "index.html"
    visor.write_text("<html></html>", encoding="utf-8")
    return ficha, visor


def test_un_visor_mas_nuevo_que_las_fichas_no_se_regenera(herramienta, tmp_path) -> None:
    ficha, visor = _paquete(tmp_path)
    os.utime(ficha, (1_000, 1_000))
    os.utime(visor, (2_000, 2_000))
    assert not herramienta("abrir-paquete").hay_que_regenerar(visor)


def test_guardar_una_ficha_deja_viejo_al_visor(herramienta, tmp_path) -> None:
    ficha, visor = _paquete(tmp_path)
    os.utime(visor, (1_000, 1_000))
    os.utime(ficha, (2_000, 2_000))
    ap = herramienta("abrir-paquete")
    assert ap.hay_que_regenerar(visor)
    assert ap.hay_que_regenerar(tmp_path / "index-anterior.html"), "el visor que todavía no existe también"


def test_sin_fichas_no_hay_nada_que_regenerar(herramienta, tmp_path) -> None:
    (tmp_path / "db").mkdir()
    visor = tmp_path / "db" / "index.html"
    visor.write_text("<html></html>", encoding="utf-8")
    assert not herramienta("abrir-paquete").hay_que_regenerar(visor)


def test_un_index_suelto_no_es_un_visor_del_paquete(herramienta, tmp_path) -> None:
    ap = herramienta("abrir-paquete")
    assert ap.paquete_de(tmp_path / "db" / "index.html") == tmp_path
    assert ap.paquete_de(tmp_path / "index-anterior.html") == tmp_path
    assert ap.paquete_de(tmp_path / "index.html") is None
    assert not ap.hay_que_regenerar(tmp_path / "index.html")


def test_la_version_vigente_es_el_destino_de_la_ultima_migracion(plugin) -> None:
    destinos = [p.stem.split("-a-")[-1] for p in (plugin / "esquema/migraciones").glob("*-a-*.py")]
    assert comun.version_vigente() in destinos
    assert all(tuple(map(int, comun.version_vigente().split("."))) >= tuple(map(int, d.split("."))) for d in destinos)


def test_fusionar_extraido_no_tiene_la_version_escrita(plugin) -> None:
    fuente = (plugin / "herramientas/fusionar-extraido.py").read_text(encoding="utf-8")
    assert '"schema_version": version_vigente()' in fuente
