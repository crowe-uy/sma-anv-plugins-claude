"""Un dato que corrigió la analista va con su papel, y si no tiene dónde quedar no se pierde.

Al refundir una relectura, `fusionar-extraido.py` vuelve a poner en la ficha
nueva los datos que ella corrigió (`origen: "analista"`). Antes los emparejaba
sólo por el número de versión, y uno sin lugar bloqueaba la unidad para siempre.
"""

from __future__ import annotations

import copy
import pathlib

import pytest
import sintetico as s
from comun import cargar_herramienta

COMPLETO = "nada: el paquete está completo"
EP = cargar_herramienta("estado-paquete")
FX = cargar_herramienta("fusionar-extraido")
VAL = cargar_herramienta("validar")

PAPEL = "99/f21-0001.jpg"
OTRO = "99/f21-0002.jpg"
CORREGIDO = {"alimentacion": 1500, "total": 1500}


def version(v: int, *rutas: str, hashes: tuple[str | None, ...] = ()) -> dict:
    """Una versión del F21 con esas páginas y un `egresos` leído de la primera."""
    hashes = hashes or (None,) * len(rutas)
    return {"v": v, "recibido": "2026-11-20",
            "archivos": [{"ruta": r, **({"hash": h} if h else {})} for r, h in zip(rutas, hashes, strict=True)],
            "datos": {"egresos": s.dato({"total": 1}, rutas[0])}}


def previa(*versiones: dict, corregida: int = 1, evidencia: bool = True) -> dict:
    """Una ficha con el `egresos` de la versión `corregida` puesto por la analista."""
    f = {"documentos": {"f21": {"estado": "revision_humana", "versiones": copy.deepcopy(list(versiones))}},
         "controles": {}}
    ver = next(v for v in f["documentos"]["f21"]["versiones"] if v["v"] == corregida)
    ver["datos"]["egresos"].update(valor=CORREGIDO, confianza=1, origen="analista")
    if not evidencia:
        ver["datos"]["egresos"].pop("evidencia")
    return f


def relectura(*versiones: dict) -> dict:
    return {"documentos": {"f21": {"estado": "revision_humana", "versiones": copy.deepcopy(list(versiones))}},
            "controles": {}}


def egresos(ficha: dict, v: int) -> dict:
    return next(x for x in ficha["documentos"]["f21"]["versiones"] if x["v"] == v)["datos"]["egresos"]


# --- 6 · el dato va con su papel ---------------------------------------------

def test_el_dato_sigue_a_su_papel_si_la_relectura_renumera() -> None:
    # La relectura encontró un F21 anterior: lo que era la v1 ahora es la v2.
    nueva = relectura(version(1, OTRO), version(2, PAPEL))
    conservado, sin_lugar = FX.conservar_lo_de_la_analista(previa(version(1, PAPEL)), nueva)
    assert sin_lugar == []
    assert egresos(nueva, 2)["valor"] == CORREGIDO
    assert egresos(nueva, 1)["origen"] == "extraido"            # no cayó en la versión equivocada
    assert any("v1" in x and "v2" in x for x in conservado)


def test_si_el_papel_ya_no_esta_no_se_pega_en_silencio() -> None:
    nueva = relectura(version(1, OTRO))
    _c, sin_lugar = FX.conservar_lo_de_la_analista(previa(version(1, PAPEL)), nueva)
    assert [(x["documento"], x["v"], x["campo"]) for x in sin_lugar] == [("f21", 1, "egresos")]
    assert PAPEL in sin_lugar[0]["motivo"]
    assert egresos(nueva, 1)["origen"] == "extraido"


def test_si_el_papel_cambio_de_contenido_tampoco() -> None:
    nueva = relectura(version(1, PAPEL, hashes=("b" * 32,)))
    _c, sin_lugar = FX.conservar_lo_de_la_analista(previa(version(1, PAPEL, hashes=("a" * 32,))), nueva)
    assert len(sin_lugar) == 1 and "cambió" in sin_lugar[0]["motivo"]


def test_mismo_papel_y_mismo_contenido_se_pega() -> None:
    nueva = relectura(version(1, PAPEL, OTRO, hashes=("a" * 32, "c" * 32)))
    _c, sin_lugar = FX.conservar_lo_de_la_analista(previa(version(1, PAPEL, hashes=("a" * 32,))), nueva)
    assert sin_lugar == []                                      # su papel está, aunque se sumó otro
    assert egresos(nueva, 1)["valor"] == CORREGIDO


