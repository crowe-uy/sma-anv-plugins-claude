"""Las cuatro plantillas de calculador que viajan con el plugin, su huella y el limpiador.

Las plantillas reales se miran por dentro (con `zipfile`); el limpiador se prueba
con libros mínimos armados acá, con datos inventados.
"""

from __future__ import annotations

import io
import pathlib
import re
import xml.etree.ElementTree as ET
import zipfile

import huella_plantilla as hp
import pytest

import publicar

CODIGOS = ("2222", "2223", "2224", "2225")


@pytest.fixture(scope="module")
def limpiador(herramienta):
    return herramienta("limpiar-plantilla")


def _zip(ruta: pathlib.Path):
    return zipfile.ZipFile(ruta)


# --- las plantillas del plugin -----------------------------------------------


def test_estan_las_cuatro_plantillas() -> None:
    for codigo in CODIGOS:
        assert hp.ruta_plantilla(codigo).is_file(), f"falta plantillas/calculadores/{codigo}.xlsx"
    assert set(hp.cargar_huellas()) == set(CODIGOS)


@pytest.mark.parametrize("codigo", CODIGOS)
def test_la_plantilla_coincide_con_su_huella(codigo: str) -> None:
    """Fórmulas, rótulos, rangos con nombre, celdas y combinadas: iguales a lo guardado."""
    assert hp.verificar(codigo) == []
    assert hp.codigo_de(hp.ruta_plantilla(codigo).read_bytes()) == codigo


@pytest.mark.parametrize("codigo", CODIGOS)
def test_conserva_sus_formulas_y_sus_rangos_con_nombre(codigo: str) -> None:
    est = hp.leer_estructura(hp.ruta_plantilla(codigo).read_bytes())
    assert set(est["hojas"]) == {"CALCULADOR", "VALORES", "INGRESOS"}
    assert any(n.lower().startswith("tipocalc|") and n.endswith("|CALCULADOR!$A$1") for n in est["nombres"]), (
        "el rango con nombre TipoCALC (el 2223 lo escribe TipoCalc) apunta a A1"
    )
    assert est["hojas"]["CALCULADOR"]["formulas"], "la hoja CALCULADOR perdió sus fórmulas"
    assert any(f[3].startswith("+SUBTOTAL(9,N") for f in est["hojas"]["INGRESOS"]["formulas"].values()), (
        "INGRESOS!N4 suma los promedios de los cuadros"
    )
    if codigo == "2222":
        assert {n.split("|")[0] for n in est["nombres"]} >= {"NroSocio", "CuotaEfectivaMVD", "CuotaEfectivaINT"}


@pytest.mark.parametrize("codigo", CODIGOS)
def test_las_celdas_de_entrada_estan_vacias(codigo: str) -> None:
    """Las únicas constantes numéricas son el código de A1 y los porcentajes fijos de afectación."""
    est = hp.leer_estructura(hp.ruta_plantilla(codigo).read_bytes())
    assert est["hojas"]["VALORES"]["constantes"] == {}
    assert est["hojas"]["INGRESOS"]["constantes"] == {}, "una celda de INGRESOS trae un dato"
    permitidas = {k: v for k, v in est["hojas"]["CALCULADOR"]["constantes"].items() if k != "A1"}
    assert all(0 < float(v) < 1 for v in permitidas.values()), permitidas
    assert est["hojas"]["CALCULADOR"]["constantes"]["A1"] == codigo
    # Los 2224 y 2225 traían 1 integrante y valores de 2022-2023 precargados.
    assert "D37" not in est["hojas"]["CALCULADOR"]["constantes"]


@pytest.mark.parametrize("codigo", CODIGOS)
def test_no_trae_metadatos_de_nadie(codigo: str) -> None:
    ruta = hp.ruta_plantilla(codigo)
    with _zip(ruta) as z:
        nombres = z.namelist()
        assert z.testzip() is None
        assert not [n for n in nombres if n.startswith(("docProps/thumbnail", "xl/printerSettings"))]
        core = z.read("docProps/core.xml").decode("utf-8")
        assert re.findall(r"<dc:creator>([^<]*)<", core) == ["ANV"]
        assert re.findall(r"<cp:lastModifiedBy>([^<]*)<", core) == ["ANV"]
        assert "absPath" not in z.read("xl/workbook.xml").decode("utf-8")
        for n in nombres:
            if re.fullmatch(r"xl/comments\d*\.xml", n):
                assert set(re.findall(r"<author>([^<]*)</author>", z.read(n).decode("utf-8"))) == {"ANV"}
    assert publicar.revisar(ruta) == [], "la guarda de publicar.py las rechaza"


