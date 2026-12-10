"""Refundir una ficha no pisa lo que decidió la analista.

Parte de `referencia/ejemplo-socio.json`, que está anonimizado, y le agrega a
mano las marcas que deja el visor.
"""

from __future__ import annotations

import copy
import json
import pathlib
import subprocess
import sys

import pytest
import sintetico as s
from comun import campo_con_trabajo, cargar_herramienta, ficha_evaluada, lo_decidio_la_analista, marcas_de_la_ficha
from conftest import HERRAMIENTAS, PLUGIN

EJEMPLO = json.loads((PLUGIN / "referencia/ejemplo-socio.json").read_text(encoding="utf-8"))
VAL = cargar_herramienta("validar")
TEXTO_DE_ELLA = "Texto que reescribió la analista."


def ficha_trabajada() -> dict:
    """El ejemplo con una marca de cada tipo, como la deja el visor."""
    f = copy.deepcopy(EJEMPLO)
    c = f["controles"]
    c["S19"]["decision_analista"] = {"accion": "editada", "texto_final": TEXTO_DE_ELLA,
                                     "fecha": "2026-12-05T10:00:00Z"}
    c["S20"].setdefault("observacion", {})["enviada"] = "2026-12-05"
    c["S21"].update(estado="observado", observacion={"texto": "No cumple."},
                    veredicto_analista={"conforme": False, "estado_previo": "revision_humana",
                                        "hallazgo_previo": c["S21"].get("hallazgo")})
    c["S10"].update(estado="cumple", hallazgo="Verificado en GAPEV.")
    f["campos_analista"]["S10"].update(valor=True, cargado=True, conforme=True,
                                       comentario="Lo vi en GAPEV.", fecha="2026-12-05T09:00:00Z")
    # Cargó el dato y todavía no dijo si cumple: el control está en revisión.
    c["S03"].update(estado="revision_humana", hallazgo="Dato cargado por el analista.")
    f["campos_analista"]["S03"].update(valor="renovacion", cargado=True)
    return f


def mecanico_viejo() -> dict:
    """Lo que escribió `preevaluar.py` ANTES de que la analista cargara nada."""
    return {
        "controles": {
            "S03": {"estado": "pendiente_dato", "hallazgo": "Falta el dato de SIGB."},
            "S11": {"estado": "no_exigible", "hallazgo": "Ronda 1."},
        },
        "campos_analista": {
            "S03": {"etiqueta": "Etiqueta nueva del catálogo", "sistema": "SIGB",
                    "valor": None, "cargado": False},
            "S30": {"etiqueta": "Cuotas vencidas", "sistema": "SIGB",
                    "valor": None, "cargado": False},
        },
        "para_el_agente": ["S04", "S10", "S19", "S20", "S21"],
    }


def juicio_nuevo() -> dict:
    """Un evaluador que, esta vuelta, concluye otra cosa en todo."""
    return {"controles": {
        "S04": {"estado": "observado", "hallazgo": "Nuevo.", "observacion": {"texto": "Nuevo."}},
        "S10": {"estado": "observado", "hallazgo": "Otra cosa."},
        "S19": {"estado": "cumple", "hallazgo": "Otra cosa."},
        "S20": {"estado": "cumple", "hallazgo": "Otra cosa."},
        "S21": {"estado": "cumple", "hallazgo": "Otra cosa."},
    }}


# --- las marcas -------------------------------------------------------------

def test_las_marcas_de_la_analista() -> None:
    f = ficha_trabajada()
    campos = f["campos_analista"]
    for cid in ("S10", "S19", "S20", "S21"):
        assert lo_decidio_la_analista(f["controles"][cid], campos.get(cid)), cid
    # Cargó el dato pero no dijo si cumple: el control no está decidido...
    assert lo_decidio_la_analista(f["controles"]["S03"], campos["S03"]) is None
    # ...pero el campo sí tiene trabajo suyo.
    assert campo_con_trabajo(campos["S03"])
    assert not campo_con_trabajo(campos["S30"])
    assert lo_decidio_la_analista(f["controles"]["S01"]) is None


