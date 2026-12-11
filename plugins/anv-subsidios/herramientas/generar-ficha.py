#!/usr/bin/env python3
"""Genera el visor de fichas (index.html) para la carpeta de un paquete.

Uso:
  python generar-ficha.py "casos/<AÑO-MES>/<COOPERATIVA>"
  python generar-ficha.py "<paquete>" --visor ambos
  python generar-ficha.py "<paquete>" --anonimizar --salida ejemplo.html

Lee cooperativa.json y socio-*.json de la carpeta y escribe ahí mismo el visor,
`index.html`, con los datos y el catálogo embebidos.

`--visor` elige cuál armar: `nuevo` (por defecto) es el visor vigente; `anterior`
es el que se usó hasta la versión 0.7, y sale como `index-anterior.html`; `ambos`
deja los dos, cada uno con un enlace al otro. Escriben la misma ficha, así que
lo que se decide en uno se ve en el otro al recargar. Con `--salida X.html` y
`ambos`, el anterior sale como `X-anterior.html`.

El visor es el MISMO archivo para cualquier paquete: lo que cambia son los datos.
Por eso no se copia dentro de cada paquete — se regenera.
"""
import argparse
import json
import os
import pathlib
import re
import sys

import yaml

RAIZ = pathlib.Path(__file__).parent.parent

# Nombre legible de cada tipo de documento. Es el respaldo: el nombre bueno sale
# de catalogo/documentos.yml, que es la autoridad. Acá quedan los tipos que el
# catálogo todavía no declara (p. ej. "otro", que usan algunas fichas).
DOC_LABEL = {
    "correo": "Correo electrónico",
    "certificado_autoridades": "Certificado de Autoridades",
    "certificado_regularidad": "Certificado de Regularidad",
    "cert_notarial_autoridades": "Certificado Notarial de Autoridades",
    "acta_asamblea": "Acta de Asamblea",
    "f20": "Formulario F20",
    "cuadro_division": "Cuadro de División de Cuotas",
    "planilla_casa_socio": "Planilla casa-socio",
    "todos": "Transversales",
    "ninguno": "Dato de sistema externo",
    "f21": "Formulario F21",
    "cedulas": "Cédulas de Identidad",
    "bps": "BPS — respaldo general",
    "bps_hln": "Historia Laboral Nominada",
    "bps_negativo": "Negativo de Actividad",
    "bps_consulta_actividad": "Consulta de Actividad",
    "recibos": "Recibos de ingresos",
    "certificado_contador": "Certificado de Contador",
    "declaracion_informales": "DJ de Ingresos Informales",
    "servicios": "Recibos de servicios",
    "otro": "Otros comprobantes",
}

# Documentos que existen para subsanar la observación de otro: no son sección
# propia, se muestran dentro del documento que vinieron a remediar. Sale entero
# del `subsana:` de documentos.yml; queda vacío a propósito. Lo que había
# cableado acá decía que el comprobante de trámite ante el MVOT subsanaba el
# Certificado de Regularidad, y son dos trámites distintos: el del socio subsana
# el F21 y el de la cooperativa es `constancia_regularizacion_mvot`.
DOC_PADRE = {}

# Orden en que se analiza. Es el respaldo: el orden bueno es el `orden:` de
# documentos.yml. Gobierna las secciones y el índice lateral.
DOC_ORDER = [
    "todos", "correo", "certificado_autoridades", "certificado_regularidad",
    "acta_asamblea", "cert_notarial_autoridades", "f20", "cuadro_division",
    "planilla_casa_socio",
    "f21", "cedulas", "bps", "bps_hln", "bps_negativo", "bps_consulta_actividad",
    "recibos", "certificado_contador", "declaracion_informales", "servicios",
    "otro", "ninguno",
]

