"""Que un juicio se funda sólo sobre la lectura en que se hizo, y que el estado no dé vueltas.

Una «ronda» es lo que abre `preevaluar.py` y cierra `fusionar-evaluado.py`:
`mecanico.json` y el `juicio.json` del agente. La ronda dice sobre qué lectura
se hizo con una huella del contenido, no con la fecha de los archivos.
"""

from __future__ import annotations

import json
import os
import pathlib

import pytest
import sintetico as s
from comun import cargar_herramienta, huella_lectura

COMPLETO = "nada: el paquete está completo"
EP = cargar_herramienta("estado-paquete")
FE = cargar_herramienta("fusionar-evaluado")
VAL = cargar_herramienta("validar")


def valida(ficha: pathlib.Path) -> list[str]:
    """Problemas y avisos de una ficha evaluada."""
    problemas, avisos, _ = VAL.validar(str(ficha))
    return problemas + avisos


def siguiente(raiz: pathlib.Path) -> str:
    return EP.estado(raiz)["siguiente"]


# --- la huella ---------------------------------------------------------------

def test_la_huella_es_del_contenido(tmp_path: pathlib.Path) -> None:
    raiz = s.paquete_leido(tmp_path)
    db = raiz / "db"
    antes = huella_lectura(db, "socio-99")
    p = db / "extraido/socio-99/lectura.json"
    p.write_text(json.dumps(s.leer(p), indent=4, ensure_ascii=True), encoding="utf-8")
    os.utime(p, (1, 1))
    assert huella_lectura(db, "socio-99") == antes          # otro formato, otra fecha
    s.leido(raiz, "socio-99", s.lectura_f21(total=2000))
    assert huella_lectura(db, "socio-99") != antes          # otro contenido
    assert huella_lectura(db, "socio-7") is None


# --- 3 · una relectura no funde el juicio de la lectura anterior --------------

