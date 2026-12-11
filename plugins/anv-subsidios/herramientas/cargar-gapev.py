#!/usr/bin/env python3
"""Carga en las fichas los datos de GAPEV que la analista ya trajo.

Corre DESPUES de `fusionar-extraido.py` y ANTES de `preevaluar.py`. Las dos
mitades importan. Despues de fundir, porque en un analisis de cero el paso de
preparar corre antes de que exista ninguna ficha y el padron no tiene donde
cargarse: se salteaba entero. Antes de preevaluar, porque preevaluar lee
`campos_analista` y, si el campo esta `cargado`, deja el control para el agente
en vez de mandarlo a `pendiente_dato`.

Carga SOLO hechos transcriptos de GAPEV, nunca un veredicto:

    C03  fecha   fin de actuacion de las autoridades
    C04  fecha   certificado de regularidad valido hasta
    C10  numero  total de socios de la cooperativa
    S05  numero  integrantes del padron social de ese socio

**Carga el DATO, nunca el veredicto.** Eso es lo que separa este script de la
analista, y la distincion estaba mal hecha: decia que C05, C18, S09 y S10 no se
cargaban porque «son la comparacion misma». Pero la comparacion no es un juicio
—los nueve controles de GAPEV son `decide: regla`— y el que la hace es el
evaluador, leyendo dos conjuntos de datos, igual que con todo lo demas.

Lo que los dejaba afuera era que el dato no estaba cargado: `preevaluar.py` manda
a `pendiente_dato` todo control externo cuyo campo no este `cargado`, y en cuanto
lo esta se lo pasa al agente. Asi que no cargarlos era pedirle a la analista que
fuera a mirar GAPEV **teniendo la impresion de GAPEV en el paquete** — que es
justo lo que ella quiso evitar al imprimirla.

El unico que sigue sin cargarse es **C01**, por una razon distinta: necesita de
que casilla LLEGO el correo, y eso no esta en el paquete ni en el padron, vive en
Outlook. Cargarle la mitad que si tenemos lo sacaria de `pendiente_dato` para que
el agente diga «no puedo»: peor que decir la verdad, que es que falta un dato.

Simula por defecto.
"""
import argparse
import datetime
import importlib.util
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile


def iso(ddmmaaaa):
    """«12/01/27» o «12/01/2027» -> «2027-01-12». GAPEV imprime los dos."""
    d, m, a = ddmmaaaa.split("/")
    if len(a) == 2:
        a = ("20" if int(a) < 70 else "19") + a
    return f"{a}-{m}-{d}"