# Documentos que la analista lee en conjunto: no se entienden de a uno.
# Cada grupo es un panel que contiene una vista cruzada y, adentro, los paneles
# de sus documentos. El resto de los documentos siguen teniendo sección propia.
GRUPOS = [
    {
        "id": "solicitantes",
        "nombre": "Socios solicitantes",
        "nivel": "cooperativa",
        "orden": 19,
        "vista": "solicitantes",
        "documentos": ["acta_asamblea", "f20", "cuadro_division"],
        "porque": "El Acta aprueba, el F20 solicita y el Cuadro reparte la cuota. "
                  "C15 exige que listen los mismos socios: puestos uno al lado del "
                  "otro, la diferencia se ve sin saltar de sección.",
    },
    {
        "id": "ingresos",
        "nombre": "Ingresos del núcleo",
        "nivel": "socio",
        "orden": 30,
        "vista": "ingresos",
        "documentos": ["f21", "bps_hln", "recibos", "certificado_contador",
                       "declaracion_informales"],
        "porque": "Lo que el F21 declara se contrasta contra lo que BPS registra en "
                  "la Historia Laboral y contra lo que el socio prueba con los "
                  "recibos. Es el cruce que hacen S20 y S21.",
    },
    {
        "id": "respaldo_bps",
        "nombre": "Respaldo de BPS por integrante",
        "nivel": "socio",
        "orden": 40,
        "vista": "respaldo",
        "documentos": ["bps", "bps_negativo", "bps_consulta_actividad"],
        "porque": "S16 pide un respaldo de BPS por cada mayor de 18. Qué presentó "
                  "cada integrante se lee en una sola grilla, no documento por "
                  "documento.",
    },
]


def cargar_controles(extendido: bool = False) -> dict:
    """El catálogo es la autoridad: el visor sólo lo lee.

    `extendido` suma lo que sólo usa el visor vigente (`cede_a` y `aplica_a`); el
    actual recibe el catálogo de siempre, sin cambios.
    """
    cat = {}
    datos = yaml.safe_load((RAIZ / "catalogo/controles.yml").read_text(encoding="utf-8"))
    for c in datos["controles"]:
        cat[c["id"]] = {
            "nombre": c["nombre"],
            "documento": c["documento"],
            "campo": c.get("campo"),
            "entradas": c.get("entradas", []),
            "criterio": " ".join(str(c["criterio"]).split()),
            "ayuda": " ".join(str(c.get("ayuda", "")).split()),
            "umbral": " ".join(str(c.get("umbral", "")).split()),
            "efecto": c["efecto"],
            "decide": c.get("decide", "regla"),
            "fuente": c["fuente"],
            "sistema": c.get("sistema"),
            "remedia_con": c.get("remedia_con"),
            # Texto de observación del catálogo. Lo usa el flujo "el analista
            # verificó y NO cumple": ahí no hay texto propuesto por la skill.
            "observacion": " ".join(str(c.get("observacion", "")).split()),
            "campo_analista": " ".join(str(c.get("campo_analista", "")).split()),
            "campo_tipo": c.get("campo_analista_tipo"),
        }
        if extendido:
            cat[c["id"]]["aplica_a"] = c.get("aplica_a")
            cat[c["id"]]["retirado"] = c.get("estado") == "retirado"
            cat[c["id"]]["cede_a"] = [
                {"control": x["control"], "falta": " ".join(str(x.get("falta", "")).split())}
                for x in (c.get("cede_a") or [])
            ]
    return cat


def cargar_documentos():
    """documentos.yml: qué campos trae cada documento y de qué tipo es cada
    columna. El visor lo usa para titular, ordenar y formatear; cuando un campo
    no está declarado cae a inferir la forma del valor, como antes."""
    datos = yaml.safe_load((RAIZ / "catalogo/documentos.yml").read_text(encoding="utf-8"))
    docs = {}
    for clave, d in (datos.get("documentos") or {}).items():
        campos = {}
        for ck, cv in (d.get("campos") or {}).items():
            cv = cv or {}
            campos[ck] = {
                "etiqueta": cv.get("etiqueta", ck.replace("_", " ")),
                "forma": cv.get("forma", "pares"),
                # columnas: {nombre: {tipo: ...}} -> {nombre: "tipo"}
                "columnas": {k: (v or {}).get("tipo", "texto")
                             for k, v in (cv.get("columnas") or {}).items()},
            }
        docs[clave] = {
            "nombre": d.get("nombre", DOC_LABEL.get(clave, clave)),
            "nivel": d.get("nivel"),
            "orden": d.get("orden", 99),
            "aporta": d.get("aporta"),
            "nota": " ".join(str(d.get("nota", "")).split()),
            "instancias": d.get("instancias"),
            "subsana": d.get("subsana"),
            "aplica_a": d.get("aplica_a"),
            "campos": campos,
        }
    return docs


