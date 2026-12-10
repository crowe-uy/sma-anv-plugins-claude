#!/usr/bin/env python3
"""Parsea el PDF de GAPEV (capa de texto) a JSON: cabezal + padron social.

No decide nada: transcribe la tabla. Canta cualquier renglon que no sepa leer.
Usa `pdftotext -table`, que es el unico modo que NO entrelaza las filas
envueltas: con `-layout` la cola de una fila cae debajo de la fila siguiente.

Uso:  python parsear-gapev.py <padron.pdf> <salida.json>

Lo llaman `cargar-gapev.py` y `preparar-paquete.py`; a mano casi nunca hace falta.
"""
import argparse
import hashlib
import json
import pathlib
import re
import subprocess


def argumentos() -> argparse.Namespace:
    """El PDF del padrón y dónde escribir el JSON."""
    ap = argparse.ArgumentParser(description="Parsea el PDF del padrón de GAPEV a JSON.")
    ap.add_argument("pdf", help="el PDF que imprime GAPEV, con capa de texto")
    ap.add_argument("salida", help="el JSON a escribir; si existe, se funde con lo que tenga")
    return ap.parse_args()


_args = argumentos()
pdf = _args.pdf
salida = pathlib.Path(_args.salida)


def texto(*flags):
    crudo = subprocess.run(["pdftotext", "-enc", "UTF-8", "-nopgbrk", *flags,
                            pdf, "-"], capture_output=True, text=True,
                           encoding="utf-8").stdout
    # El salto de pagina se pega al primer renglon de la pagina siguiente y le
    # rompe el anclaje `^` al integrante que cae ahi. -nopgbrk no alcanza.
    return crudo.replace("", "")


# ---------------------------------------------------------------- cabezal
crudo = texto("-f", "1", "-l", "1")
ETIQ = ["acta_constitucion", "estatutos_mvotma", "balance_spfc", "validez_spfc",
        "cierre_balance", "ultima_auditoria", "regularidad_emitido",
        "regularidad_valido_hasta", "ultimo_acto_eleccionario",
        "proximo_acto_eleccionario", "vigencia_representantes",
        "inicio_autoridades", "fin_autoridades", "socios_activos",
        "socios_inactivos", "total_socios"]
tras = crudo.split("Total de socios:", 1)[1]
valores = re.findall(r"\d{2}/\d{2}/\d{2,4}|//|\b\d{1,4}\b", tras)[:len(ETIQ)]
cabezal = dict(zip(ETIQ, valores, strict=False))
for k in ("socios_activos", "socios_inactivos", "total_socios"):
    if cabezal.get(k, "").isdigit():
        cabezal[k] = int(cabezal[k])
if cabezal.get("ultima_auditoria") == "//":
    cabezal["ultima_auditoria"] = None


def campo(pat, t=crudo):
    m = re.search(pat, t)
    return m.group(1).strip() if m else None


cabezal["cooperativa"] = campo(r"Cooperativa\s+(\d+\s+[^\n]+)")
cabezal["regimen"] = campo(r"R\u00e9gimen\s*\n+\s*(Usuarios|Propietarios)")
cabezal["modalidad"] = campo(r"Modalidad\s*\n+\s*([^\n]+)")
cabezal["correo_oficial"] = campo(r"Correo electr\u00f3nico\s*\n+\s*([\w.\-]+@[\w.\-]+)")
cabezal["etapa"] = campo(r"Etapa de Tramitaci\u00f3n\s+([^\n]+)")
cabezal["situacion_novacion"] = campo(r"Situaci\u00f3n de Novaci\u00f3n\s+([^\n]+)")
cabezal["estado"] = campo(r"\nEstado\s*\n+\s*([^\n]+)")

# ------------------------------------------------------------- autoridades
p2 = texto("-f", "2", "-l", "2")


