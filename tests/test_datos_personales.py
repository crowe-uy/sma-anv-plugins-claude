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


# --- lo que la guarda mira ADENTRO de un .xlsx (calculadores) -------------------


def _xlsx_con(tmp_path: pathlib.Path, nombre: str, partes: dict[str, bytes | str]) -> pathlib.Path:
    import zipfile

    ruta = tmp_path / nombre
    with zipfile.ZipFile(ruta, "w") as z:
        for n, d in partes.items():
            z.writestr(n, d)
    return ruta


def _hoja(*celdas: str) -> dict[str, str]:
    fila = "".join(celdas)
    return {"xl/worksheets/sheet1.xml": f"<worksheet><sheetData><row r='1'>{fila}</row></sheetData></worksheet>"}


def _digito(siete: str) -> str:
    return str((10 - sum(int(d) * p for d, p in zip(siete, (2, 9, 8, 7, 6, 3, 4), strict=True)) % 10) % 10)


def test_la_guarda_ve_una_cedula_sin_puntos_en_una_celda(tmp_path) -> None:
    """Una cédula escrita como número, sin puntos ni guión, que es como llegó una en el calculador 2225."""
    ci8 = "1234567" + _digito("1234567")
    motivos = publicar.revisar(_xlsx_con(tmp_path, "a.xlsx", _hoja(f'<c r="B6" s="3"><v>{ci8}</v></c>')))
    assert any("sin puntos" in m and "B6" in m for m in motivos)
    assert not any(ci8 in m for m in motivos), "la guarda dice dónde está, no copia el número"
    # Con 7 cifras no hay verificador con qué descartar: se reporta.
    assert publicar.revisar(_xlsx_con(tmp_path, "b.xlsx", _hoja('<c r="B7"><v>2345678</v></c>')))
    # Y también escrita como texto, de las dos formas en que Excel guarda un texto.
    compartido = {**_hoja('<c r="A1" t="s"><v>0</v></c>'), "xl/sharedStrings.xml": f"<sst><si><t>{ci8}</t></si></sst>"}
    assert publicar.revisar(_xlsx_con(tmp_path, "c.xlsx", compartido))
    en_linea = _hoja(f'<c r="A1" t="inlineStr"><is><t>{ci8}</t></is></c>')
    assert publicar.revisar(_xlsx_con(tmp_path, "d.xlsx", en_linea))


def test_la_guarda_no_se_llena_de_falsos_positivos_con_numeros_de_excel(tmp_path) -> None:
    """Fechas en serie (5 cifras), importes, la UR, años y un entero de 8 cifras con verificador que no cierra."""
    malo = "1234567" + str((int(_digito("1234567")) + 1) % 10)
    celdas = [
        '<c r="A1"><v>46357</v></c>',  # fecha en serie de Excel (diciembre de 2026)
        '<c r="A2"><v>1951.01</v></c>',  # valor de la UR
        '<c r="A3"><v>12345678.5</v></c>',  # importe con decimales
        '<c r="A4"><v>2026</v></c>',
        f'<c r="A5"><v>{malo}</v></c>',  # 8 cifras y el verificador no cierra: un importe, no una cédula
        '<c r="A6"><f>+SUM(A1:A4)</f><v>12345678</v></c>',  # una fórmula cuyo caché da 8 cifras
        '<c r="A7" t="s"><v>0</v></c>',
        '<c r="A8" t="n"/>',
    ]
    partes = {**_hoja(*celdas), "xl/sharedStrings.xml": "<sst><si><t>Cant. Integrantes 23456789 UR</t></si></sst>"}
    assert publicar.revisar(_xlsx_con(tmp_path, "limpio.xlsx", partes)) == []


def test_la_guarda_ve_comentarios_miniatura_impresora_empresa_y_rutas(tmp_path) -> None:
    partes = {
        **_hoja(),
        "xl/comments1.xml": "<comments><authors><author>Nombre Inventado</author></authors></comments>",
        "docProps/thumbnail.emf": b"emf",
        "xl/printerSettings/printerSettings1.bin": b"bin",
        "docProps/app.xml": "<Properties><Company>Empresa Inventada</Company></Properties>",
        "xl/externalLinks/externalLink1.xml": '<externalLink Target="Z:\\carpeta\\libro.xlsx"/>',
    }
    texto = " | ".join(publicar.revisar(_xlsx_con(tmp_path, "sucio.xlsx", partes)))
    for esperado in ("autor de un comentario", "miniatura", "printerSettings", "empresa", "ruta de la máquina"):
        assert esperado in texto, esperado
    ok = {
        **_hoja(),
        "xl/comments1.xml": "<comments><authors><author>ANV</author></authors></comments>",
        "docProps/app.xml": "<Properties><Company>ANV</Company></Properties>",
    }
    assert publicar.revisar(_xlsx_con(tmp_path, "limpio.xlsx", ok)) == []