# ---------------------------------------------------------------- anonimizado

CI_RE = re.compile(r"\b\d{1,3}[.\s]?\d{3}[.\s]?\d{3}[-\s]?\d\b")
RUC_RE = re.compile(r"\b\d{12}\b")
MAIL_RE = re.compile(r"\b[\w.+-]+@[\w.-]+\.\w{2,}\b")

CAMPOS_NOMBRE = {"nombre", "nombres", "apellidos", "aclaracion", "titular",
                 "socio_titular", "razon_social", "declarante", "actividad",
                 "escribano", "presidente", "secretario", "perceptor", "firmante",
                 "jefe_nucleo", "beneficiario",
                 # El empleador va pegado al historial laboral de una persona:
                 # con el sueldo y los meses a la vista, identifica aunque la
                 # cédula esté enmascarada. `razon_social` ya estaba, pero los
                 # empleadores se guardan en estas otras.
                 "empleador", "empresa", "contribuyente"}

NO_NOMBRE = {"cooperativa", "presidente", "presidenta", "secretario",
             "secretaria", "socio", "socia", "titular", "sin", "datos", "ninguno",
             "anv", "bps", "ute", "ose", "antel", "mvot", "gapev", "sigb", "del",
             "las", "los", "por", "con", "para", "que", "una", "sus"}


LETRAS = "A-Za-zÁÉÍÓÚÜÑáéíóúüñ"
PALABRA = re.compile(f"[{LETRAS}]{{3,}}")
_vocabulario = None


def vocabulario_del_dominio():
    """Las palabras comunes del análisis, sacadas del propio catálogo.

    Un campo de nombre no trae sólo nombres: `actividad` dice «Historia Laboral
    de BPS», `titular` dice «la socia». Si cada palabra de ahí se trata como un
    nombre, el ejemplo anonimizado sale con «[E]» donde decía BPS y «[S]izar»
    donde decía actualizar. Así que lo que el catálogo usa como palabra común no
    se enmascara.

    Cuenta como común lo que el catálogo escribe en minúscula (`titular`,
    `actual`) o todo en mayúscula (`BPS`, `HLN`). Lo que sólo aparece con
    mayúscula inicial puede ser un nombre propio y se sigue enmascarando.
    """
    global _vocabulario
    if _vocabulario is None:
        texto = "".join(p.read_text(encoding="utf-8") for p in sorted((RAIZ / "catalogo").glob("*.yml")))
        _vocabulario = {t.casefold() for t in PALABRA.findall(texto) if t == t.lower() or t == t.upper()}
    return _vocabulario


# Campos que nombran una empresa o una actividad, no una persona. Son los que
# traen prosa del dominio mezclada con el nombre («Historia Laboral de BPS»), así
# que sólo acá se perdona el vocabulario común. En un campo de persona no: «Julio»
# es un mes para el catálogo y un nombre para la ficha, y ahí gana la ficha.
CAMPOS_ENTIDAD = {"razon_social", "actividad", "empleador", "empresa", "contribuyente"}
# Dónde viaja el nombre de un archivo. Un documento mal archivado trae en la
# ruta el nombre de alguien que no figura en ningún campo de esta ficha.
CAMPOS_RUTA = {"ruta", "archivo"}
NOMBRE_EN_RUTA = re.compile(f"(?<![{LETRAS}])([A-ZÁÉÍÓÚÑ][{LETRAS}]{{2,}})_([A-ZÁÉÍÓÚÑ][{LETRAS}]{{2,}})(?![{LETRAS}])")


