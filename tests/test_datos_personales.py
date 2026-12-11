"""Las dos barreras de datos personales: el anonimizador y la guarda.

Las cédulas y los nombres de acá son inventados.
"""

from __future__ import annotations

import json
import pathlib

import publicar

# Armada en dos partes a propósito: escrita de corrido, la guarda la vería en
# este mismo archivo y frenaría la publicación.
CEDULA_INVENTADA = "4.555." + "666-7"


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


def test_anonimizar_no_enmascara_palabras_comunes_del_dominio(herramienta) -> None:
    gf = herramienta("generar-ficha")
    ficha = {
        "actividad": "Historia Laboral de BPS, actual",
        "nombre": "Fulana Ley",
        "nota": "Fulana Ley debe actualizar el formulario; lo leyeron en BPS.",
        "generado_de": "bps_hln",
    }
    tokens: set[str] = set()
    gf.recolectar_nombres(ficha, tokens)
    salida = gf.anonimizar(ficha, _contexto(tokens))
    assert "BPS" in salida["actividad"]
    assert "actualizar" in salida["nota"], "un nombre corto no puede comerse una palabra común"
    assert "leyeron" in salida["nota"]
    assert "Fulana" not in salida["nota"]
    assert "Ley " not in salida["nota"]
    assert salida["generado_de"] == "bps_hln"


def test_anonimizar_un_nombre_que_tambien_es_palabra_comun(herramienta) -> None:
    gf = herramienta("generar-ficha")
    # «julio» es un mes para el catálogo; en un campo de persona es un nombre.
    ficha = {"nombre": "Julio Mengano", "nota": "Julio presentó el recibo de julio."}
    tokens: set[str] = set()
    gf.recolectar_nombres(ficha, tokens)
    salida = gf.anonimizar(ficha, _contexto(tokens))
    assert "Mengano" not in json.dumps(salida, ensure_ascii=False)
    assert not salida["nota"].startswith("Julio")


def test_anonimizar_saca_el_nombre_de_la_ruta_de_un_archivo(herramienta) -> None:
    gf = herramienta("generar-ficha")
    ficha = {
        "archivos": [{"ruta": "43/Socio_43_Zutana_Perengana-0001.jpg"}, {"ruta": "43/Historia_Laboral-0002.jpg"}],
        "nota": "La página de Zutana está completa.",
    }
    tokens: set[str] = set()
    gf.recolectar_nombres(ficha, tokens)
    salida = gf.anonimizar(ficha, _contexto(tokens))
    texto = json.dumps(salida, ensure_ascii=False)
    assert "Zutana" not in texto
    assert "Perengana" not in texto
    assert "Historia_Laboral" in texto


def test_anonimizar_no_repite_seudonimo(herramienta) -> None:
    gf = herramienta("generar-ficha")
    seudonimos = [gf.seudonimo(n) for n in range(60)]
    assert len(set(seudonimos)) == 60
    assert seudonimos[0] == "[A]"
    assert seudonimos[26] == "[AA]"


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


def test_la_guarda_mira_adentro_de_un_xlsx(tmp_path) -> None:
    """Office anota solo quién editó el archivo y en qué carpeta: la plantilla de SIGB traía las dos."""
    import zipfile

    def xlsx(autor: str, ruta_local: bool = False) -> pathlib.Path:
        p = tmp_path / f"{autor or 'vacio'}.xlsx"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("docProps/core.xml", f"<cp:coreProperties><dc:creator>{autor}</dc:creator>"
                                            f"<cp:lastModifiedBy>{autor}</cp:lastModifiedBy></cp:coreProperties>")
            z.writestr("xl/workbook.xml", '<workbook><x15ac:absPath url="X:\\\\carpeta\\\\"/></workbook>'
                       if ruta_local else "<workbook/>")
            z.writestr("xl/sharedStrings.xml", f"<sst><si><t>{CEDULA_INVENTADA}</t></si></sst>"
                       if autor == "cedula" else "<sst/>")
        return p

    assert publicar.revisar(xlsx("ANV")) == []
    assert publicar.revisar(xlsx("")) == []
    assert any("quien lo editó" in m for m in publicar.revisar(xlsx("Nombre Inventado")))
    assert any("absPath" in m for m in publicar.revisar(xlsx("ANV", ruta_local=True)))
    assert any("cédulas" in m for m in publicar.revisar(xlsx("cedula")))


def test_la_guarda_ve_el_nombre_de_una_cooperativa(tmp_path) -> None:
    casos = tmp_path / "casos"
    (casos / "2026-enero" / "COVIINVENTADA 7 (DEPTO)").mkdir(parents=True)
    siglas = publicar.cooperativas_del_corpus(casos)
    assert siglas == {"coviinventada"}
    nota = tmp_path / "nota.md"
    nota.write_text("Pasó en el socio 5 de Coviinventada.", encoding="utf-8")
    assert publicar.revisar(nota, cooperativas=siglas)
    nota.write_text("Pasó en el socio 5 de P3.", encoding="utf-8")
    assert publicar.revisar(nota, cooperativas=siglas) == []