def modulo(ruta, nombre):
    """Carga un .py hermano con guion en el nombre. Es el patron que ya usan
    cobertura-datos, derivar-manifiesto, estado-paquete y fusionar-evaluado."""
    spec = importlib.util.spec_from_file_location(nombre, ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


AQUI = pathlib.Path(__file__).resolve().parent


def _corto(q, raiz):
    """La ruta relativa al paquete, o el nombre si el archivo vive afuera."""
    try:
        return pathlib.Path(q).resolve().relative_to(raiz).as_posix()
    except ValueError:
        return pathlib.Path(q).name


def _del_docx(docx):
    """El cabezal tipeado en un `.docx` de GAPEV, con la forma que da el parser.

    Cuando el padron llega como Word con capturas pegadas, lo unico que se puede
    transcribir sin vision son los tres datos que la analista TIPEO: fin de
    actuacion de las autoridades, vigencia del certificado de regularidad y
    regimen. El padron esta en los pixeles de las capturas, y lo lee el lector de
    cada socio — `convertir-docx-gapev.py` ya las dejo en su carpeta.

    Devuelve la misma forma que `parsear-gapev.py` para que el resto del script
    no tenga que saber de donde vino el dato.
    """
    ruta = AQUI / "convertir-docx-gapev.py"
    if not ruta.exists():
        return None
    mod = modulo(ruta, "convertir_docx_mod")
    try:
        texto, _imagenes, z = mod.leer_docx(pathlib.Path(docx))
    except Exception:
        return None
    try:
        cab = mod.cabezal_del_texto(texto)
    finally:
        z.close()
    if not cab:
        return None
    # `fuente` para que el documento quede atado al archivo del que salio: sin
    # esto el dato no tiene evidencia y el visor no puede llevarte al papel.
    return {"cabezal": cab, "padron": {},
            "fuente": {"ruta": str(pathlib.Path(docx).resolve())},
            "problemas": ["El padrón llegó como capturas en un Word: acá va sólo el "
                          "cabezal. Los núcleos salen de leer las tiras, que están en "
                          "la carpeta de cada socio."]}


def _docx_de(raiz):
    """El `.docx` de GAPEV del paquete, si hay. Mismo criterio que el conversor."""
    hallados = [q for q in sorted(pathlib.Path(raiz).glob("*.docx"))
                if "gapev" in q.name.lower() and not q.name.startswith("~$")]
    return hallados[0] if hallados else None


def _modulo_detector():
    """`lee-un-script.py` sabe, leyendo el catálogo, qué PDF lee un script."""
    ruta = AQUI / "lee-un-script.py"
    if not ruta.exists():
        return None
    return modulo(ruta, "lee_un_script")
def hermano(*ruta_repo, nombre):
    """La ruta del repo, o la hermana si estamos adentro del plugin.

    En el repo las herramientas viven repartidas (`analisis/`, `diseno/`); en el
    plugin caen todas juntas en `herramientas/`, asi que `AQUI.parent/"diseno"`
    no existe alla. Es el mismo patron que ya usan `cobertura-datos.py`,
    `derivar-manifiesto.py`, `estado-paquete.py` y `fusionar-evaluado.py` para
    encontrar a `validar.py`.
    """
    q = AQUI.parent.joinpath(*ruta_repo)
    return q if q.exists() else AQUI / nombre


_VAL = modulo(hermano("diseno", "validar.py", nombre="validar.py"), "validar_mod")
_FUS = modulo(hermano("analisis", "fusionar-extraido.py",
                      nombre="fusionar-extraido.py"), "fusionar_mod")


def formatear_ci(crudo):
    """«98765438» -> «9.876.543-8». Si el verificador no cierra, deja el crudo.

    El ejemplo es el MISMO que usan `validar.py` y `normalizar-vocabulario.py`
    para explicar el digito verificador: inventado, valido, y verificado contra
    el corpus con cero coincidencias. Lo primero que decia esta linea era una
    cedula real de un paquete; la cazaron los dos guardias —el de
    `sincronizar-plugin.py` y el de `publicar.py`— antes de que saliera. El
    plugin se publica; el corpus no sale de esta maquina.

    GAPEV imprime la cedula SIN puntuacion y el diccionario declara
    `N.NNN.NNN-N o NNN.NNN-N`. S05, S09 y S10 cruzan esta cedula contra la del
    F21: con formatos distintos el cruce falla EN SILENCIO, que es el peor modo
    de fallar — nadie se entera de que no se comparo nada.

    Nunca inventa un digito. Si el verificador no cierra, devuelve el valor tal
    como vino y que lo cante `validar.py --estricto`, que para eso esta. Las
    cedulas de seis digitos —gente mayor, siguen vigentes— entran como las de
    siete en `NNN.NNN-N`.
    """
    d = re.sub(r"\D", "", str(crudo or ""))
    if len(d) not in (7, 8):
        return crudo
    cuerpo, dv = d[:-1], d[-1]
    if _VAL.verificador_ci(cuerpo) != dv:
        return crudo
    if len(d) == 8:
        return f"{cuerpo[0]}.{cuerpo[1:4]}.{cuerpo[4:7]}-{dv}"
    return f"{cuerpo[0:3]}.{cuerpo[3:6]}-{dv}"


def socios_del_padron(padron: dict) -> list[dict]:
    """Un renglón por socio del padrón: su número y si está activo (sin egreso)."""
    filas = []
    for clave, nucleo in padron.items():
        numero = nucleo.get("socio", clave)
        try:
            numero = int(numero)
        except (TypeError, ValueError):
            continue
        filas.append({"socio": numero, "activo": not nucleo.get("egreso")})
    return sorted(filas, key=lambda f: f["socio"])


def jefe_del_nucleo(integrantes: list[dict]) -> dict | None:
    """El integrante que el padrón registra como Jefe, que es quien debe firmar el F21.

    Sale del parentesco y no de la columna «Tit» de GAPEV, que marca otra cosa:
    en un núcleo real el «Tit» era la cónyuge y el Jefe, otro integrante.
    """
    for x in integrantes:
        if re.sub(r"\s+", " ", x.get("parentesco") or "").strip().casefold().startswith("jefe"):
            return x
    return None


def tiene_padron(doc):
    """¿Hay un padron CARGADO en este `documentos.gapev`, o sólo el nombre?

    Un `gapev` sin datos es un lector que nombró las páginas del padrón como
    documento y el fusionador lo metió en la ficha. Tratarlo como cargado dejó un
    cabezal sin padrón y cinco controles sin dato.
    """
    return any((v or {}).get("datos") for v in ((doc or {}).get("versiones") or []))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    # Con default, porque el comando que la skill documenta —`cargar-gapev.py
    # "<paquete>" --aplicar`— no podia correr: argparse exigia el posicional.
    # Y de paso fija `db/gapev.json` como LA ruta canonica: el corpus tiene tres
    # convenciones conviviendo (`db/gapev.json`, `db/gapev/padron.json`, y una con
    # el PDF aparte) porque nunca se dijo cual era.
    ap.add_argument("gapev", nargs="?",
                    help="el PDF del padron, o el JSON que escribio parsear-gapev.py. "
                         "Si no se pasa, se busca el PDF en el paquete por CONTENIDO")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--forzar", action="store_true",
                    help="reescribe `documentos.gapev` aunque la ficha ya lo tenga "
                         "(se pierde lo que la analista haya corregido a mano)")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    # Va al lado de su PDF y NO en `db/`, porque en `db/` viven las fichas y hay
    # dieciseis `db.glob("*.json")` que listan fichas: con el padron ahi, tres
    # herramientas lo trataron como una —le escribieron `identificacion`, lo
    # contaron como ficha, y le inventaron una unidad con 23 controles para un
    # agente—. El fallback es por los paquetes del corpus que ya lo tienen en el
    # lugar viejo; no hay que migrarlos a mano.
    # El PDF es la FUENTE y se queda donde la analista lo dejó; el parseado ya no
    # vive en disco. Era `db/gapev-fuente/gapev.json`, un archivo que no es una
    # ficha en el directorio donde diecisiete lugares hacen `db.glob("*.json")`
    # para listarlas, y que ademas guardaba los 122 socios del padron cuando se
    # usan los que tienen ficha. Lo extraido vive en `documentos.gapev` de cada
    # ficha, que es donde se lee; re-parsear el PDF cuesta 1,8 segundos.
    #
    # Se sigue aceptando un JSON a mano, y se sigue leyendo el del lugar viejo si
    # esta: los paquetes del corpus que ya lo tienen no hay que migrarlos.
    # De donde sale el dato, en orden: lo que te pasaron a mano, un parseado que
    # ya este en disco (los paquetes viejos), el PDF que imprime GAPEV, o el
    # `.docx` con capturas. El PDF se reconoce por CONTENIDO; el `.docx`, por
    # nombre, porque es un archivo que tipeo la analista y no tiene marca.
    temporal = None
    g = None
    ruta_g = pathlib.Path(args.gapev).resolve() if args.gapev else None
    if ruta_g is None:
        for viejo in (db / "gapev-fuente" / "gapev.json", db / "gapev.json"):
            if viejo.exists():
                ruta_g = viejo
                print(f"  nota  uso el parseado que ya estaba en "
                      f"{_corto(viejo, raiz)}")
                break
    pdf = None
    if ruta_g is not None and ruta_g.suffix.lower() == ".docx":
        g = _del_docx(ruta_g)
        if g is None:
            sys.exit(f"No pude leerle el cabezal a {ruta_g.name}.")
        print(f"  cabezal de {_corto(ruta_g, raiz)}")
    elif ruta_g is not None and ruta_g.suffix.lower() == ".pdf":
        pdf = ruta_g
    elif ruta_g is None:
        det = _modulo_detector()
        hallados = [q for q, clave in (det.buscar(raiz) if det else [])
                    if clave == "gapev"]
        if hallados:
            if len(hallados) > 1:
                print(f"  nota  hay {len(hallados)} impresiones del padrón; uso la "
                      f"primera: {_corto(hallados[0], raiz)}")
            pdf = hallados[0].resolve()
        else:
            docx = _docx_de(raiz)
            if docx is None:
                sys.exit("No encontré el padrón de GAPEV en el paquete, ni como PDF ni "
                         "como .docx. El PDF se reconoce por CONTENIDO, no por nombre: "
                         "si está y no lo ve, mirá `se_reconoce_por` de `gapev` en "
                         "documentos.yml.")
            g = _del_docx(docx)
            if g is None:
                sys.exit(f"Encontré {docx.name} pero no pude leerle el cabezal.")
            print(f"  cabezal de {_corto(docx, raiz)}")

    if pdf is not None:
        print(f"  parseo {_corto(pdf, raiz)}")
        temporal = pathlib.Path(tempfile.mkdtemp(prefix="gapev-"))
        ruta_g = temporal / "gapev.json"
        r = subprocess.run([sys.executable, str(AQUI / "parsear-gapev.py"),
                            str(pdf), str(ruta_g)],
                           capture_output=True, text=True, encoding="utf-8")
        for x in (r.stdout or "").strip().splitlines():
            if x.strip():
                print("    " + x)
        if r.returncode != 0 or not ruta_g.exists():
            shutil.rmtree(temporal, ignore_errors=True)
            sys.exit("El parser no pudo con ese PDF:\n" + (r.stderr or "").strip())
    if g is None:
        if ruta_g is None or not ruta_g.exists():
            sys.exit("No quedó de dónde leer el padrón.")
        g = json.loads(ruta_g.read_text(encoding="utf-8"))
    if temporal:
        shutil.rmtree(temporal, ignore_errors=True)
    cab, padron = g["cabezal"], g["padron"]
    problemas = [str(x) for x in (g.get("problemas") or [])]
    sello = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    # De que archivo salio, de verdad. Estaba hardcodeado como "GAPEV.pdf", que es
    # falso en 4 de los 5 padrones del corpus —los reales se llaman `GAPEV
    # <sigla>.pdf`, con la sigla de cada cooperativa, y uno lleva el
    # nombre de otro documento del catalogo—. Una ficha que declara la procedencia
    # de C03, C04, C10 y S05 citando un archivo que no existe es peor que una que
    # no cita ninguno.
    fuente = (g.get("fuente") or {}).get("ruta")
    de_donde = (f"{fuente} (impresión que trajo la analista)" if fuente
                else "la impresión de GAPEV que trajo la analista")

    # ------------------------------------------------- el DOCUMENTO `gapev`
    # Antes esto escribia `campos_analista[C03|C04|C05|C10|C18|S05|S09|S10]`:
    # ocho PREGUNTAS indexadas por control. El visor no podia dibujarlas de otra
    # forma que como una cola —«¿Las autoridades coinciden con los firmantes?»—
    # y la analista terminaba yendo a mirar GAPEV teniendo la impresion de GAPEV
    # adentro del paquete. Ahora se escribe el documento, con los nombres de
    # campo que `controles.yml` ya usaba en sus `entradas`, y los ocho controles
    # los resuelve el evaluador cruzando datos — que es lo que el relevamiento
    # describe: «Las autoridades vigentes se comparan contra quienes firman el
    # Acta de Asamblea, el Formulario F20 y los Formularios F21».
    #
    # C01 sigue siendo pregunta, por la razon de siempre: necesita de que casilla
    # LLEGO el correo, y eso vive en Outlook. Lo que cambia es que ahora tiene la
    # otra mitad del dato —la casilla registrada— como entrada de verdad.
    SIN_FECHA = ("cooperativa", "regimen", "modalidad", "etapa",
                 "situacion_novacion", "estado")
    VIEJOS = ("C03", "C04", "C05", "C10", "C18", "S05", "S09", "S10")

    def fecha(v):
        return iso(v) if v else None

    def solo_llenas(d):
        """Un `pares` lleno de `null` es ruido en pantalla."""
        return {k: v for k, v in d.items() if v not in (None, "", [])} or None

    renders = sorted((db / "gapev-fuente").glob("*.jpg"))

    def rel(q):
        q = pathlib.Path(q)
        try:
            return q.resolve().relative_to(raiz).as_posix()
        except ValueError:
            return q.as_posix()

    if renders:
        archivos = [{"ruta": rel(q), "paginas": [i], "naturaleza": "digital"}
                    for i, q in enumerate(renders, 1)]
    elif fuente:
        archivos = [{"ruta": rel(raiz / fuente), "naturaleza": "digital"}]
    else:
        archivos = []

    def dato(valor, nota, pagina=1):
        d = {"valor": valor, "confianza": 1.0, "origen": "externo",
             "corroborado": nota}
        if archivos:
            d["evidencia"] = {"archivo": archivos[min(pagina, len(archivos)) - 1]["ruta"],
                              "pagina": pagina}
        return d

    plan = {}

    # ---- cooperativa
    coop = {}
    inst = solo_llenas({k: (cab.get(k) if k in SIN_FECHA else fecha(cab.get(k)))
                        for k in SIN_FECHA + ("acta_constitucion", "estatutos_mvotma",
                                              "balance_spfc", "validez_spfc", "cierre_balance",
                                              "ultima_auditoria", "ultimo_acto_eleccionario",
                                              "proximo_acto_eleccionario")})
    if inst:
        if inst.get("regimen"):
            inst["regimen"] = str(inst["regimen"]).strip().lower()
        coop["institucional"] = dato(inst, "Hoja 1 de " + de_donde + ".")
    if cab.get("correo_oficial"):
        coop["correo_oficial"] = dato(
            {"correo": cab["correo_oficial"]},
            "Casilla registrada en GAPEV. De qué casilla LLEGÓ el correo no está en el "
            "paquete: esa mitad la sigue contestando la analista (C01).")
    cert_aut = solo_llenas({"inicio": fecha(cab.get("inicio_autoridades")),
                            "fin": fecha(cab.get("fin_autoridades")),
                            "vigencia_representantes": fecha(cab.get("vigencia_representantes"))})
    if cert_aut:
        coop["cert_autoridades"] = dato(cert_aut, "Hoja 1 de " + de_donde + ".")
    cert_reg = solo_llenas({"emitido": fecha(cab.get("regularidad_emitido")),
                            "valido_hasta": fecha(cab.get("regularidad_valido_hasta"))})
    if cert_reg:
        coop["cert_regularidad"] = dato(cert_reg, "Hoja 1 de " + de_donde + ".")
    aut = []
    for organo in ("representantes", "consejo_directivo", "comision_fiscal", "comision_fomento"):
        for x in cab.get(organo) or []:
            aut.append({"organo": organo, "cargo": x.get("cargo"),
                        "nombre": x.get("nombre"), "ci": formatear_ci(x.get("ci"))})
    if aut:
        coop["autoridades"] = dato(aut, "Las cuatro listas de autoridades del PDF en una sola "
                                        "tabla; `organo` dice de cuál salió cada fila.")
    socios = solo_llenas({"activos": cab.get("socios_activos"),
                          "inactivos": cab.get("socios_inactivos"),
                          "total": cab.get("total_socios")})
    if socios:
        if padron and socios.get("total") not in (None, len(padron)):
            print("  ! el cabezal dice " + str(socios["total"]) + " socios y el padrón trae "
                  + str(len(padron)) + ": se guardan los dos, lo resuelve el evaluador")
        coop["cantidad_socios"] = dato(socios, "Hoja 1 de " + de_donde + ".")
    lista = socios_del_padron(padron)
    if lista:
        coop["socios"] = dato(lista, "Los " + str(len(lista)) + " socios del padrón social de "
                              + de_donde + "; `activo` es falso si registra egreso.")
    if coop:
        plan["cooperativa.json"] = coop

    # ---- cada socio: su núcleo
    if not padron:
        print("  (sin padrón acá: los núcleos salen de las capturas, que lee el lector)")
    for q in (sorted(db.glob("socio-*.json")) if padron else []):
        n = re.match(r"socio-(\d+)\.json$", q.name).group(1)
        nuc = padron.get(str(int(n)))
        if nuc is None:
            print("  ! " + q.name + ": el socio " + str(int(n)) + " no está en el padrón de GAPEV")
            continue
        integrantes = nuc.get("integrantes") or []
        datos = {}
        cabeza = solo_llenas({"socio": nuc.get("socio"), "familia": nuc.get("familia"),
                              "ingreso": fecha(nuc.get("ingreso")),
                              "egreso": fecha(nuc.get("egreso"))})
        if cabeza:
            datos["nucleo"] = dato(cabeza, "Padrón social de " + de_donde + ".")
        if integrantes:
            datos["padron"] = dato(
                [solo_llenas({"orden": x.get("orden"), "ci": formatear_ci(x.get("ci")),
                              "nombre": x.get("nombre"), "nacimiento": fecha(x.get("nacimiento")),
                              "edad": x.get("edad"),
                              "estado_civil": re.sub(r"\s+", " ", x.get("estado_civil") or "").strip(),
                              "sexo": x.get("sexo"), "parentesco": x.get("parentesco"),
                              "titular": bool(x.get("titular"))}) or {}
                 for x in integrantes],
                "Núcleo del socio " + str(int(n)) + " en el padrón social: "
                + str(len(integrantes)) + " integrante(s).")
        tit = jefe_del_nucleo(integrantes)
        if tit:
            datos["titular"] = dato(
                {"ci": formatear_ci(tit.get("ci")), "nombre": tit.get("nombre")},
                "El integrante que el padrón marca como Jefe del núcleo.")
        if datos:
            plan[q.name] = datos

    # ---- escribir
    tocadas = 0
    # Las fichas que todavia no existen. Con `--rehacer` esto pasa SIEMPRE: el
    # paquete se prepara antes de que los lectores escriban nada, asi que no hay
    # ficha donde poner el padron y la carga se saltea entera. Se cuenta para
    # poder decirlo fuerte al final, en vez de una linea por ficha que se pierde
    # entre el resto de la salida — que es como se perdio.
    sin_ficha = []
    for nombre, datos in sorted(plan.items()):
        ruta = db / nombre
        if not ruta.exists():
            print("  - " + nombre + ": todavía no existe, se saltea")
            sin_ficha.append(nombre)
            continue
        ficha = json.loads(ruta.read_text(encoding="utf-8"))
        docs = ficha.setdefault("documentos", {})
        if tiene_padron(docs.get("gapev")) and not args.forzar:
            print("  = " + nombre + ": ya tiene documentos.gapev, no se pisa (pasá --forzar)")
            continue
        version = {"v": 1, "recibido": sello[:10],
                   "archivos": [dict(a) for a in archivos],
                   "datos": datos, "observado": False}
        # Lo que el parser no supo leer. Antes moria en un `gapev.json` que no
        # abria nadie — y lo que moria no era ruido: en un paquete real decia
        # «socio 110: aparece dos veces en el padron». El visor dibuja
        # `versiones[].nota` arriba de la seccion del documento.
        if problemas:
            version["nota"] = ("El parseo del padrón dejó "
                               + str(len(problemas)) + " observación(es): "
                               + " · ".join(problemas[:6])
                               + (" …" if len(problemas) > 6 else ""))
        docs["gapev"] = {
            "estado": "cumple", "version_actual": 1, "controles": {},
            "versiones": [version],
        }
        # Las ocho preguntas que este mismo script escribia antes quedarian de
        # adorno: el control ya no las declara y nadie las volveria a mirar.
        ca = ficha.get("campos_analista") or {}
        muertos = [c for c in VIEJOS if (ca.get(c) or {}).get("sistema") == "GAPEV"]
        for c in muertos:
            ca.pop(c, None)
        _FUS.poner_hash(ficha, raiz)
        _FUS.poner_version_actual(ficha)
        tocadas += 1
        print("  " + ("escribe" if args.aplicar else "escribiría") + " " + nombre
              + ": gapev[" + ", ".join(sorted(datos)) + "]"
              + ("  · saca " + ",".join(muertos) if muertos else ""))
        if args.aplicar:
            ficha["actualizado"] = sello
            ruta.write_bytes(
                (json.dumps(ficha, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    print("\n" + str(tocadas) + " ficha(s) "
          + ("actualizadas" if args.aplicar else "a actualizar")
          + ("" if args.aplicar else "  (simulación: pasá --aplicar)"))
    if sin_ficha:
        print("")
        print("  ⚠ " + str(len(sin_ficha)) + " ficha(s) no existían todavía: "
              + ", ".join(sin_ficha))
        print("    El padrón NO quedó cargado en ellas. Pasa siempre con `--rehacer`,")
        print("    que borra las fichas antes de que los lectores las vuelvan a escribir.")
        print("    **Hay que volver a correr esto DESPUÉS de `fusionar-extraido.py`**, o")
        print("    los ocho controles que se resuelven contra el padrón —C03, C04, C05,")
        print("    C10, C18, S05, S09, S10— se quedan sin dato y sin pregunta.")
    print("Se carga el DATO, nunca el veredicto: la comparación la hace el evaluador.")
    print("C01 sigue siendo la única pregunta: necesita de qué casilla llegó el correo,")
    print("y eso vive en Outlook, no en el paquete.")


if __name__ == "__main__":
    main()