def recolectar_nombres(obj, tokens):
    """Junta en `tokens` las palabras que hay que enmascarar en toda la ficha."""
    if isinstance(obj, dict):
        comunes = vocabulario_del_dominio()
        for k, v in obj.items():
            if not isinstance(v, str):
                continue
            if k in CAMPOS_NOMBRE:
                perdona = comunes if k in CAMPOS_ENTIDAD else ()
                for t in PALABRA.findall(v):
                    if t.lower() not in NO_NOMBRE and t.casefold() not in perdona:
                        tokens.add(t)
            elif k in CAMPOS_RUTA:
                # `Nombre_Apellido` en el nombre del archivo. `Historia_Laboral`
                # tiene la misma forma: lo separa el vocabulario.
                for par in NOMBRE_EN_RUTA.findall(v):
                    tokens.update(t for t in par if t.casefold() not in comunes)
    if isinstance(obj, dict):
        for v in obj.values():
            recolectar_nombres(v, tokens)
    elif isinstance(obj, list):
        for x in obj:
            recolectar_nombres(x, tokens)


# Una clave del esquema: `fecha_solicitud`, `S01`, `f21.nucleo`. Todo lo demás
# es una clave que alguien armó con un dato —el nombre de un integrante, una
# cédula— y viaja igual que un valor.
CLAVE_DEL_ESQUEMA = re.compile(r"[a-z][a-z0-9_.]*|[CS]\d\d")


def anonimizar_clave(clave, ctx):
    """Enmascara una clave de diccionario si no es una del esquema.

    Las claves del esquema no se tocan: un nombre corto del corpus puede ser
    parte de una (`sol` en `solicitud`) y enmascararla rompería la ficha.
    """
    if not isinstance(clave, str) or CLAVE_DEL_ESQUEMA.fullmatch(clave):
        return clave
    return anonimizar(clave, ctx)


# Un identificador del esquema usado como valor: `bps_hln`, `f21:v1`,
# `declaracion_informales`. No es texto y no puede llevar un nombre adentro.
IDENTIFICADOR = re.compile(r"[a-z0-9]+(?:[_.:][a-z0-9]+)+")


def seudonimo(n):
    """`[A]` … `[Z]`, y después `[AA]`, `[AB]`…: nunca el mismo para dos nombres."""
    letras = ""
    n += 1
    while n:
        n, resto = divmod(n - 1, 26)
        letras = chr(65 + resto) + letras
    return f"[{letras}]"


def anonimizar(obj, ctx):
    """Enmascara cédulas, RUC, mails y nombres, también dentro de texto libre."""
    if isinstance(obj, dict):
        return {anonimizar_clave(k, ctx): anonimizar(v, ctx) for k, v in obj.items()}
    if isinstance(obj, list):
        return [anonimizar(x, ctx) for x in obj]
    if isinstance(obj, str):
        def rep_ci(m):
            k = re.sub(r"\D", "", m.group(0))
            if k not in ctx["ci"]:
                ctx["ci"][k] = f"{len(ctx['ci']) + 1}.234.567-{len(ctx['ci']) % 10}"
            return ctx["ci"][k]
        s = MAIL_RE.sub("correo@ejemplo.uy",
                        RUC_RE.sub("21xxxxxxxxxx", CI_RE.sub(rep_ci, obj)))
        if IDENTIFICADOR.fullmatch(s):
            return s
        bajo = s.lower()
        for t in ctx["orden"]:
            if t.lower() not in bajo:
                continue
            seudo = ctx["nom"].setdefault(t.lower(), seudonimo(len(ctx["nom"])))
            # Palabra entera, medida en LETRAS y no con `\b`. Con `\b` el `_`
            # cuenta como letra, y contra "Socia_N__99_Nombre_Apellido.jpg" —que
            # es como vienen las rutas— `\bNombre` no matcheaba y el nombre
            # viajaba intacto. Y entera de los dos lados: sin el límite de atrás,
            # un apellido corto se comía el arranque de una palabra común
            # («ley» en «leyeron»). Un nombre dentro de un mail no necesita el
            # caso suelto: el mail ya se reemplazó entero más arriba.
            s = re.sub(f"(?<![{LETRAS}])" + re.escape(t) + f"(?![{LETRAS}])", seudo, s,
                       flags=re.IGNORECASE)
            bajo = s.lower()
        return s
    return obj