@pytest.mark.parametrize(("papeles", "tiene_lugar"), [((PAPEL,), True), ((OTRO,), False), ((PAPEL, OTRO), False)])
def test_sin_evidencia_se_comparan_los_papeles_de_la_version(papeles: tuple[str, ...], tiene_lugar: bool) -> None:
    nueva = relectura(version(1, *papeles))
    _c, sin_lugar = FX.conservar_lo_de_la_analista(previa(version(1, PAPEL), evidencia=False), nueva)
    assert (sin_lugar == []) is tiene_lugar
    if not tiene_lugar:
        assert "papeles" in sin_lugar[0]["motivo"]


# --- 5 · lo que no tiene lugar se aparta, y el estado no da vueltas -----------

def cambiar_el_papel(raiz: pathlib.Path) -> None:
    """La cooperativa reemplazó la página del F21 y se volvió a leer."""
    (raiz / PAPEL).unlink()
    s.leido(raiz, "socio-99", s.lectura_f21(total=2000, archivo=OTRO))


def corregir(ficha: pathlib.Path, v: int = 1) -> None:
    """Lo que deja el visor cuando la analista corrige un dato."""
    f = s.leer(ficha)
    egresos(f, v).update(valor=CORREGIDO, confianza=1, origen="analista")
    s.escribir(ficha, f)


def test_un_dato_sin_lugar_se_aparta_y_no_se_pierde(tmp_path: pathlib.Path) -> None:
    raiz = s.analizado(tmp_path)
    ficha = raiz / "db/socio-99.json"
    corregir(ficha)
    assert s.correr("generar-ficha", str(raiz)).returncode == 0
    cambiar_el_papel(raiz)

    e = EP.estado(raiz)
    assert e["falta_fundir"]["extraccion"] == ["socio-99"]
    assert e["sin_lugar_al_fundir"] == {"socio-99": 1}
    assert "--apartar" in e["siguiente"]

    # Sin `--apartar` no se escribe —como antes—, pero ahora dice la salida.
    antes = ficha.read_bytes()
    r = s.correr("fusionar-extraido", str(raiz), "--unidad", "socio-99", "--forzar", "--aplicar")
    assert r.returncode == 1 and "--apartar" in r.stdout
    assert ficha.read_bytes() == antes

    r = s.correr("fusionar-extraido", str(raiz), "--unidad", "socio-99", "--forzar", "--apartar", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    apartado = s.leer(raiz / "db/sin-lugar/socio-99.json")
    assert [(x["documento"], x["v"], x["campo"]) for x in apartado["datos"]] == [("f21", 1, "egresos")]
    assert apartado["datos"][0]["dato"]["valor"] == CORREGIDO
    assert PAPEL in apartado["datos"][0]["motivo"]
    problemas, _a, _n = VAL.validar(str(ficha), solo_extraccion=True)
    assert problemas == []

    # El estado sigue, y no se olvida del dato apartado.
    e = EP.estado(raiz)
    assert e["falta_fundir"]["extraccion"] == []
    assert e["sin_lugar"] == {"socio-99": 1}
    s.evaluar(raiz, "socio-99")
    assert s.correr("generar-ficha", str(raiz)).returncode == 0
    e = EP.estado(raiz)
    assert e["siguiente"] != COMPLETO
    assert "db/sin-lugar/socio-99.json" in e["siguiente"]

    # Cuando la analista lo vuelve a cargar en el visor, el paquete se cierra.
    corregir(ficha)
    assert s.correr("generar-ficha", str(raiz)).returncode == 0
    e = EP.estado(raiz)
    assert e["sin_lugar"] == {}
    assert e["siguiente"] == COMPLETO


def test_apartar_dos_veces_no_duplica(tmp_path: pathlib.Path) -> None:
    raiz = s.analizado(tmp_path)
    ficha = raiz / "db/socio-99.json"
    corregir(ficha)
    cambiar_el_papel(raiz)
    con_lo_corregido = ficha.read_bytes()
    for _ in range(2):
        ficha.write_bytes(con_lo_corregido)
        r = s.correr("fusionar-extraido", str(raiz), "--unidad", "socio-99", "--forzar", "--apartar", "--aplicar")
        assert r.returncode == 0, r.stdout + r.stderr
    assert len(s.leer(raiz / "db/sin-lugar/socio-99.json")["datos"]) == 1
