"""Qué decide `estado-paquete.py`, sobre paquetes sintéticos armados en el momento."""

from __future__ import annotations

import pathlib

import pytest
import sintetico as s
from sintetico import IDENT, escribir, ficha, mecanico_de, paquete

COMPLETO = "nada: el paquete está completo"


@pytest.fixture(scope="module")
def ep(herramienta):
    return herramienta("estado-paquete")


@pytest.fixture(scope="module")
def val(herramienta):
    return herramienta("validar")


@pytest.fixture(scope="module")
def catalogo(val) -> dict:
    return val.CATALOGO


def terminado(raiz: pathlib.Path, catalogo: dict, socio: dict | None = None) -> pathlib.Path:
    """Cabezal y socio evaluados enteros, el manifiesto y el visor."""
    escribir(raiz / "db/cooperativa.json", ficha(catalogo, "cooperativa"), 2000)
    escribir(raiz / "db/socio-99.json", socio or ficha(catalogo, "socio-99"), 2000)
    escribir(raiz / "db/manifiesto.json", {"archivos": []}, 2000)
    (raiz / "index.html").write_text("", encoding="utf-8")
    return raiz


def test_un_aviso_no_deja_la_ficha_sin_terminar(ep, catalogo, tmp_path) -> None:
    raiz = paquete(tmp_path, leidas=("cooperativa", "socio-99"))
    socio = ficha(catalogo, "socio-99")
    socio["controles"]["S04"]["hallazgo"] = ""          # un aviso, no un problema
    terminado(raiz, catalogo, socio)
    e = ep.estado(raiz)
    assert e["socios"]["hechos"] == [99]
    assert e["socios"]["con_avisos"] == [99]
    assert not e["socios"]["invalidos"]
    assert e["siguiente"] == COMPLETO


# --- 1 · nunca «completo» con controles aplicables sin evaluar ---------------

def test_un_cabezal_con_un_control_de_veinte_no_esta_completo(ep, catalogo, tmp_path) -> None:
    raiz = paquete(tmp_path, leidas=("cooperativa", "socio-99"))
    # C03 y no C01: C01 y C02 están retirados y no cuentan como control aplicable.
    solo_c01 = tuple(c for c in catalogo if c.startswith("C") and c != "C03")
    solo_s01 = tuple(c for c in catalogo if c.startswith("S") and c != "S01")
    terminado(raiz, catalogo, ficha(catalogo, "socio-99", sin=solo_s01))
    escribir(raiz / "db/cooperativa.json", ficha(catalogo, "cooperativa", sin=solo_c01), 2000)
    e = ep.estado(raiz)
    assert e["siguiente"] != COMPLETO
    assert e["socios"]["hechos"] == []
    assert "C04" in e["siguiente"] and "S02" in e["siguiente"]


def test_una_evaluacion_a_medias_manda_a_evaluar(ep, catalogo, tmp_path) -> None:
    # El juicio no trajo S04-S06, que la ronda le había dejado al agente.
    raiz = paquete(tmp_path, leidas=("cooperativa", "socio-99"))
    terminado(raiz, catalogo, ficha(catalogo, "socio-99", sin=("S04", "S05", "S06")))
    escribir(raiz / "db/evaluado/socio-99/mecanico.json", mecanico_de(catalogo, "socio-99"), 1500)
    e = ep.estado(raiz)
    assert e["socios"]["a_medias"] == {99: ["S04", "S05", "S06"]}
    assert e["socios"]["hechos"] == []
    assert e["siguiente"].startswith("evaluar 1 socio(s)")
    assert "--solo" not in e["siguiente"]


def test_lo_que_el_catalogo_sumo_despues_se_evalua_solo(ep, catalogo, tmp_path) -> None:
    # Se evaluó entera, y después el catálogo sumó S31: la ronda no lo conocía.
    raiz = paquete(tmp_path, leidas=("cooperativa", "socio-99"))
    terminado(raiz, catalogo, ficha(catalogo, "socio-99", sin=("S31",)))
    escribir(raiz / "db/evaluado/socio-99/mecanico.json",
             mecanico_de(catalogo, "socio-99", sin=("S31",)), 1500)
    e = ep.estado(raiz)
    assert e["socios"]["catalogo_nuevo"] == {99: ["S31"]}
    assert e["socios"]["hechos"] == []
    assert e["siguiente"] != COMPLETO
    assert "S31" in e["siguiente"] and "--solo S31" in e["siguiente"]