# ---------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--anonimizar", action="store_true",
                    help="enmascara datos personales, para compartir la vista")
    ap.add_argument("--salida", default=None)
    ap.add_argument("--visor", choices=("nuevo", "anterior", "ambos"), default="nuevo",
                    help="cuál armar. Por defecto el visor vigente, en index.html; "
                         "`anterior` y `ambos` suman index-anterior.html, el de antes de 0.8.0")
    args = ap.parse_args()

    carpeta = pathlib.Path(args.paquete)
    if not carpeta.is_absolute():
        carpeta = pathlib.Path.cwd() / carpeta
    if not carpeta.is_dir():
        sys.exit(f"No existe: {carpeta}")

    # Las fichas viven en <paquete>/db/, separadas de los documentos que mandó
    # la cooperativa. Se aceptan los paquetes viejos, con las fichas sueltas.
    db = carpeta / "db"
    base = db if db.is_dir() else carpeta
    fichas = []
    def cargar(f):
        """La ficha, con el nombre de SU archivo adentro.

        El visor guarda cada ficha en su propio archivo y hasta ahora derivaba
        el nombre de `identificacion.socio`, que pierde el relleno con cero:
        P3 tiene `socio-01.json` en disco y el número vale 1. Guardar
        creaba un `socio-1.json` al lado del original. `_archivo` es clave de
        trabajo del visor y no se guarda.
        """
        d = json.loads(f.read_text(encoding="utf-8"))
        d["_archivo"] = f.name
        return d

    coop = base / "cooperativa.json"
    if coop.exists():
        fichas.append(cargar(coop))
    # `db/` tiene subcarpetas de ANDAMIAJE que no son fichas: `extraido/` son
    # los fragmentos de los lectores y `manifiesto/` eran los trozos del
    # clasificador, que ya no existe pero puede quedar en paquetes viejos. Los
    # dos usan el mismo nombre `socio-NN.json`. Sin esta exclusión el visor los
    # levantaba como fichas y reventaba con KeyError, porque un fragmento no
    # tiene `tipo`. El `*/` sigue ahí para los paquetes viejos que guardaban la
    # ficha dentro de la carpeta del socio.
    # Qué NO es una ficha viva, aunque se llame `socio-NN.json` y esté en `db/`.
    # Dos clases distintas, y la segunda es la que mordió:
    #
    #   - ANDAMIAJE: `extraido/` son los fragmentos del lector y `evaluado/` los
    #     juicios; `manifiesto/` eran los trozos del clasificador, que ya no
    #     existe pero puede quedar en paquetes viejos. No tienen `tipo`, así
    #     que el visor reventaba con KeyError al levantarlos.
    #   - ARCHIVO: `preparar-paquete.py --rehacer` guarda la corrida anterior
    #     entera en `db/anterior-<sello>/`, por diseño, para poder comparar las
    #     dos. Esas SÍ son fichas válidas —`tipo`, `schema_version` y todo— así
    #     que mirarles el contenido no alcanza: lo que las descalifica es que
    #     son de otra corrida. Medido: un paquete de 2 socios re-analizado una
    #     vez salió con «6 socio(s)» en el visor, los mismos dos repetidos.
    #
    # El `*/` sigue ahí para los paquetes viejos que guardaban la ficha dentro
    # de la carpeta del socio, que es el único anidamiento legítimo.
    ANDAMIAJE = {"manifiesto", "extraido", "evaluado", "gapev-fuente", "gapev"}

    def es_de_esta_corrida(f):
        d = f.parent.name
        if d in ANDAMIAJE or d.startswith("anterior-") or d.startswith("corrida-"):
            return False
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(doc, dict) and "tipo" in doc

    sueltas = sorted(base.glob("socio-*.json"))
    anidadas = [f for f in sorted(base.glob("*/socio-*.json"))
                if es_de_esta_corrida(f)]
    for f in sueltas + anidadas:
        fichas.append(cargar(f))
    if not fichas:
        sys.exit(f"No se encontraron fichas (db/cooperativa.json, db/socio-*.json) en {carpeta}")

    if args.anonimizar:
        tokens = set()
        for f in fichas:
            recolectar_nombres(f, tokens)
        ctx = {"ci": {}, "nom": {}, "orden": sorted(tokens, key=len, reverse=True)}
        fichas = [anonimizar(f, ctx) for f in fichas]
        print(f"  enmascarados: {len(tokens)} nombres, {len(ctx['ci'])} cédulas")

    documentos = cargar_documentos()

    # El catálogo manda sobre el orden y los nombres; lo cableado es el respaldo
    # para los tipos que documentos.yml todavía no declara.
    doc_label = dict(DOC_LABEL)
    for k, d in documentos.items():
        doc_label[k] = d["nombre"]
    doc_padre = dict(DOC_PADRE)
    for k, d in documentos.items():
        if d.get("subsana"):
            doc_padre[k] = d["subsana"]
    doc_order = sorted(
        set(DOC_ORDER) | set(documentos),
        # Un tipo que el catálogo no declara va al final, en el orden cableado.
        key=lambda k: (documentos[k]["orden"] if k in documentos
                       else 95 + (DOC_ORDER.index(k) if k in DOC_ORDER else 50) / 100.0, k),
    )

    datos = {
        "paquete": carpeta.name,
        "anonimizado": args.anonimizar,
        "fichas": fichas,
        "documentos": documentos,
        "grupos": GRUPOS,
        "docLabel": doc_label,
        "docPadre": doc_padre,
        "docOrder": doc_order,
    }

    salida = pathlib.Path(args.salida) if args.salida else carpeta / "db" / "index.html"
    if not salida.is_absolute():
        salida = pathlib.Path.cwd() / salida
    destinos = rutas_de_salida(salida, args.visor)
    if not args.salida:
        # En el paquete el visor vigente va adentro de `db/`: en la raíz la
        # analista lo abría con doble clic, y así no guarda. A la vista queda
        # sólo «Abrir visor.cmd». El anterior, que se pide a propósito, va en
        # la raíz como siempre.
        destinos = {v: (carpeta / "db" / "index.html" if v == "nuevo" else carpeta / "index-anterior.html")
                    for v in destinos}
        sacar_visores_viejos(carpeta)

    for visor, destino in destinos.items():
        otro = destinos.get("nuevo" if visor == "anterior" else "anterior")
        if otro is None and args.salida:
            candidato = destino.with_name(nombre_del_otro(destino, visor))
            otro = candidato if candidato.exists() else None
        elif otro is None:
            candidato = carpeta / "index-anterior.html" if visor == "nuevo" else carpeta / "db" / "index.html"
            otro = candidato if candidato.exists() else None
        destino.parent.mkdir(parents=True, exist_ok=True)
        # Las rutas de una ficha son relativas a la raíz del paquete: el visor
        # necesita saber cómo llegar ahí desde donde quedó.
        datos["raiz"] = "../" if not args.salida and visor == "nuevo" else ""
        escribir_visor(visor, datos, destino, otro)
        print(f"escrito ({visor}): {destino}")
    if not args.salida:
        print(f"para abrirlo guardando, doble clic en: {escribir_lanzador(carpeta)}")

    socios = [f for f in fichas if f["tipo"] == "socio"]
    print(f"  {carpeta.name} · {len(socios)} socio(s)"
          f"{' · anonimizado' if args.anonimizar else ''}")


