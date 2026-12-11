"""`recibos.partidas`: el vocabulario de clases y el cierre contra el recibo.

Todo con recibos sintéticos: ningún dato de `casos/`.
"""

from __future__ import annotations

import copy
import pathlib

import pytest
import sintetico as s
import yaml
from comun import cargar_herramienta
from conftest import PLUGIN

VAL = cargar_herramienta("validar")
COB = cargar_herramienta("cobertura-datos")

ARCHIVO = "99/recibo-0001.jpg"
CI = "1.234.567-" + VAL.verificador_ci("1234567")


def partida(concepto: str, clase: str, columna: str, importe: float, mes: str = "2026-09") -> dict:
    """Una fila de `recibos.partidas`."""
    return {"ci": CI, "mes": mes, "empleador": "ACME SA", "archivo": ARCHIVO, "pagina": 1,
            "concepto": concepto, "clase": clase, "columna": columna, "importe": importe}


# Un recibo con aguinaldo mezclado y un préstamo entre los descuentos: 30.000 de
# haberes, 5.000 de descuentos, 25.000 de líquido.
PARTIDAS = [
    partida("Sueldo básico", "basico", "haber", 20000),
    partida("Horas extras", "horas_extras", "haber", 2000),
    partida("Ticket alimentación", "ticket_alimentacion", "haber", 3000),
    partida("Aguinaldo", "aguinaldo", "haber", 5000),
    partida("Aporte jubilatorio", "legal_bps", "descuento", 1500),
    partida("FONASA", "legal_fonasa", "descuento", 900),
    partida("IRPF", "legal_irpf", "descuento", 600),
    partida("Préstamo", "prestamo", "descuento", 2000),
]
NOMINAL = {"ci": CI, "mes": "2026-09", "empleador": "ACME SA", "concepto": "Sueldo",
           "nominal": 30000, "descuentos": 5000, "liquido": 25000}


def ficha_con(partidas: list[dict], nominal: dict | None = None, comprobante: list[dict] | None = None) -> dict:
    """Una ficha mínima con un recibo y sus partidas."""
    datos = {"nominal": s.dato([nominal or NOMINAL], ARCHIVO),
             "partidas": s.dato(partidas, ARCHIVO)}
    if comprobante:
        datos["comprobante"] = s.dato(comprobante, ARCHIVO)
    return {"documentos": {"recibos": {"versiones": [{"v": 1, "datos": datos}]}}}


def notas(ficha: dict) -> list[str]:
    """Lo que dice el chequeo de cierre."""
    return VAL.partidas_que_no_cierran(ficha)


def test_un_recibo_que_cierra_no_dice_nada() -> None:
    assert notas(ficha_con(PARTIDAS)) == []


def test_si_los_haberes_no_dan_el_nominal_avisa_con_la_diferencia() -> None:
    mal = copy.deepcopy(PARTIDAS)
    mal[0]["importe"] = 19000
    dicho = notas(ficha_con(mal))
    assert any("haberes contra nominal" in n and "-1000.00" in n and "2026-09" in n for n in dicho)


def test_si_los_descuentos_no_dan_el_total_avisa() -> None:
    mal = [p for p in PARTIDAS if p["clase"] != "prestamo"]
    dicho = notas(ficha_con(mal))
    assert any("descuentos contra el total" in n and "-2000.00" in n for n in dicho)


def test_el_redondeo_de_un_peso_no_avisa() -> None:
    nominal = dict(NOMINAL, nominal=30000.6, liquido=25000.6)
    assert notas(ficha_con(PARTIDAS, nominal)) == []


def test_el_aguinaldo_mezclado_queda_identificable_y_el_recibo_cierra() -> None:
    f = ficha_con(PARTIDAS)
    filas = f["documentos"]["recibos"]["versiones"][0]["datos"]["partidas"]["valor"]
    aguinaldo = [p for p in filas if p["clase"] == "aguinaldo"]
    assert len(aguinaldo) == 1 and aguinaldo[0]["columna"] == "haber"
    # Los haberes cierran CON el aguinaldo adentro, y sin él quedan 25.000.
    assert sum(p["importe"] for p in filas if p["columna"] == "haber") == NOMINAL["nominal"]
    assert notas(f) == []


