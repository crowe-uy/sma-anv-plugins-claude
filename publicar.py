#!/usr/bin/env python3
"""La guarda de datos personales del repositorio.

Uso:  python publicar.py                   revisa lo que se va a publicar
      python publicar.py --version 0.7.0   además, fija la versión en plugin.json

El plugin se edita acá mismo, en `plugins/anv-subsidios/`. Este script ya no
copia nada: revisa archivo por archivo el plugin y los tests, y sale con error
si encuentra algo que parece una cédula, un mail, una ruta de caso real, el
nombre de una persona del corpus o el de una de sus cooperativas. Se corre antes de cada commit.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import zipfile

REPO = pathlib.Path(__file__).resolve().parent
PLUGIN = REPO / "plugins/anv-subsidios"
# Todo lo que se versiona y puede llevar un dato copiado de un caso.
REVISAR = [PLUGIN, REPO / "tests"]

# No se revisa: artefactos, resultados de pruebas, nada generado.
EXCLUIR_DIR = {"__pycache__", ".git", "node_modules", "results", "evals", ".pytest_cache", ".ruff_cache"}
EXCLUIR_SUF = {".pyc", ".pyo", ".log"}

# Una cédula uruguaya con puntos y guión. El ejemplo que sí viaja usa cédulas
# sintéticas (1.234.567-0 y siguientes), así que se permiten explícitamente.
CEDULA = re.compile(r"\b\d{1,3}\.\d{3}\.\d{3}-\d\b")
CEDULAS_OK = {f"{n}.234.567-{n - 1}" for n in range(1, 10)}
# Y las dos que usan `validar.py` y `normalizar-vocabulario.py` para explicar el
# digito verificador: 9.876.543-8 es valida y 9.876.543-1 es el contraejemplo
# —bien formada e imposible—. Verificado contra el corpus: cero coincidencias.
CEDULAS_OK |= {"9.876.543-8", "9.876.543-1"}
MAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.\w{2,}\b")
MAILS_OK = {"correo@ejemplo.uy"}
# Una ruta de caso real delata el paquete del que salió.
CASO = re.compile(r"casos[/\\]20\d\d-")

# `.ps1` desde que el plugin trae `instalar.ps1`. Un formato que la guarda no
# revisa es un formato por donde puede salir un dato sin que nadie lo vea.
REVISABLES = {".md", ".json", ".yml", ".yaml", ".py", ".ps1", ".html", ".txt", ".toml"}
# Y `.xlsx` desde que viaja la plantilla de SIGB. Un documento de Office es un
# zip de XML: se revisa el texto de adentro, y además lo que Office anota solo
# —quién lo editó y en qué carpeta—. El template original traía las dos cosas.
OFFICE = {".xlsx", ".docx"}
AUTORES_OK = {"", "anv"}

# Un nombre de persona, como viene en los nombres de archivo del corpus:
# «95_Nombre_Apellido_680-0003.jpg». Dos cosas, las dos aprendidas a golpes:
#
#   - ni `\b` adelante ni atras. `_` es caracter de palabra, asi que `\bNombre`
#     NO matchea ahi. Con `\b` esta busqueda devuelve cero contra todos los
#     nombres del corpus, que es exactamente lo que le pasaba a la guarda de
#     `sincronizar-plugin.py`: firmaba en vacio y dejo pasar ocho nombres reales
#     a la documentacion del plugin.
#   - las dos mitades con MAYUSCULA inicial. Es lo que separa a una persona
#     —`Nombre_Apellido`, `DeNombre_Apellido`— de una etiqueta del dominio
#     —`ingresos_informales`, `antel_movil`—, que aca siempre va en snake_case
#     minuscula. Sin eso son 14 falsos positivos por fuga real, que es la forma
#     mas rapida de que alguien apague el chequeo.
LETRA = "A-Za-zÁÉÍÓÚÑáéíóúñ"
MAYUS = "A-ZÁÉÍÓÚÑ"
NOMBRE_ARCHIVO = re.compile(f"(?<![{LETRA}])[{MAYUS}][{LETRA}]{{2,}}_[{MAYUS}][{LETRA}]{{2,}}(?![{LETRA}])")
# Rotulos con que alguien separo los PDF del corpus: capitalizados, pero no
# identifican a nadie. Explicitos y uno por uno, no por umbral.
PARES_GENERICOS = {
    "facturas_ute",
    "historia_laboral",
    "division_cuotas",
    "casa_socio",
    "acta_asamblea",
    "cuadro_division",
    "declaracion_jurada",
    "certificado_contador",
    "negativo_actividad",
    "consulta_actividad",
    "recibo_sueldo",
    "libreta_matrimonio",
    "partida_nacimiento",
    "carne_salud",
}
# Donde esta el corpus: adentro de este repo, pero fuera de git —el
# `.gitignore` bloquea `casos/`—. Se puede cambiar, no saltear en silencio.
CORPUS = REPO / "anv-subsidios/casos"


def nombres_del_corpus(casos: pathlib.Path) -> set[str]:
    """Los nombres de persona que aparecen en los nombres de archivo del corpus."""
    nombres = set()
    for f in casos.rglob("*"):
        if f.is_dir():
            continue
        for m in NOMBRE_ARCHIVO.findall(f.name):
            if m.lower() not in PARES_GENERICOS:
                nombres.add(m.lower())
    return nombres


def cooperativas_del_corpus(casos: pathlib.Path) -> set[str]:
    """Las siglas de las cooperativas del corpus, en minúscula.

    Salen de los nombres de carpeta de `casos/<mes>/` y de la tabla de
    equivalencias `casos/CLAVES-paquetes.md`, que nombra además a las que ya no
    están en el disco. Ninguna de las dos fuentes se versiona: este archivo no
    puede traer la lista escrita.
    """
    candidatos = [p.name for p in casos.glob("*/*") if p.is_dir()]
    claves = casos / "CLAVES-paquetes.md"
    if claves.is_file():
        candidatos += re.findall(r"^\| P\d+ \| (.+?) \|", claves.read_text(encoding="utf-8"), re.M)
    siglas = set()
    for nombre in candidatos:
        sigla = re.match(f"[{LETRA}]+", nombre)
        if sigla and len(sigla.group(0)) >= 6:
            siglas.add(sigla.group(0).lower())
    return siglas


# El dígito verificador de la cédula uruguaya sale de los otros siete con estos pesos
# (los mismos de `validar.py`; este script no importa del plugin).
_PESOS_CI = (2, 9, 8, 7, 6, 3, 4)
_CELDA_XLSX = re.compile(r'<c r="([A-Z]+\d+)"([^>]*?)(?:/>|>(.*?)</c>)', re.S)
# Una ruta de Windows (`S:\COOPS\`) o de red (`\\servidor\impresora`) adentro del XML.
RUTA_LOCAL = re.compile(r'(?<![A-Za-z])[A-Za-z]:\\{1,2}[^\s<"]|\\\\[\w.-]+\\[^\s<"]')
# Lo que Office guarda por su cuenta y puede llevar un nombre, una máquina o una captura.
PARTES_DE_OFFICE = (
    (re.compile(r"docProps/thumbnail\."), "una miniatura (docProps/thumbnail): la imagen de la hoja al guardarla"),
    (re.compile(r"xl/printerSettings/"), "la configuración de impresora (printerSettings): usuario y equipo"),
)


def _cedula_posible(digitos: str) -> bool:
    """Si un entero de 7 u 8 cifras puede ser una cédula sin puntos.

    Una cédula completa son 7 cifras + verificador, así que de 8 cifras sólo cuenta
    si el verificador cierra: ahí cae el 90% de los importes y de los códigos. De 7
    cifras no hay con qué descartar (puede ser la cédula sin verificador, o una
    vieja de 6 cifras con él): se reporta siempre. Las fechas en serie de Excel no
    llegan a 7 cifras (el año 4637 es 1.000.000), así que no entran.
    """
    if not re.fullmatch(r"\d{7,8}", digitos):
        return False
    if len(digitos) == 7:
        return True
    suma = sum(int(d) * p for d, p in zip(digitos[:7], _PESOS_CI, strict=True))
    return str((10 - suma % 10) % 10) == digitos[7]


def cedulas_sin_puntos(z: zipfile.ZipFile) -> list[str]:
    """Dónde hay un entero con forma de cédula sin puntos, como `xl/worksheets/sheet3.xml!B6`.

    Mira las constantes numéricas de las hojas, y los textos que son SÓLO un
    número así; no las fórmulas. Nunca devuelve el número: sólo dónde está.
    """
    donde: list[str] = []
    nombres = z.namelist()
    compartidas: list[str] = []
    if "xl/sharedStrings.xml" in nombres:
        sst = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
        for si in re.findall(r"<si>(.*?)</si>", sst, re.S):
            compartidas.append("".join(re.findall(r"<t[^>]*>([^<]*)</t>", si)).strip())
    for n in nombres:
        if not re.fullmatch(r"xl/worksheets/[^/]+\.xml", n):
            continue
        for ref, atributos, cuerpo in _CELDA_XLSX.findall(z.read(n).decode("utf-8", "replace")):
            if "<f" in cuerpo:
                continue
            tipo = re.search(r'\bt="(\w+)"', atributos)
            v = re.search(r"<v>([^<]*)</v>", cuerpo)
            if tipo is None or tipo.group(1) == "n":
                valor = v.group(1) if v else ""
            elif tipo.group(1) == "s" and v and v.group(1).isdigit() and int(v.group(1)) < len(compartidas):
                valor = compartidas[int(v.group(1))]
            elif tipo.group(1) == "inlineStr":
                valor = "".join(re.findall(r"<t[^>]*>([^<]*)</t>", cuerpo)).strip()
            else:
                continue
            if _cedula_posible(valor):
                donde.append(f"{n}!{ref}")
    return donde


def texto_de_office(p: pathlib.Path) -> tuple[str, list[str]]:
    """(el texto de los XML de un `.xlsx` o `.docx`, lo que Office anotó solo y no debería viajar)."""
    try:
        with zipfile.ZipFile(p) as z:
            texto = "\n".join(
                z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith((".xml", ".rels"))
            )
            partes = z.namelist()
            sin_puntos = cedulas_sin_puntos(z) if p.suffix.lower() == ".xlsx" else []
    except (OSError, zipfile.BadZipFile) as e:
        return "", [f"no se puede abrir para revisarlo: {e}"]
    motivos = []
    autores = {a.strip() for a in re.findall(r"<(?:dc:creator|cp:lastModifiedBy)>([^<]*)<", texto)}
    if raros := sorted(a for a in autores if a.lower() not in AUTORES_OK):
        motivos.append(f"el nombre de quien lo editó: {raros[:2]} (dejá «ANV»)")
    # Los comentarios de una celda llevan su autor, y el nombre vuelve a aparecer dentro del texto.
    comentaristas = {a.strip() for a in re.findall(r"<author>([^<]*)</author>", texto)}
    comentaristas |= {a.strip() for a in re.findall(r'displayName="([^"]*)"', texto)}
    if raros := sorted(a for a in comentaristas if a.lower() not in AUTORES_OK):
        motivos.append(f"el autor de un comentario de celda: {raros[:2]} (dejá «ANV»)")
    empresas = {e.strip() for e in re.findall(r"<Company>([^<]*)</Company>", texto)}
    if raros := sorted(e for e in empresas if e.lower() not in AUTORES_OK):
        motivos.append(f"la empresa de las propiedades del archivo: {raros[:2]} (dejá «ANV»)")
    if "absPath" in texto:
        motivos.append("la carpeta de la máquina donde se guardó (absPath)")
    elif RUTA_LOCAL.search(texto):
        motivos.append("una ruta de la máquina o de la red (letra de unidad o \\\\servidor)")
    for patron, que in PARTES_DE_OFFICE:
        if any(patron.match(n) for n in partes):
            motivos.append(que)
    if sin_puntos:
        motivos.append(f"un número de 7 u 8 cifras con forma de cédula sin puntos, en {sin_puntos[:3]}")
    return texto, motivos


def revisar(
    p: pathlib.Path,
    nombres: frozenset[str] | set[str] = frozenset(),
    cooperativas: frozenset[str] | set[str] = frozenset(),
) -> list[str]:
    """Devuelve los motivos por los que este archivo no debería publicarse.

    Revisa el texto entero del archivo, así que una clave de JSON armada con un
    dato cae igual que un valor.
    """
    motivos = []
    if p.suffix.lower() in OFFICE:
        s, motivos = texto_de_office(p)
    elif p.suffix.lower() not in REVISABLES:
        return []
    else:
        try:
            s = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            return []
    ci = set(CEDULA.findall(s)) - CEDULAS_OK
    if ci:
        motivos.append(f"cédulas que no son las del ejemplo: {sorted(ci)[:4]}")
    mails = set(MAIL.findall(s)) - MAILS_OK
    if mails:
        motivos.append(f"mails: {sorted(mails)[:3]}")
    if CASO.search(s):
        motivos.append("una ruta a un caso real (casos/AAAA-mes/...)")
    personas = {m for m in NOMBRE_ARCHIVO.findall(s) if m.lower() in nombres}
    if personas:
        motivos.append(f"el nombre de una persona del corpus: {sorted(personas)[:3]}")
    # Una cooperativa no es una persona, pero cooperativa más número de socio
    # señala un caso. En el repo los paquetes se nombran P1, P2…
    palabras = {m.lower() for m in re.findall(f"[{LETRA}]{{6,}}", s)}
    halladas = palabras & set(cooperativas)
    if halladas:
        motivos.append(f"el nombre de una cooperativa del corpus: {sorted(halladas)[:3]} (va P1, P2…)")
    return motivos


def archivos(raiz: pathlib.Path):
    """Los archivos de `raiz` que se versionan, en orden."""
    for p in sorted(raiz.rglob("*")):
        if not p.is_file():
            continue
        if any(x in EXCLUIR_DIR for x in p.relative_to(raiz).parts[:-1]):
            continue
        if p.suffix.lower() in EXCLUIR_SUF:
            continue
        yield p


def main() -> int:
    ap = argparse.ArgumentParser(description="La guarda de datos personales del repositorio.")
    ap.add_argument("--version", help="fija la versión en plugin.json")
    ap.add_argument("--corpus", default=str(CORPUS), help="dónde está casos/, para cruzar nombres de persona")
    ap.add_argument("--sin-corpus", action="store_true", help="revisar SIN cruzar nombres de persona, a sabiendas")
    args = ap.parse_args()

    ruta_manifiesto = PLUGIN / ".claude-plugin/plugin.json"
    if not ruta_manifiesto.is_file():
        sys.exit(f"No encuentro el plugin en {PLUGIN}")
    manifiesto = json.loads(ruta_manifiesto.read_text(encoding="utf-8"))
    print(f"{manifiesto['name']} {args.version or manifiesto['version']}")

    casos = pathlib.Path(args.corpus).expanduser()
    nombres: set[str] = set()
    cooperativas: set[str] = set()
    if casos.is_dir():
        nombres = nombres_del_corpus(casos)
        cooperativas = cooperativas_del_corpus(casos)
        print(f"  corpus: {len(nombres)} nombres de persona y {len(cooperativas)} cooperativas para cruzar")
    elif args.sin_corpus:
        print(f"  SIN CRUZAR NOMBRES: no existe {casos}")
        print("     Lo pediste con --sin-corpus. Es justo el chequeo que dejó")
        print("     pasar ocho nombres de personas reales a la documentación.")
    else:
        sys.exit(
            f"No encuentro el corpus en {casos}.\n"
            "El cruce de nombres de persona no puede correr sin él, y es el\n"
            "único que atrapa un nombre suelto en un comentario. Pasá\n"
            "--corpus <ruta>, o --sin-corpus si de verdad querés revisar\n"
            "sin ese chequeo."
        )

    todos = [p for raiz in REVISAR if raiz.is_dir() for p in archivos(raiz)]
    problemas = {}
    for p in todos:
        motivos = revisar(p, nombres, cooperativas)
        if motivos:
            problemas[p.relative_to(REPO).as_posix()] = motivos

    if problemas:
        print("\nNO SE PUBLICA. Hay archivos con datos que no pueden salir:")
        for ruta, motivos in problemas.items():
            print(f"  {ruta}")
            for x in motivos:
                print(f"      {x}")
        print("\nSi alguno es un falso positivo, agregalo a las excepciones de este")
        print("script a propósito — no lo publiques 'por esta vez'.")
        return 1

    sin_cruce = "" if nombres else " (sin cruzar nombres)"
    print(f"  {len(todos)} archivos revisados, ninguno con datos personales{sin_cruce}")

    if args.version:
        manifiesto["version"] = args.version
        ruta_manifiesto.write_text(json.dumps(manifiesto, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"  versión fijada en {args.version}")

    print("\n  Siguiente: claude plugin validate --strict ./plugins/anv-subsidios")
    print("             git add -A && git commit && claude plugin tag --push")
    return 0


if __name__ == "__main__":
    sys.exit(main())