def test_una_ficha_con_solo_lo_de_la_analista_no_esta_evaluada() -> None:
    f = ficha_trabajada()
    assert ficha_evaluada(f)
    f["controles"] = {cid: c for cid, c in f["controles"].items()
                      if lo_decidio_la_analista(c, f["campos_analista"].get(cid))}
    assert f["controles"]
    assert not ficha_evaluada(f)
    assert not ficha_evaluada({"controles": {}})


# --- fusionar-evaluado ------------------------------------------------------

def test_fundir_evaluado_conserva_lo_decidido(herramienta) -> None:
    fe, val = herramienta("fusionar-evaluado"), herramienta("validar")
    previa = ficha_trabajada()
    controles, campos, choques, _disc, conservados = fe.fundir(
        previa, mecanico_viejo(), juicio_nuevo(), val)
    assert not choques
    # `efecto` y `decide` no son de ella: salen siempre del catálogo, que puede
    # haber cambiado desde que se armó la ficha (S10 pasó de detener a observar).
    def lo_de_ella(control: dict) -> dict:
        return {k: v for k, v in control.items() if k not in ("efecto", "decide")}

    for cid in ("S10", "S19", "S20", "S21", "S03"):
        assert lo_de_ella(controles[cid]) == lo_de_ella(previa["controles"][cid]), cid
    assert controles["S19"]["decision_analista"]["texto_final"] == TEXTO_DE_ELLA
    # Lo que nadie tocó sí se reemplaza, con lo derivado del catálogo.
    assert controles["S04"]["estado"] == "observado"
    assert controles["S04"]["efecto"] == val.CATALOGO["S04"]["efecto"]
    assert controles["S11"]["estado"] == "no_exigible"
    assert len(conservados) == 5
    assert any("S21" in x and "decía «cumple»" in x for x in conservados)


def test_fundir_evaluado_conserva_los_campos_cargados(herramienta) -> None:
    fe, val = herramienta("fusionar-evaluado"), herramienta("validar")
    previa = ficha_trabajada()
    _c, campos, *_ = fe.fundir(previa, mecanico_viejo(), juicio_nuevo(), val)
    assert campos["S10"] == previa["campos_analista"]["S10"]
    assert campos["S03"]["valor"] == "renovacion" and campos["S03"]["cargado"] is True
    # La etiqueta y el sistema son del catálogo: esos sí se actualizan.
    assert campos["S03"]["etiqueta"] == "Etiqueta nueva del catálogo"
    assert "S30" in campos


def test_fundir_evaluado_no_pierde_un_control_decidido_que_no_viene(herramienta) -> None:
    fe, val = herramienta("fusionar-evaluado"), herramienta("validar")
    previa = ficha_trabajada()
    controles, *_ = fe.fundir(previa, {"controles": {}}, {"controles": {}}, val)
    assert set(controles) == {"S10", "S19", "S20", "S21"}


def con_efecto_viejo(f: dict, cid: str) -> str:
    """Le pone a `cid` el `efecto` que decía un catálogo anterior, y devuelve el de hoy."""
    hoy = VAL.CATALOGO[cid]["efecto"]
    f["controles"][cid]["efecto"] = "detiene" if hoy != "detiene" else "observa"
    return hoy