@pytest.mark.parametrize("codigo", CODIGOS)
def test_el_xml_sigue_bien_formado_y_con_sus_prefijos(codigo: str) -> None:
    """Reescribir una hoja con ElementTree borra prefijos que `mc:Ignorable` sigue nombrando."""
    with _zip(hp.ruta_plantilla(codigo)) as z:
        for n in z.namelist():
            if not n.endswith((".xml", ".rels", ".vml")):
                continue
            texto = z.read(n).decode("utf-8")
            ET.fromstring(texto.encode("utf-8"))
            for lista in re.findall(r'mc:Ignorable="([^"]*)"', texto):
                for prefijo in lista.split():
                    assert f"xmlns:{prefijo}=" in texto, f"{n}: {prefijo} está en mc:Ignorable y no declarado"
        # Y ninguna relación apunta a una parte que ya no está.
        for n in (x for x in z.namelist() if x.endswith(".rels")):
            base = pathlib.PurePosixPath(n).parent.parent
            for destino in re.findall(r'Target="([^"]+)"', z.read(n).decode("utf-8")):
                if destino.startswith(("http", "#")):
                    continue
                ruta = pathlib.PurePosixPath(destino.lstrip("/")) if destino.startswith("/") else base / destino
                partes = []
                for p in ruta.parts:
                    if p == "..":
                        partes.pop()
                    else:
                        partes.append(p)
                assert "/".join(partes) in z.namelist(), f"{n} apunta a {destino}, que no está"


def test_una_plantilla_cambiada_se_detecta(tmp_path) -> None:
    """Si la ANV cambia una fórmula, la huella lo dice y dice dónde."""
    origen = hp.ruta_plantilla("2223")
    copia = tmp_path / "2223.xlsx"
    with _zip(origen) as z, zipfile.ZipFile(copia, "w", zipfile.ZIP_DEFLATED) as out:
        for n in z.namelist():
            datos = z.read(n)
            if n == "xl/worksheets/sheet1.xml":
                assert b"VALORES!E6" in datos
                datos = datos.replace(b"VALORES!E6", b"VALORES!F6", 1)
            out.writestr(n, datos)
    motivos = hp.verificar("2223", carpeta=tmp_path, huellas=hp.HUELLAS)
    assert motivos == ["cambió «CALCULADOR/formulas»"]
    with pytest.raises(hp.PlantillaCambiada, match="revisá el mapeo"):
        hp.exigir("2223", carpeta=tmp_path, huellas=hp.HUELLAS)
    assert hp.exigir("2224") == hp.ruta_plantilla("2224")


def test_la_huella_no_mira_los_valores_en_cache() -> None:
    """El valor que Excel dejó guardado en una fórmula no cuenta: sólo la fórmula."""
    origen = hp.ruta_plantilla("2225").read_bytes()
    entrada = zipfile.ZipFile(io.BytesIO(origen))
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w") as z:
        for n in entrada.namelist():
            z.writestr(n, entrada.read(n).replace(b"<v>#DIV/0!</v>", b"<v>1</v>"))
    assert salida.getvalue() != origen
    assert hp.huella(salida.getvalue())["sha256"] == hp.huella(origen)["sha256"]


# --- el limpiador, con libros armados acá -------------------------------------

_NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
_NS_R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def _libro_sucio(ruta: pathlib.Path) -> bytes:
    """Un libro mínimo con todo lo que el limpiador tiene que sacar. Todo inventado."""
    hoja1 = (
        f'<worksheet {_NS} {_NS_R}><sheetData>'
        '<row r="1"><c r="A1" s="1"><v>2299</v></c></row>'
        '<row r="2"><c r="D22" s="5"><v>0.2</v></c><c r="D37" s="6"><v>1</v></c>'
        '<c r="D40" s="7"><f>+INGRESOS!N4</f><v>0</v></c><c r="D41" s="8" t="s"><v>0</v></c></row>'
        '</sheetData><pageSetup paperSize="9" r:id="rId1"/></worksheet>'
    )
    hoja2 = (
        f'<worksheet {_NS}><sheetData><row r="6"><c r="A6" s="9"><v>2023</v></c>'
        '<c r="C6" s="13" t="n"><v>5315.43</v></c><c r="D6" s="13"/></row></sheetData></worksheet>'
    )
    hoja3 = (
        f'<worksheet {_NS}><sheetData><row r="6"><c r="B6" s="2"><v>11111111</v></c>'
        '<c r="C6"><f>+SUM(B6:B7)</f><v>3</v></c></row></sheetData></worksheet>'
    )
    libro = (
        f'<workbook {_NS} {_NS_R} xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:x15ac="http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac">'
        '<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        '<mc:Choice Requires="x15"><x15ac:absPath url="S:\\CARPETA\\"/></mc:Choice></mc:AlternateContent>'
        '<sheets><sheet name="CALCULADOR" sheetId="1" r:id="rId1"/><sheet name="VALORES" sheetId="2" r:id="rId2"/>'
        '<sheet name="INGRESOS" sheetId="3" r:id="rId3"/></sheets>'
        '<definedNames><definedName name="TipoCALC">CALCULADOR!$A$1</definedName></definedNames>'
        '<calcPr calcId="191029"/></workbook>'
    )
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    rels_libro = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in (1, 2, 3)
        )
        + "</Relationships>"
    )
    rels_hoja1 = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{rel}/printerSettings" Target="../printerSettings/printerSettings1.bin"/>'
        f'<Relationship Id="rId2" Type="{rel}/comments" Target="../comments1.xml"/></Relationships>'
    )
    rels_hoja2 = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{rel}/printerSettings" Target="../printerSettings/printerSettings2.bin"/>'
        "</Relationships>"
    )
    rels_raiz = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"'
        ' Target="docProps/thumbnail.emf"/></Relationships>'
    )
    tipos = (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="bin" ContentType="application/vnd.openxmlformats-officedocument.'
        'spreadsheetml.printerSettings"/>'
        '<Default Extension="emf" ContentType="image/x-emf"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="x"/></Types>'
    )
    comentarios = (
        f'<comments {_NS}><authors><author>Fulano Inventado</author><author>mengano</author></authors><commentList>'
        '<comment ref="D40" authorId="0"><text><r><t>Fulano Inventado:</t></r><r><t>texto</t></r></text></comment>'
        '<comment ref="D41" authorId="1"><text><r><t>mengano:</t></r></text></comment></commentList></comments>'
    )
    core = (
        '<cp:coreProperties xmlns:cp="c" xmlns:dc="d"><dc:creator>Fulano Inventado</dc:creator>'
        "<cp:lastModifiedBy>Zutana Inventada</cp:lastModifiedBy></cp:coreProperties>"
    )
    app = '<Properties><Company>Empresa Inventada</Company></Properties>'
    sst = f'<sst {_NS}><si><t>rótulo</t></si></sst>'
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", tipos)
        z.writestr("_rels/.rels", rels_raiz)
        z.writestr("xl/workbook.xml", libro)
        z.writestr("xl/_rels/workbook.xml.rels", rels_libro)
        z.writestr("xl/worksheets/sheet1.xml", hoja1)
        z.writestr("xl/worksheets/sheet2.xml", hoja2)
        z.writestr("xl/worksheets/sheet3.xml", hoja3)
        z.writestr("xl/worksheets/_rels/sheet1.xml.rels", rels_hoja1)
        z.writestr("xl/worksheets/_rels/sheet2.xml.rels", rels_hoja2)
        z.writestr("xl/comments1.xml", comentarios)
        z.writestr("xl/sharedStrings.xml", sst)
        z.writestr("xl/printerSettings/printerSettings1.bin", b"\x00u\x00s\x00u\x00a\x00r\x00i\x00o\x00")
        z.writestr("xl/printerSettings/printerSettings2.bin", b"\x00")
        z.writestr("docProps/thumbnail.emf", b"emf")
        z.writestr("docProps/core.xml", core)
        z.writestr("docProps/app.xml", app)
    return ruta.read_bytes()