def test_un_prestamo_es_un_descuento_no_legal_y_el_resto_de_la_lista_es_legal() -> None:
    assert VAL.clase_de_descuento("prestamo") and not VAL.clase_es_legal("prestamo")
    for clase in ("cuota_sindical", "adelanto", "embargo", "pension_alimenticia", "falta", "otro_descuento"):
        assert VAL.clase_de_descuento(clase) and not VAL.clase_es_legal(clase)
    for clase in ("legal_bps", "legal_fonasa", "legal_snis", "legal_disse", "legal_sanidad",
                  "legal_irpf", "legal_iass", "legal_frl", "legal_seguro_enfermedad"):
        assert VAL.clase_de_descuento(clase) and VAL.clase_es_legal(clase)
    assert not VAL.clase_de_descuento("aguinaldo") and not VAL.clase_de_descuento("basico")


def test_el_vocabulario_de_validar_y_el_del_diccionario_dicen_lo_mismo() -> None:
    d = yaml.safe_load((PLUGIN / "catalogo/documentos.yml").read_text(encoding="utf-8"))
    clases = d["documentos"]["recibos"]["campos"]["partidas"]["columnas"]["clase"]["valores"]
    assert len(clases) == len(set(clases)) and "no_se" in clases
    descuentos = {c for c in clases if VAL.clase_de_descuento(c)}
    assert {c for c in clases if c.startswith("legal_")} <= descuentos
    assert descuentos - {c for c in clases if c.startswith("legal_")} == VAL.CLASES_DESCUENTO_NO_LEGAL
    # Los que suman: los haberes habituales y los que no se computan.
    sumas = set(clases) - descuentos - {"no_se"}
    assert {"basico", "aguinaldo", "salario_vacacional", "licencia_paga"} <= sumas


def test_una_partida_sin_clase_conocida_queda_marcada() -> None:
    con_duda = PARTIDAS + [partida("Concepto raro", "no_se", "descuento", 0)]
    assert any("no_se" in n for n in notas(ficha_con(con_duda)))


def test_clase_y_columna_que_se_contradicen_avisan() -> None:
    mal = copy.deepcopy(PARTIDAS)
    mal[7]["columna"] = "haber"           # un préstamo en la columna de haberes
    assert any("Préstamo" in n and "una de las dos está mal" in n for n in notas(ficha_con(mal)))


def test_partidas_sin_fila_de_nominal_avisan() -> None:
    f = ficha_con(PARTIDAS, dict(NOMINAL, empleador="OTRA SA"))
    assert any("no hay fila en `nominal`" in n for n in notas(f))


def lectura(partidas: list[dict]) -> dict:
    """Un fragmento de lectura de socio con recibos."""
    f = ficha_con(partidas)
    v = f["documentos"]["recibos"]["versiones"][0]
    v.update(recibido="2026-11-20", archivos=[{
        "ruta": ARCHIVO, "paginas": [1], "naturaleza": "digital", "nivel": "socio", "socio": 99}])
    f["documentos"]["recibos"]["estado"] = "revision_humana"
    return {"documentos": f["documentos"], "diferidos": []}


def validar_fragmento(tmp_path: pathlib.Path, partidas: list[dict], *banderas: str):
    raiz = s.paquete(tmp_path)
    s.leido(raiz, "socio-99", lectura(partidas))
    return s.correr("validar", "--extraccion", *banderas, "-v",
                    str(raiz / "db/extraido/socio-99/lectura.json"))


def test_un_fragmento_con_partidas_no_tiene_nada_fuera_del_diccionario(tmp_path: pathlib.Path) -> None:
    r = validar_fragmento(tmp_path, PARTIDAS, "--estricto")
    # El fragmento sintético no trae versión de esquema: es lo único que --estricto le reclama.
    assert "partidas" not in r.stdout and "canon" not in r.stdout and "vocabulario" not in r.stdout, r.stdout