@pytest.mark.parametrize("cid", ["S19", "S21"])
def test_lo_congelado_toma_efecto_y_decide_del_catalogo(herramienta, cid: str) -> None:
    # S19 viene en el juicio y la analista lo decidió; S21 lo decidió y esta
    # vuelta ni lo trae. Los dos se conservan, y los dos con lo del catálogo.
    fe = herramienta("fusionar-evaluado")
    previa = ficha_trabajada()
    hoy = con_efecto_viejo(previa, cid)
    juicio = juicio_nuevo() if cid == "S19" else {"controles": {}}
    controles, *_ = fe.fundir(previa, {"controles": {}}, juicio, VAL)
    assert controles[cid]["efecto"] == hoy
    assert controles[cid]["decide"] == VAL.CATALOGO[cid]["decide"]
    # Lo que ella decidió no se toca.
    for clave in ("estado", "hallazgo", "observacion", "decision_analista", "veredicto_analista"):
        assert controles[cid].get(clave) == previa["controles"][cid].get(clave), clave
    # Y la ficha que estaba no se modificó por debajo.
    assert previa["controles"][cid]["efecto"] != hoy


def test_reextraer_toma_efecto_y_decide_del_catalogo(herramienta) -> None:
    fx = herramienta("fusionar-extraido")
    previa = con_dato_corregido()
    hoy = con_efecto_viejo(previa, "S19")
    nueva = ficha_nueva_de(previa)
    fx.conservar_lo_de_la_analista(previa, nueva, VAL.CATALOGO)
    assert nueva["controles"]["S19"]["efecto"] == hoy
    assert nueva["controles"]["S19"]["decision_analista"]["texto_final"] == TEXTO_DE_ELLA


def test_lo_congelado_deja_la_ficha_valida_de_punta_a_punta(tmp_path: pathlib.Path) -> None:
    raiz = s.analizado(tmp_path)
    ficha = raiz / "db/socio-99.json"
    f = s.leer(ficha)
    f["controles"]["S19"].update(
        estado="observado", observacion={"texto": "Falta el comprobante."},
        decision_analista={"accion": "aceptada", "texto_final": "Falta el comprobante.",
                           "fecha": "2026-12-05T10:00:00Z"})
    hoy = con_efecto_viejo(f, "S19")
    s.escribir(ficha, f)
    r = s.correr("fusionar-evaluado", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    escrita = s.leer(ficha)
    assert escrita["controles"]["S19"]["efecto"] == hoy
    assert escrita["controles"]["S19"]["decision_analista"]["accion"] == "aceptada"
    problemas, avisos, _ = VAL.validar(str(ficha))
    assert problemas + avisos == []


def test_derivar_sin_respaldo_no_toca_lo_decidido(herramienta, tmp_path) -> None:
    fe = herramienta("fusionar-evaluado")
    f = ficha_trabajada()
    f["controles"]["S21"]["confianza"] = 0.5          # decidido por ella
    f["controles"]["S24"].update(estado="cumple", confianza=0.5)
    (tmp_path / "socio-99.json").write_text(json.dumps(f), encoding="utf-8")
    fe.derivar_sin_respaldo(tmp_path, aplicar=True)
    nueva = json.loads((tmp_path / "socio-99.json").read_text(encoding="utf-8"))
    assert nueva["controles"]["S21"] == f["controles"]["S21"]
    assert nueva["controles"]["S24"]["estado"] == "revision_humana"


def correr(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(HERRAMIENTAS / f"{script}.py"), *args],
                          capture_output=True, timeout=120, encoding="utf-8", errors="replace")