def rutas_de_salida(salida: pathlib.Path, visor: str) -> dict[str, pathlib.Path]:
    """Dónde va cada visor. Con los dos, el anterior sale como `<nombre>-anterior.html`."""
    if visor in ("nuevo", "anterior"):
        return {visor: salida}
    return {"nuevo": salida, "anterior": salida.with_name(f"{salida.stem}-anterior{salida.suffix}")}


def nombre_del_otro(destino: pathlib.Path, visor: str) -> str:
    """El nombre que tendría el otro visor al lado de éste."""
    if visor == "nuevo":
        return f"{destino.stem}-anterior{destino.suffix}"
    base = destino.stem[: -len("-anterior")] if destino.stem.endswith("-anterior") else "index"
    return f"{base}{destino.suffix}"


LANZADOR = "Abrir visor.cmd"

# El lanzador va en ASCII a propósito: `cmd` lee el archivo con la página de
# códigos de la consola, y un acento en un `echo` sale como basura. La ruta del
# plugin sí puede traer letras con tilde (el nombre del usuario), y por eso el
# archivo se escribe en UTF-8 y arranca con `chcp 65001`.
_LANZADOR = """@echo off
chcp 65001 >nul
title Visor de subsidios
rem Abre el visor de este paquete de modo que GUARDE lo que decidis.
rem Abrir index.html con doble clic no guarda nada: usa este archivo.
set "PAQUETE=%~dp0."
set "ABRIR={abrir}"
rem Si el plugin se actualizo y cambio de carpeta, se lo busca. BUSCAR va afuera
rem del bloque: adentro, cmd lo expandiria antes de asignarlo.
set "BUSCAR=%USERPROFILE%\\.claude\\abrir-paquete.py"
if not exist "%ABRIR%" (
  for /f "delims=" %%F in ('dir /s /b "%BUSCAR%" 2^>nul ^| findstr /i "anv-subsidios"') do set "ABRIR=%%F"
)
if not exist "%ABRIR%" (
  echo.
  echo No encuentro el plugin anv-subsidios en esta maquina.
  echo Abri Claude Code y pedi: abri el visor de este paquete.
  echo.
  pause
  exit /b 1
)
echo Abriendo el visor. Deja esta ventana abierta mientras trabajas:
echo se cierra sola un rato despues de que cierres el visor.
python "%ABRIR%" "%PAQUETE%"
if errorlevel 1 pause
"""