def test_el_limpiador_saca_lo_personal_y_deja_lo_demas(tmp_path, limpiador) -> None:
    sucio = _libro_sucio(tmp_path / "sucio.xlsx")
    assert publicar.revisar(tmp_path / "sucio.xlsx"), "el libro de prueba tiene que ser rechazado por la guarda"
    limpio, informe = limpiador.limpiar(sucio)
    assert informe
    (tmp_path / "limpio.xlsx").write_bytes(limpio)
    assert publicar.revisar(tmp_path / "limpio.xlsx") == []
    with zipfile.ZipFile(tmp_path / "limpio.xlsx") as z:
        assert z.testzip() is None
        nombres = z.namelist()
        assert not [n for n in nombres if "thumbnail" in n or "printerSettings" in n]
        assert "xl/worksheets/_rels/sheet2.xml.rels" not in nombres, "una relación vacía se saca"
        assert "printerSettings" not in z.read("xl/worksheets/_rels/sheet1.xml.rels").decode()
        assert "comments" in z.read("xl/worksheets/_rels/sheet1.xml.rels").decode()
        assert "r:id" not in z.read("xl/worksheets/sheet1.xml").decode().split("<pageSetup")[1]
        tipos = z.read("[Content_Types].xml").decode()
        assert "Extension=\"bin\"" not in tipos and "Extension=\"emf\"" not in tipos
        assert "Extension=\"xml\"" in tipos
        libro = z.read("xl/workbook.xml").decode()
        assert "absPath" not in libro
        assert 'fullCalcOnLoad="1"' in libro
        assert "<definedName name=\"TipoCALC\">CALCULADOR!$A$1</definedName>" in libro
        assert "Inventad" not in z.read("docProps/core.xml").decode() + z.read("docProps/app.xml").decode()
        com = z.read("xl/comments1.xml").decode()
        assert com.count("<author>") == 1 and "<author>ANV</author>" in com
        assert 'authorId="1"' not in com and "<t>ANV:</t>" in com and "Inventado" not in com and "mengano" not in com
        hoja1 = z.read("xl/worksheets/sheet1.xml").decode()
        # Se conserva el código de A1 y el porcentaje fijo; se vacía el entero, con su estilo.
        assert '<c r="A1" s="1"><v>2299</v></c>' in hoja1
        assert '<c r="D22" s="5"><v>0.2</v></c>' in hoja1
        assert '<c r="D37" s="6"/>' in hoja1
        assert "<f>+INGRESOS!N4</f>" in hoja1 and 't="s"' in hoja1
        assert '<c r="A6" s="9"/>' in z.read("xl/worksheets/sheet2.xml").decode()
        assert '<c r="C6" s="13"/>' in z.read("xl/worksheets/sheet2.xml").decode()
        hoja3 = z.read("xl/worksheets/sheet3.xml").decode()
        assert '<c r="B6" s="2"/>' in hoja3 and "+SUM(B6:B7)" in hoja3
    antes, despues = hp.leer_estructura(sucio), hp.leer_estructura(limpio)
    for hoja in antes["hojas"]:
        for parte in ("formulas", "textos", "celdas", "combinadas"):
            assert antes["hojas"][hoja][parte] == despues["hojas"][hoja][parte], (hoja, parte)
    assert antes["nombres"] == despues["nombres"]
    assert hp.codigo_de(limpio) == "2299"


def test_el_limpiador_es_idempotente(tmp_path, limpiador) -> None:
    una, _ = limpiador.limpiar(_libro_sucio(tmp_path / "s.xlsx"))
    dos, informe = limpiador.limpiar(una)
    assert hp.huella(una) == hp.huella(dos)
    assert not any("vaciadas" in linea or "Office guarda" in linea for linea in informe)


def test_conservar_una_constante_a_pedido(tmp_path, limpiador) -> None:
    limpio, _ = limpiador.limpiar(_libro_sucio(tmp_path / "s.xlsx"), conservar=frozenset({"CALCULADOR!D37"}))
    assert hp.leer_estructura(limpio)["hojas"]["CALCULADOR"]["constantes"]["D37"] == "1"


def test_el_script_simula_y_con_aplicar_escribe_plantilla_y_huella(tmp_path, herramienta, monkeypatch, capsys) -> None:
    limp = herramienta("limpiar-plantilla")
    carpeta = tmp_path / "entrada"
    carpeta.mkdir()
    _libro_sucio(carpeta / "Calculador inventado.xlsx")
    destino = tmp_path / "salida"
    monkeypatch.setattr("sys.argv", ["limpiar-plantilla.py", str(carpeta), "--destino", str(destino)])
    assert limp.main() == 0
    assert "Simulado" in capsys.readouterr().out
    assert not destino.exists()
    monkeypatch.setattr("sys.argv", ["limpiar-plantilla.py", str(carpeta), "--destino", str(destino), "--aplicar"])
    assert limp.main() == 0
    assert (destino / "2299.xlsx").is_file() and (destino / "huellas.json").is_file()
    assert hp.verificar("2299", carpeta=destino) == []