def test_fusionar_evaluado_de_punta_a_punta(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "db"
    (db / "evaluado/socio-99").mkdir(parents=True)
    (db / "socio-99.json").write_text(json.dumps(ficha_trabajada()), encoding="utf-8")
    (db / "evaluado/socio-99/mecanico.json").write_text(json.dumps(mecanico_viejo()), encoding="utf-8")
    (db / "evaluado/socio-99/juicio.json").write_text(json.dumps(juicio_nuevo()), encoding="utf-8")
    r = correr("fusionar-evaluado", str(tmp_path), "--unidad", "socio-99", "--aplicar")
    assert "quedan como estaban" in r.stdout, r.stdout + r.stderr
    escrita = json.loads((db / "socio-99.json").read_text(encoding="utf-8"))
    assert escrita["controles"]["S19"]["decision_analista"]["texto_final"] == TEXTO_DE_ELLA
    assert escrita["controles"]["S21"]["estado"] == "observado"
    assert escrita["campos_analista"]["S10"]["comentario"] == "Lo vi en GAPEV."


# --- fusionar-extraido ------------------------------------------------------

def ficha_nueva_de(previa: dict) -> dict:
    """Lo que arma `fusionar-extraido.py` desde los fragmentos: sin evaluar."""
    docs = copy.deepcopy(previa["documentos"])
    docs["f21"]["versiones"][0]["datos"]["egresos"].update(valor={"total": 1}, confianza=0.4)
    return {"generado": "2030-01-01T00:00:00Z", "documentos": docs, "controles": {},
            "bitacora": [{"fecha": "2030-01-01T00:00:00Z", "evento": "analisis_inicial"}]}


def con_dato_corregido() -> dict:
    f = ficha_trabajada()
    f["documentos"]["f21"]["versiones"][0]["datos"]["egresos"].update(
        valor={"total": 9999}, confianza=1, origen="analista")
    return f


def test_conservar_al_reextraer(herramienta) -> None:
    fx = herramienta("fusionar-extraido")
    previa = con_dato_corregido()
    nueva = ficha_nueva_de(previa)
    conservado, sin_lugar = fx.conservar_lo_de_la_analista(previa, nueva)
    assert not sin_lugar
    egresos = nueva["documentos"]["f21"]["versiones"][0]["datos"]["egresos"]
    assert egresos["valor"] == {"total": 9999} and egresos["origen"] == "analista"
    assert set(nueva["controles"]) == {"S10", "S19", "S20", "S21"}
    assert set(nueva["campos_analista"]) == {"S03", "S10"}
    assert nueva["bitacora"] == previa["bitacora"]
    assert nueva["generado"] == previa["generado"]
    assert conservado


LIBRE = {"id": "L01", "texto": "Falta la firma del cónyuge.", "documento": "f21", "efecto": "observa",
         "creada": "2026-12-05T10:00:00Z", "enviada": "2026-12-06", "motivo": "ningún control lo mira"}


def test_las_marcas_de_la_ficha_entera() -> None:
    f = ficha_trabajada()
    assert marcas_de_la_ficha(f) == {}
    f["observaciones_libres"] = [LIBRE]
    f["estado"]["resultado"] = "anulado"
    assert marcas_de_la_ficha(f) == {"observaciones_libres": [LIBRE], "resultado": "anulado"}


def test_conservar_las_observaciones_libres_y_el_anulado(herramienta) -> None:
    fx = herramienta("fusionar-extraido")
    previa = con_dato_corregido()
    previa["observaciones_libres"] = [LIBRE]
    previa["estado"]["resultado"] = "anulado"
    nueva = ficha_nueva_de(previa)
    nueva["estado"] = {"resultado": "en_analisis", "ronda": 1}
    conservado, _sin_lugar = fx.conservar_lo_de_la_analista(previa, nueva)
    assert nueva["observaciones_libres"] == [LIBRE]
    assert nueva["observaciones_libres"][0]["enviada"] == "2026-12-06"
    assert nueva["estado"]["resultado"] == "anulado"
    assert any("libre" in x for x in conservado)


def test_un_resultado_calculado_no_se_conserva(herramienta) -> None:
    # `observado` lo recalcula el visor de los controles: conservarlo sería
    # conservar una cuenta hecha sobre la lectura vieja.
    fx = herramienta("fusionar-extraido")
    previa = con_dato_corregido()
    assert previa["estado"]["resultado"] == "observado"
    nueva = ficha_nueva_de(previa)
    nueva["estado"] = {"resultado": "en_analisis", "ronda": 1}
    fx.conservar_lo_de_la_analista(previa, nueva)
    assert nueva["estado"]["resultado"] == "en_analisis"


def test_refundir_una_ficha_sin_evaluar_no_pierde_lo_libre(tmp_path: pathlib.Path) -> None:
    # Sin `--forzar`: la ficha todavía no se evaluó, pero la analista ya la abrió.
    raiz = s.paquete_leido(tmp_path)
    assert s.correr("fusionar-extraido", str(raiz), "--aplicar").returncode == 0
    ficha = raiz / "db/socio-99.json"
    abierta = s.leer(ficha)
    abierta["observaciones_libres"] = [LIBRE]
    abierta["estado"]["resultado"] = "anulado"
    s.escribir(ficha, abierta)
    s.leido(raiz, "socio-99", s.lectura_f21(total=2000))        # una relectura
    r = s.correr("fusionar-extraido", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    escrita = s.leer(ficha)
    assert escrita["observaciones_libres"] == [LIBRE]
    assert escrita["estado"]["resultado"] == "anulado"
    assert escrita["documentos"]["f21"]["versiones"][0]["datos"]["egresos"]["valor"]["total"] == 2000
    problemas, _avisos, _ = VAL.validar(str(ficha), solo_extraccion=True)
    assert problemas == []


def test_conservar_canta_un_dato_corregido_sin_lugar(herramienta) -> None:
    fx = herramienta("fusionar-extraido")
    previa = con_dato_corregido()
    nueva = ficha_nueva_de(previa)
    del nueva["documentos"]["f21"]
    _conservado, sin_lugar = fx.conservar_lo_de_la_analista(previa, nueva)
    assert [(x["documento"], x["v"], x["campo"]) for x in sin_lugar] == [("f21", 1, "egresos")]
    assert sin_lugar[0]["dato"]["valor"] == {"total": 9999}
    assert sin_lugar[0]["motivo"]


@pytest.fixture
def paquete_evaluado(tmp_path: pathlib.Path) -> pathlib.Path:
    db = tmp_path / "db"
    (db / "extraido/socio-99").mkdir(parents=True)
    previa = con_dato_corregido()
    (db / "socio-99.json").write_text(json.dumps(previa), encoding="utf-8")
    (db / "paquete.json").write_text(json.dumps({"identificacion": previa["identificacion"]}),
                                     encoding="utf-8")
    (db / "extraido/socio-99/lectura.json").write_text(
        json.dumps({"documentos": ficha_nueva_de(previa)["documentos"], "diferidos": []}),
        encoding="utf-8")
    return tmp_path


def test_fusionar_extraido_no_pisa_una_ficha_evaluada(paquete_evaluado: pathlib.Path) -> None:
    ficha = paquete_evaluado / "db/socio-99.json"
    antes = ficha.read_bytes()
    r = correr("fusionar-extraido", str(paquete_evaluado), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 1 and "YA ESTÁ EVALUADA" in r.stdout
    assert ficha.read_bytes() == antes


def test_fusionar_extraido_forzado_conserva_lo_de_la_analista(paquete_evaluado: pathlib.Path) -> None:
    r = correr("fusionar-extraido", str(paquete_evaluado), "--unidad", "socio-99",
               "--forzar", "--aplicar")
    assert "se conserva lo de la analista" in r.stdout, r.stdout + r.stderr
    escrita = json.loads((paquete_evaluado / "db/socio-99.json").read_text(encoding="utf-8"))
    assert escrita["controles"]["S19"]["decision_analista"]["texto_final"] == TEXTO_DE_ELLA
    assert "S01" not in escrita["controles"]          # lo del evaluador se descarta
    assert escrita["campos_analista"]["S10"]["conforme"] is True
    egresos = escrita["documentos"]["f21"]["versiones"][0]["datos"]["egresos"]
    assert egresos["origen"] == "analista"
    # Y para el estado, esa ficha vuelve a estar sin evaluar.
    assert not ficha_evaluada(escrita)