def organo(nombre):
    m = re.search(r"C\.I\.((?:\s+\d{6,8})+)\s*\n\s*\n\s*Nombre Completo\s*\n\s*\n\s*"
                  + re.escape(nombre) + r" Tipo de Cargo\s*\n(.*?)(?=\n\s*C\.I\.|\Z)",
                  p2, re.S)
    if not m:
        return []
    cis = m.group(1).split()
    cuerpo = [linea.strip() for linea in m.group(2).split("\n") if linea.strip()]
    pares = [(cuerpo[i], cuerpo[i + 1]) for i in range(0, len(cuerpo) - 1, 2)]
    return [{"ci": ci, "nombre": n, "cargo": c} for ci, (n, c) in zip(cis, pares, strict=False)]


cabezal["representantes"] = organo("Representantes de la Cooperativa")
cabezal["consejo_directivo"] = organo("Integrantes del Consejo Directivo")
cabezal["comision_fiscal"] = organo("Integrantes de la Comisi\u00f3n Fiscal")
cabezal["comision_fomento"] = organo("Integrantes de la Comisi\u00f3n de Fomento")

# ----------------------------------------------------------- padron social
tabla = texto("-table")
RE_SOCIO = re.compile(r"^\s{2,}(\d{1,3})\s+(\d{4,6})\s+(\d{2}/\d{2}/\d{4})"
                      r"\s+(\d{2}/\d{2}/\d{4}|//)?\s*(.*)$")
# GAPEV imprime la fecha vacia como `//` o como `/  /`, y entonces la edad
# sale 0. La situacion puede traer dobles espacios adentro («Union libre o de
#  hecho»), asi que el corte con el sexo es `\s+[MF]\s`, no un doble espacio.
RE_MIEMBRO = re.compile(
    r"^(\d{1,2})\s+(\d{6,8})\s+(.+?)\s\s+"
    r"(\d{2}/\d{2}/\d{4}|/\s*/)\s+(\d{1,3})\s+(\S.*?)\s+"
    r"([MF])\s\s+(.*?)\s*$")
# Cuando la situacion desborda su columna, GAPEV le pega el sexo al final
# («Union Concubinaria reconF»). Mismo renglon, sin el espacio de separacion.
RE_MIEMBRO_PEGADO = re.compile(
    r"^(\d{1,2})\s+(\d{6,8})\s+(.+?)\s\s+"
    r"(\d{2}/\d{2}/\d{4}|/\s*/)\s+(\d{1,3})\s+(\S.*?)([MF])\s\s+(.*?)\s*$")

RE_PIE = re.compile(r"Fecha\s+\d{2}/\d{2}/\d{2}.*P\u00e1gina")

padron, actual, problemas = {}, None, []
espera_socio = False
for linea in tabla.split("\n"):
    if "Socio" in linea and "Familia" in linea:
        # Hasta encontrar el renglon del socio nuevo NO hay socio actual: si no,
        # un integrante de este cae en el nucleo del anterior. Pasa cuando el pie
        # de pagina se mete entre el encabezado y el renglon.
        espera_socio, actual = True, None
        continue
    if espera_socio:
        m = RE_SOCIO.match(linea)
        if m:
            n = int(m.group(1))
            if str(n) in padron:
                problemas.append(f"socio {n}: aparece dos veces en el padron")
            actual = {"socio": n, "familia": m.group(2), "ingreso": m.group(3),
                      "egreso": None if m.group(4) in (None, "//") else m.group(4),
                      "integrantes": []}
            padron[str(n)] = actual
            espera_socio = False
            continue
        if linea.strip() and not RE_PIE.search(linea) and not linea.lstrip().startswith("C.I."):
            problemas.append(f"encabezado sin renglon de socio -> {linea.strip()[:60]!r}")
            espera_socio = False
    if not linea.strip() or linea.lstrip().startswith("C.I.") or RE_PIE.search(linea):
        continue
    if actual is None:
        if re.match(r"^\s*\d{1,2}\s+\d{6,8}\s", linea):
            problemas.append(f"integrante sin socio -> {linea.strip()[:60]!r}")
        continue
    m = RE_MIEMBRO.match(linea) or RE_MIEMBRO_PEGADO.match(linea)
    if m:
        par, tit = m.group(8).rstrip(), None
        m2 = re.match(r"(.*?)\s*([SN])$", par)      # «...ParejaN» pegado
        if m2:
            par, tit = m2.group(1).strip(), m2.group(2)
        actual["integrantes"].append({
            "orden": int(m.group(1)), "ci": m.group(2), "nombre": m.group(3).strip(),
            "nacimiento": (m.group(4) if "/" in m.group(4)[1:-1] else None),
            "edad": int(m.group(5)), "estado_civil": m.group(6).strip(),
            "sexo": m.group(7), "parentesco": par,
            "titular": {"S": True, "N": False}.get(tit)})
        if tit is None:
            problemas.append(
                f"socio {actual['socio']}: sin titular -> {linea.strip()[:70]!r}")
    elif re.match(r"^\s*\d{1,2}\s+\d{6,8}\s", linea):
        problemas.append(
            f"socio {actual['socio']}: renglon ilegible -> {linea.strip()[:90]!r}")