def test_sin_mecanico_lo_que_falta_es_del_catalogo(ep, catalogo, tmp_path) -> None:
    # Fichas de antes de `db/evaluado/`: no hay ronda que diga qué abarcó.
    raiz = paquete(tmp_path, leidas=("cooperativa", "socio-99"))
    terminado(raiz, catalogo, ficha(catalogo, "socio-99", sin=("S31",)))
    e = ep.estado(raiz)
    assert e["socios"]["catalogo_nuevo"] == {99: ["S31"]}
    assert "--solo S31" in e["siguiente"]


def test_el_cabezal_tambien(ep, catalogo, tmp_path) -> None:
    raiz = paquete(tmp_path, leidas=("cooperativa", "socio-99"))
    terminado(raiz, catalogo)
    escribir(raiz / "db/cooperativa.json", ficha(catalogo, "cooperativa", sin=("C25",)), 2000)
    escribir(raiz / "db/evaluado/cooperativa/mecanico.json",
             mecanico_de(catalogo, "cooperativa", sin=("C25",)), 1500)
    e = ep.estado(raiz)
    assert e["cabezal"]["catalogo_nuevo"] == ["C25"]
    assert "cooperativa" in e["siguiente"] and "--solo C25" in e["siguiente"]


def test_evaluar_solo_lo_nuevo_de_punta_a_punta(ep, val, tmp_path) -> None:
    raiz = s.analizado(tmp_path)
    assert ep.estado(raiz)["siguiente"] == COMPLETO
    # Lo que habría quedado si S31 hubiera llegado al catálogo después.
    ficha_p = raiz / "db/socio-99.json"
    vieja = s.leer(ficha_p)
    del vieja["controles"]["S31"]
    vieja["controles"]["S04"]["hallazgo"] = "Lo que dijo la ronda anterior."
    s.escribir(ficha_p, vieja)
    mec_p = raiz / "db/evaluado/socio-99/mecanico.json"
    mec = s.leer(mec_p)
    mec["controles"].pop("S31", None)
    mec["para_el_agente"] = [c for c in mec["para_el_agente"] if c != "S31"]
    s.escribir(mec_p, mec)
    assert s.correr("generar-ficha", str(raiz)).returncode == 0
    e = ep.estado(raiz)
    assert e["socios"]["catalogo_nuevo"] == {99: ["S31"]}

    # Lo que manda hacer: preevaluar sólo eso, el agente, y fundir.
    r = s.correr("preevaluar", str(raiz), "--unidad", "socio-99", "--solo", "S31", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    assert s.leer(mec_p)["para_el_agente"] == ["S31"]
    s.juicio_del_agente(raiz, "socio-99", hallazgo="Lo nuevo.")
    r = s.correr("fusionar-evaluado", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr

    escrita = s.leer(ficha_p)
    assert escrita["controles"]["S31"]["hallazgo"] == "Lo nuevo."
    # El resto quedó como estaba: no se rehízo la unidad.
    assert escrita["controles"]["S04"]["hallazgo"] == "Lo que dijo la ronda anterior."
    assert set(escrita["controles"]) == set(vieja["controles"]) | {"S31"}
    problemas, avisos, _ = val.validar(str(ficha_p))
    assert problemas + avisos == []
    assert s.correr("generar-ficha", str(raiz)).returncode == 0
    assert ep.estado(raiz)["siguiente"] == COMPLETO


# --- lo que ya estaba --------------------------------------------------------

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
    # Sin `fundido.json` se mira la fecha, y una relectura llega horas después.
    escribir(raiz / "db/extraido/socio-99/lectura.json", {"documentos": {}, "diferidos": []}, 50_000)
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