def test_una_relectura_no_funde_el_juicio_viejo(tmp_path: pathlib.Path) -> None:
    raiz = s.analizado(tmp_path)
    ficha = raiz / "db/socio-99.json"
    assert siguiente(raiz) == COMPLETO

    s.leido(raiz, "socio-99", s.lectura_f21(total=2000))      # llega una lectura nueva
    e = EP.estado(raiz)
    assert e["falta_fundir"]["extraccion"] == ["socio-99"]
    # El camino que recomienda vuelve a evaluar: no funde el juicio que hay.
    assert "preevaluar.py" in e["siguiente"]

    r = s.correr("fusionar-extraido", str(raiz), "--unidad", "socio-99", "--forzar", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    e = EP.estado(raiz)
    assert e["falta_fundir"]["evaluacion"] == []
    assert "socio-99" in e["reevaluar"]
    assert e["siguiente"].startswith("evaluar de nuevo")
    assert e["siguiente"] != COMPLETO

    # Si alguien igual corre el fusionador, no funde veredictos de otra lectura.
    antes = ficha.read_bytes()
    r = s.correr("fusionar-evaluado", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 1
    assert "evaluar de nuevo" in r.stdout
    assert ficha.read_bytes() == antes

    # Lo que manda hacer cierra el ciclo.
    s.evaluar(raiz, "socio-99")
    assert valida(ficha) == []
    assert s.leer(ficha)["documentos"]["f21"]["versiones"][0]["datos"]["egresos"]["valor"]["total"] == 2000
    assert siguiente(raiz).startswith("regenerar el visor")
    assert s.correr("generar-ficha", str(raiz)).returncode == 0
    assert siguiente(raiz) == COMPLETO


def test_preevaluar_otra_vez_no_tira_un_juicio_de_la_misma_lectura(tmp_path: pathlib.Path) -> None:
    # La skill corre `preevaluar.py` para todo el paquete en cada tanda: un
    # juicio todavía sin fundir de la tanda anterior sigue valiendo.
    raiz = s.paquete_leido(tmp_path)
    assert s.correr("fusionar-extraido", str(raiz), "--aplicar").returncode == 0
    assert s.correr("preevaluar", str(raiz), "--aplicar").returncode == 0
    s.juicio_del_agente(raiz, "socio-99")
    assert s.correr("preevaluar", str(raiz), "--aplicar").returncode == 0
    assert EP.estado(raiz)["falta_fundir"]["evaluacion"] == ["socio-99"]
    r = s.correr("fusionar-evaluado", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr


def test_un_juicio_de_antes_de_preevaluar_no_se_funde(tmp_path: pathlib.Path) -> None:
    # Cambió la lectura, se refundió y se volvió a preevaluar, pero el agente
    # todavía no escribió: el juicio que hay es de la ronda anterior.
    raiz = s.analizado(tmp_path)
    s.leido(raiz, "socio-99", s.lectura_f21(total=2000))
    assert s.correr("fusionar-extraido", str(raiz), "--unidad", "socio-99", "--forzar",
                    "--aplicar").returncode == 0
    assert s.correr("preevaluar", str(raiz), "--unidad", "socio-99", "--aplicar").returncode == 0
    carpeta = raiz / "db/evaluado/socio-99"
    assert not (carpeta / "juicio.json").exists()
    assert (carpeta / "juicio-anterior.json").exists()          # apartado, no borrado
    e = EP.estado(raiz)
    assert e["reevaluar"] == {} and e["falta_fundir"]["evaluacion"] == []
    assert e["siguiente"].startswith("evaluar 1 socio(s) ya extraído(s)")
    assert s.correr("fusionar-evaluado", str(raiz), "--unidad", "socio-99", "--aplicar").returncode == 1
    # Aunque el agente llegue a exactamente lo mismo, es de esta ronda y se funde.
    s.escribir(carpeta / "juicio.json", s.leer(carpeta / "juicio-anterior.json"))
    assert EP.estado(raiz)["falta_fundir"]["evaluacion"] == ["socio-99"]
    r = s.correr("fusionar-evaluado", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr


def test_una_ronda_sin_huella_se_mira_por_fecha(tmp_path: pathlib.Path) -> None:
    # Lo que dejó la versión anterior: `mecanico.json` sin `lectura`, y la
    # lectura nueva escrita horas después del juicio.
    catalogo = VAL.CATALOGO
    raiz = s.paquete(tmp_path, leidas=("cooperativa",))
    s.escribir(raiz / "db/cooperativa.json", s.ficha(catalogo, "cooperativa"))
    s.escribir(raiz / "db/manifiesto.json", {"archivos": []})
    s.escribir(raiz / "db/socio-99.json", s.ficha(catalogo, "socio-99"), 20_000)
    s.escribir(raiz / "db/evaluado/socio-99/mecanico.json", s.mecanico_de(catalogo, "socio-99"), 15_000)
    s.escribir(raiz / "db/evaluado/socio-99/juicio.json",
               {"controles": {c: {"estado": "revision_humana", "hallazgo": "Sobre la lectura vieja."}
                              for c in catalogo if c.startswith("S")}}, 15_000)
    s.escribir(raiz / "db/extraido/socio-99/lectura.json", {"documentos": {}, "diferidos": []}, 90_000)
    assert EP.estado(raiz)["falta_fundir"]["extraccion"] == ["socio-99"]
    assert s.correr("fusionar-extraido", str(raiz), "--unidad", "socio-99", "--forzar",
                    "--aplicar").returncode == 0
    e = EP.estado(raiz)
    assert "socio-99" in e["reevaluar"]
    assert e["siguiente"] != COMPLETO


# --- 3 · el visor viejo ------------------------------------------------------

def test_un_visor_mas_viejo_que_una_ficha_no_es_completo(tmp_path: pathlib.Path) -> None:
    raiz = s.analizado(tmp_path)
    ficha = raiz / "db/socio-99.json"
    f = s.leer(ficha)
    f["controles"]["S04"]["hallazgo"] = "Lo cambió alguien después de generar el visor."
    s.escribir(ficha, f)
    e = EP.estado(raiz)
    assert e["visor_al_dia"] is False
    assert e["siguiente"].startswith("regenerar el visor")
    assert s.correr("generar-ficha", str(raiz)).returncode == 0
    assert siguiente(raiz) == COMPLETO


# --- 4 · un juicio que choca no da vueltas -----------------------------------

def test_un_juicio_que_choca_manda_a_evaluar_de_nuevo(tmp_path: pathlib.Path) -> None:
    raiz = s.paquete_leido(tmp_path)
    assert s.correr("fusionar-extraido", str(raiz), "--aplicar").returncode == 0
    s.evaluar(raiz, "cooperativa")
    assert s.correr("preevaluar", str(raiz), "--unidad", "socio-99", "--aplicar").returncode == 0
    mec = s.leer(raiz / "db/evaluado/socio-99/mecanico.json")
    resuelto = sorted(mec["controles"])[0]
    juicio = s.juicio_del_agente(raiz, "socio-99")
    juicio["controles"][resuelto] = {"estado": "revision_humana", "hallazgo": "Lo tocó el agente."}
    s.escribir(raiz / "db/evaluado/socio-99/juicio.json", juicio)

    for _ in range(2):              # antes: «falta fundir», el fusionador no escribe, y otra vez
        e = EP.estado(raiz)
        assert e["falta_fundir"]["evaluacion"] == []
        assert "choca" in e["reevaluar"]["socio-99"]
        assert e["siguiente"].startswith("evaluar de nuevo")
        assert s.correr("fusionar-evaluado", str(raiz), "--unidad", "socio-99",
                        "--aplicar").returncode == 1

    s.evaluar(raiz, "socio-99")     # lo que manda hacer
    assert EP.estado(raiz)["reevaluar"] == {}
    assert valida(raiz / "db/socio-99.json") == []


# --- 10 · un mecanico.json viejo no deja un dato cargado «pendiente» ---------

def cargar_s03(ficha: pathlib.Path) -> None:
    """Lo que hace el visor cuando la analista carga el dato de SIGB y no dice si cumple."""
    f = s.leer(ficha)
    f["campos_analista"]["S03"].update(valor="renovacion", cargado=True, comentario="Lo vi en SIGB.")
    f["controles"]["S03"].update(estado="revision_humana",
                                 hallazgo="Dato cargado por la analista: renovacion. Falta decir si cumple.")
    s.escribir(ficha, f)


def test_mecanico_viejo_y_dato_cargado(herramienta) -> None:
    fe = herramienta("fusionar-evaluado")
    ficha = {"tipo": "socio", "identificacion": dict(s.IDENT, socio=99), "controles": {},
             "campos_analista": {"S03": {"etiqueta": "e", "sistema": "SIGB", "valor": "renovacion",
                                         "cargado": True}}}
    mec = {"controles": {"S03": {"estado": "pendiente_dato", "hallazgo": "Falta el dato de SIGB."}}}
    controles, campos, choques, _d, conservados = fe.fundir(ficha, mec, {"controles": {}}, VAL)
    assert not choques
    assert controles["S03"]["estado"] == "revision_humana"
    assert "renovacion" in controles["S03"]["hallazgo"]
    assert controles["S03"]["efecto"] == VAL.CATALOGO["S03"]["efecto"]
    assert campos["S03"]["cargado"] is True
    assert any("S03" in x and "mecanico.json" in x for x in conservados)


def test_refundir_con_mecanico_viejo_de_punta_a_punta(tmp_path: pathlib.Path) -> None:
    raiz = s.analizado(tmp_path)
    ficha = raiz / "db/socio-99.json"
    cargar_s03(ficha)
    assert s.leer(raiz / "db/evaluado/socio-99/mecanico.json")["controles"]["S03"]["estado"] == "pendiente_dato"
    r = s.correr("fusionar-extraido", str(raiz), "--unidad", "socio-99", "--forzar", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    # Misma lectura: el juicio que hay sigue valiendo y se vuelve a fundir.
    e = EP.estado(raiz)
    assert e["falta_fundir"]["evaluacion"] == ["socio-99"]
    r = s.correr("fusionar-evaluado", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    escrita = s.leer(ficha)
    assert escrita["campos_analista"]["S03"]["cargado"] is True
    assert escrita["controles"]["S03"]["estado"] == "revision_humana"
    assert valida(ficha) == []


# --- 11 · copiar un paquete sin preservar fechas -----------------------------

@pytest.mark.parametrize("orden", ["al_reves", "todo_igual"])
def test_copiar_sin_fechas_no_manda_a_forzar(tmp_path: pathlib.Path, orden: str) -> None:
    raiz = s.analizado(tmp_path)
    db = raiz / "db"
    # La copia deja las fechas en cualquier orden: lo que se escribió primero
    # puede quedar más nuevo que lo que salió de ahí.
    for i, p in enumerate(sorted(db.rglob("*.json"), reverse=True)):
        t = 1_000_000 + (i * 100 if orden == "al_reves" else 0)
        os.utime(p, (t, t))
    os.utime(raiz / "db" / "index.html", (900_000, 900_000))
    e = EP.estado(raiz)
    assert e["falta_fundir"] == {"extraccion": [], "evaluacion": [], "lectura": []}
    assert e["reevaluar"] == {}
    assert e["siguiente"] == COMPLETO


def test_copiar_un_paquete_viejo_tampoco(tmp_path: pathlib.Path) -> None:
    # Sin `fundido.json` —fichas fundidas antes de esta versión— se compara
    # por fecha, con un margen que una copia no alcanza a cruzar.
    raiz = s.analizado(tmp_path)
    db = raiz / "db"
    for p in db.glob("evaluado/*/fundido.json"):
        p.unlink()
    os.utime(db / "socio-99.json", (1_000_000, 1_000_000))
    os.utime(db / "extraido/socio-99/lectura.json", (1_000_030, 1_000_030))
    assert EP.estado(raiz)["falta_fundir"]["extraccion"] == []
    os.utime(db / "extraido/socio-99/lectura.json", (1_090_000, 1_090_000))   # una relectura de verdad
    assert EP.estado(raiz)["falta_fundir"]["extraccion"] == ["socio-99"]