def test_una_clase_fuera_del_vocabulario_falla_en_estricto(tmp_path: pathlib.Path) -> None:
    mal = copy.deepcopy(PARTIDAS)
    mal[1]["clase"] = "horas extra"
    r = validar_fragmento(tmp_path, mal, "--estricto")
    assert r.returncode == 1 and "horas extra" in r.stdout


def test_que_no_cierre_no_frena_ni_en_estricto(tmp_path: pathlib.Path) -> None:
    mal = copy.deepcopy(PARTIDAS)
    mal[0]["importe"] = 1
    r = validar_fragmento(tmp_path, mal)
    assert r.returncode == 0, r.stdout
    assert "nota   partidas" in r.stdout and "no cierra haberes contra nominal" in r.stdout
    # ni --estricto lo promueve a problema: sigue siendo una nota
    r = validar_fragmento(tmp_path, mal, "--estricto")
    assert "nota   partidas" in r.stdout and "no cierra" not in r.stdout.split("nota")[0]


def test_normalizar_vocabulario_lleva_las_clases_flojas_al_canon() -> None:
    norm = cargar_herramienta("normalizar-vocabulario")
    canon, mapa = norm.columnas_con_valores()[("recibos", "partidas", "clase")]
    assert "legal_irpf" in canon
    assert mapa["Horas extras"] == "horas_extras" and mapa["LEGAL IRPF"] == "legal_irpf"


def test_cobertura_cuenta_los_recibos_sin_partidas_y_no_los_que_no_discriminan() -> None:
    f = ficha_con(PARTIDAS)
    datos = f["documentos"]["recibos"]["versiones"][0]["datos"]
    otros = [dict(NOMINAL, mes="2026-08"), dict(NOMINAL, mes="2026-07")]
    datos["nominal"]["valor"] += otros
    datos["comprobante"] = s.dato(
        [{"ci": CI, "mes": "2026-07", "discrimina_partidas": False}], ARCHIVO)
    assert COB.recibos_sin_partidas(f) == {
        "recibos": 3, "con_partidas": 1, "no_discriminan": 1, "sin_partidas": 1}


def test_una_ficha_vieja_sin_partidas_no_falla_ni_avisa() -> None:
    vieja = ficha_con([])
    del vieja["documentos"]["recibos"]["versiones"][0]["datos"]["partidas"]
    assert notas(vieja) == []
    assert COB.recibos_sin_partidas(vieja)["sin_partidas"] == 1


@pytest.mark.parametrize("campo", ["descuentos", "rubros"])
def test_las_columnas_que_quedan_redundantes_siguen_declaradas(campo: str) -> None:
    d = yaml.safe_load((PLUGIN / "catalogo/documentos.yml").read_text(encoding="utf-8"))
    assert campo in d["documentos"]["recibos"]["campos"]["nominal"]["columnas"]


def test_el_visor_se_arma_con_partidas_en_la_ficha(tmp_path: pathlib.Path) -> None:
    # El visor muestra las tablas de un documento sin conocer sus columnas:
    # que haya partidas no tiene que romper el armado ni perder el dato.
    import json
    import shutil
    import subprocess
    import sys

    from conftest import HERRAMIENTAS

    paquete = tmp_path / "paquete"
    (paquete / "db").mkdir(parents=True)
    destino = paquete / "db/socio-99.json"
    shutil.copy(PLUGIN / "referencia/ejemplo-socio.json", destino)
    ficha = json.loads(destino.read_text(encoding="utf-8"))
    ficha["documentos"]["recibos"]["versiones"][0]["datos"]["partidas"] = s.dato(PARTIDAS, ARCHIVO)
    destino.write_text(json.dumps(ficha, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run([sys.executable, str(HERRAMIENTAS / "generar-ficha.py"), str(paquete),
                        "--salida", str(tmp_path / "visor.html")],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Aguinaldo" in (tmp_path / "visor.html").read_text(encoding="utf-8")