def sacar_visores_viejos(carpeta: pathlib.Path) -> None:
    """Borra de la raíz del paquete los visores que dejaron las versiones anteriores.

    Hasta 0.8.5 el visor era `index.html` en la raíz (y de 0.7.1 a 0.7.4,
    `index-nuevo.html`). Sólo se borra lo que es un visor nuestro: el archivo
    tiene que traer el bloque de datos que escribe este script.
    """
    for nombre in ("index.html", "index-nuevo.html"):
        viejo = carpeta / nombre
        try:
            es_nuestro = viejo.is_file() and '<script id="datos" type="application/json">' in viejo.read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            continue
        if es_nuestro:
            viejo.unlink()


def escribir_lanzador(carpeta: pathlib.Path) -> pathlib.Path:
    """Deja en el paquete el archivo que abre el visor con doble clic y guardando.

    Las analistas abrían `index.html` directamente, y así no hay servidor: el
    visor no puede guardar. El lanzador llama a `abrir-paquete.py` con la
    carpeta donde él mismo está, así que sigue sirviendo si el paquete se mueve.
    """
    abrir = pathlib.Path(__file__).resolve().parent / "abrir-paquete.py"
    destino = carpeta / LANZADOR
    destino.write_text(_LANZADOR.format(abrir=abrir), encoding="utf-8", newline="\r\n")
    return destino


def escribir_visor(visor: str, datos: dict, destino: pathlib.Path, otro: pathlib.Path | None) -> None:
    """Arma el HTML de un visor con los datos embebidos y lo escribe."""
    nuevo = visor == "nuevo"
    plantilla = "plantilla-nueva.html" if nuevo else "plantilla.html"
    contenido = dict(datos, catalogo=cargar_controles(extendido=nuevo))
    if otro is not None:
        contenido["enlaceOtro"] = {
            "href": pathlib.Path(os.path.relpath(otro, destino.parent)).as_posix(),
            "texto": "Ver en el visor anterior" if nuevo else "Volver al visor vigente",
        }
    # El < se escapa para no cerrar el <script> que contiene el JSON.
    blob = json.dumps(contenido, ensure_ascii=False).replace("<", "\\u003c")
    html = (RAIZ / "herramientas" / plantilla).read_text(encoding="utf-8")
    destino.write_text(html.replace("/*__DATOS__*/", blob), encoding="utf-8")


if __name__ == "__main__":
    main()