for n, s in padron.items():
    ords = [x["orden"] for x in s["integrantes"]]
    if ords != list(range(1, len(ords) + 1)):
        problemas.append(f"socio {n}: ordenes no correlativos {ords}")
    cis = [x["ci"] for x in s["integrantes"]]
    if len(cis) != len(set(cis)):
        problemas.append(f"socio {n}: cedula repetida dentro del nucleo")

# De donde salio esto. Hace falta porque `cargar-gapev.py` escribe la procedencia
# de C03, C04, C10 y S05 en las fichas, y la tenia hardcodeada como "GAPEV.pdf" —
# un nombre que es falso en 4 de los 5 padrones del corpus. Una ficha que cita un
# archivo que no existe es peor que una que no cita ninguno.
_p = pathlib.Path(pdf).resolve()
try:
    _raiz = salida.resolve().parent
    if _raiz.name in ("db", "gapev"):
        _raiz = _raiz.parent if _raiz.name == "db" else _raiz.parent.parent
    _ruta = _p.relative_to(_raiz).as_posix()
except (ValueError, OSError):
    _ruta = pdf

_h = hashlib.md5()
with _p.open("rb") as _f:
    for _t in iter(lambda: _f.read(1 << 20), b""):
        _h.update(_t)
fuente = {"ruta": _ruta, "md5": _h.hexdigest()}

# Fundir, no pisar. Los JSON que ya existen traen claves que este script no
# produce —`identificacion` en un paquete, `actualizado` en dos— y un re-parseo
# las perdia en silencio. Sobreescribe sólo lo que es suyo.
nuevo = {}
if salida.exists():
    try:
        nuevo = json.loads(salida.read_text(encoding="utf-8"))
    except ValueError:
        nuevo = {}
    if not isinstance(nuevo, dict):
        nuevo = {}
# El padron tiene que traer tantos socios como el cabezal declara. Se imprimia la
# comparacion y no se contaba como problema, y eso era inocuo mientras la carga era
# manual: la analista veia el renglon. Ahora `preparar-paquete.py` carga solo si
# `problemas` esta vacio, asi que un padron parseado a medias se cargaria en
# silencio — y de ahi salen C10, C18, S05, S09 y S10. Medido: en un paquete del
# corpus el padron trae 122 entradas y el cabezal declara 123.
_declara = cabezal.get("total_socios")
if isinstance(_declara, int) and _declara != len(padron):
    problemas.append(
        f"el padron trae {len(padron)} socio(s) y el cabezal declara {_declara}: "
        f"faltan {abs(_declara - len(padron))}. Puede ser un renglon que no se supo "
        f"leer o una pagina que no entro al PDF; hasta resolverlo, los controles que "
        f"cuentan socios o integrantes saldrian mal.")

nuevo.update({"cabezal": cabezal, "padron": padron, "problemas": problemas,
              "fuente": fuente})
salida.write_text(json.dumps(nuevo, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"socios en el padron: {len(padron)}   (GAPEV declara {cabezal.get('total_socios')})")
print(f"integrantes: {sum(len(s['integrantes']) for s in padron.values())}")
print(f"problemas: {len(problemas)}")
for p in problemas[:20]:
    print("   ", p)
