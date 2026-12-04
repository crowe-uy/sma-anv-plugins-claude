#!/usr/bin/env python3
"""Valida el esquema de la ficha, el ejemplo, y la coherencia con el catálogo.

Uso:  python diseno/validar.py [ficha.json ...]
Sin argumentos valida el ejemplo.
"""
import datetime
import json
import pathlib
import re
import sys

import yaml
from jsonschema import Draft202012Validator

RAIZ = pathlib.Path(__file__).parent.parent
ESQUEMA = json.loads((RAIZ / "esquema/ficha.schema.json").read_text(encoding="utf-8"))
ESQUEMA_PAQUETE = json.loads((RAIZ / "esquema/paquete.schema.json").read_text(encoding="utf-8"))
ESQUEMA_MANIFIESTO = json.loads(
    (RAIZ / "esquema/manifiesto.schema.json").read_text(encoding="utf-8"))

CATALOGO = {
    c["id"]: c
    for c in yaml.safe_load((RAIZ / "catalogo/controles.yml").read_text(encoding="utf-8"))["controles"]
}
_DOCS = yaml.safe_load((RAIZ / "catalogo/documentos.yml").read_text(encoding="utf-8"))
DOCUMENTOS = _DOCS["documentos"]
ESTRUCTURA = _DOCS.get("estructura") or {}
MODELOS = _DOCS.get("modelos") or {}

# `controles.yml` nombra los documentos con un alias corto —`acta.socios`— y el
# diccionario los declara con su nombre largo —`acta_asamblea`—. Son 22 controles.
# Hasta ahora la traduccion la hacia un agente a ojo, control por control; un
# evaluador determinista se rompe sin esta tabla.
ALIAS = {v["alias"]: k for k, v in DOCUMENTOS.items() if v.get("alias")}


def documento_de(prefijo):
    """La clave del diccionario para un prefijo de `entradas`, o None.

    Devuelve None para los prefijos que NO son documentos: `paquete`, `gapev`,
    `sigb`, y los de `estructura` (`archivo`, `documento`, `historico`), que
    apuntan a la ficha misma y no al diccionario.
    """
    if prefijo in DOCUMENTOS:
        return prefijo
    return ALIAS.get(prefijo)


def resolver_entrada(entrada):
    """`acta.socios` -> ('documento', 'acta_asamblea', 'socios').

    El primer elemento dice contra que se resuelve:
      documento   -> DOCUMENTOS[clave].campos[campo]
      paquete     -> el bloque `paquete` del diccionario
      externo     -> campos_analista (GAPEV/SIGB)
      estructura  -> la propia ficha (archivo/documento/historico)
      previo      -> lo resuelve el analista al armar el paquete, fuera de la
                     herramienta: el correo vive en Outlook
      None        -> no resuelve contra nada declarado: es un hueco del catalogo
    """
    prefijo, _, resto = entrada.partition(".")
    if prefijo in ("gapev", "sigb"):
        return ("externo", prefijo, resto)
    if (DOCUMENTOS.get(prefijo) or {}).get("alcance") == "previo":
        return ("previo", prefijo, resto)
    if prefijo == "paquete":
        return ("paquete", prefijo, resto)
    if prefijo in ESTRUCTURA:
        return ("estructura", prefijo, resto)
    doc = documento_de(prefijo)
    if doc:
        return ("documento", doc, resto)
    return (None, prefijo, resto)


def modelo_de(tipo_documento):
    """Que modelo lee mejor este documento, segun la tabla del catalogo."""
    return "opus" if tipo_documento in (MODELOS.get("opus") or [])         else MODELOS.get("por_defecto", "sonnet")

# Tipo declarado -> cómo se reconoce un valor de ese tipo en el JSON.
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIPOS = {
    "texto":    lambda v: isinstance(v, str),
    "numero":   lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "moneda":   lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "fecha":    lambda v: isinstance(v, str) and bool(_ISO.match(v)),
    "booleano": lambda v: isinstance(v, bool),
    "lista":    lambda v: isinstance(v, list),
}


def claves_desconocidas(ficha):
    """Claves que el esquema no declara, en los niveles donde sí las declara.

    El esquema tiene `additionalProperties: true` a propósito, para que el visor
    preserve lo que venga de una versión más nueva. El costo es que un nombre
    viejo o mal escrito pasa en silencio: una ficha de esta corrida escribió
    `archivos_ajenos` en vez de `archivos_sin_ubicar` y validó igual. Esto lo
    nombra sin volver rígido el esquema.
    """
    problemas = []

    def comparar(obj, props, donde):
        if not isinstance(obj, dict) or not props:
            return
        for k in obj:
            if k not in props:
                cerca = [p for p in props
                         if p.split("_")[0] == k.split("_")[0] or p in k or k in p]
                pista = f" ¿querías {', '.join(sorted(cerca))}?" if cerca else ""
                problemas.append(f"clave  {donde}.{k} no está declarada en el esquema.{pista}")

    def resolver(sub):
        """Sigue un $ref local hasta el subesquema que declara las propiedades."""
        visto = 0
        while isinstance(sub, dict) and "$ref" in sub and visto < 10:
            destino = ESQUEMA
            for parte in sub["$ref"].lstrip("#/").split("/"):
                destino = (destino or {}).get(parte)
            sub, visto = destino, visto + 1
        return sub or {}

    raiz = ESQUEMA.get("properties") or {}
    comparar(ficha, raiz, "(raíz)")
    for seccion in ("identificacion", "estado"):
        comparar(ficha.get(seccion), resolver(raiz.get(seccion)).get("properties"), seccion)

    ctrl_props = resolver((raiz.get("controles") or {}).get("additionalProperties")).get("properties")
    for cid, ctrl in (ficha.get("controles") or {}).items():
        comparar(ctrl, ctrl_props, f"controles.{cid}")

    return problemas


def vocabulario(ficha):
    """Campos y columnas que no están declarados en documentos.yml.

    Es lo que dejó que cada corrida inventara su estructura: `recibos.nominal`
    llegó a tener 16 columnas distintas entre fichas.
    """
    problemas = []
    for tipo, doc in ficha.get("documentos", {}).items():
        decl = DOCUMENTOS.get(tipo)
        if decl is None:
            problemas.append(f"vocabulario  documento '{tipo}' no está en documentos.yml")
            continue
        campos = decl.get("campos") or {}
        for v in doc.get("versiones", []):
            for campo, dato in (v.get("datos") or {}).items():
                cd = campos.get(campo)
                if cd is None:
                    problemas.append(
                        f"vocabulario  {tipo}.{campo} (v{v.get('v')}) no está declarado. "
                        f"Declarados: {', '.join(sorted(campos)) or 'ninguno'}")
                    continue
                cols = cd.get("columnas") or {}
                if not cols:
                    continue
                valor = dato.get("valor")
                filas = valor if isinstance(valor, list) else [valor]
                for fila in filas:
                    if not isinstance(fila, dict):
                        continue
                    for col, cv in fila.items():
                        spec = cols.get(col)
                        if spec is None:
                            problemas.append(
                                f"vocabulario  {tipo}.{campo}.{col} (v{v.get('v')}) "
                                f"no es una columna declarada")
                        elif cv is not None and not TIPOS.get(spec.get("tipo"), lambda _: True)(cv):
                            problemas.append(
                                f"tipo  {tipo}.{campo}.{col} (v{v.get('v')}) declarado "
                                f"'{spec.get('tipo')}' pero vale {cv!r}")
                        elif cv is not None:
                            problemas += fuera_de_canon(
                                f"{tipo}.{campo}.{col} (v{v.get('v')})", cv, spec)
    return problemas


# Formatos declarados que se pueden comprobar. Los que son prosa —«12 dígitos,
# sin puntos ni guiones»— se chequean por su regex; los descriptivos no.
FORMATOS = {
    "AAAA-MM": re.compile(r"^\d{4}-(0[1-9]|1[0-2])$"),
    # Las viejas, de gente mayor, tienen SEIS digitos y siguen vigentes:
    # NNN.NNN-N. No es un error de lectura ni una cedula a medio escribir.
    "N.NNN.NNN-N o NNN.NNN-N": re.compile(r"^(?:\d\.)?\d{3}\.\d{3}-\d$"),
    "32 dígitos hexadecimales en minúscula": re.compile(r"^[0-9a-f]{32}$"),
}


# El digito verificador de la cedula uruguaya sale de los otros siete con estos
# pesos. Es la UNICA corroboracion independiente que existe para la columna de
# cedulas del Acta, que es manuscrita y donde la lectura acerto 13 de 23.
_PESOS_CI = (2, 9, 8, 7, 6, 3, 4)


def verificador_ci(digitos):
    """El digito que le corresponde al numero. Determinista, sin red.

    Las cedulas viejas tienen seis digitos y para el calculo se rellenan con un
    cero a la izquierda. NO es lo mismo que correr los seis contra los primeros
    seis pesos: el relleno desplaza cada digito un lugar, asi que saltearlo da
    un verificador equivocado para toda una generacion de socios.
    """
    siete = str(digitos).zfill(7)
    suma = sum(int(d) * p for d, p in zip(siete, _PESOS_CI))
    return str((10 - suma % 10) % 10)


def fuera_de_canon(donde, valor, spec):
    """Un valor que no está en los `valores` declarados, o no cumple `formato`.

    Es lo que impide que la deriva vuelva. Medido antes de declararlos: el
    concepto «socio titular» se escribia de 4 formas y `servicio` de 12, y en 39
    de 47 fichas ninguna fila coincidia EXACTO con `ute`/`ose`. Un evaluador
    determinista concluye mal con eso, en silencio.
    """
    out = []
    vals = spec.get("valores")
    if vals and valor not in vals:
        out.append(f"canon  {donde} vale {valor!r}, que no está en los valores "
                   f"declarados: {', '.join(map(str, vals))}")
    fmt = spec.get("formato")
    rx = FORMATOS.get(fmt)
    if rx and isinstance(valor, str) and not rx.match(valor):
        out.append(f"formato  {donde} vale {valor!r} y el declarado es '{fmt}'")
    # El formato no alcanza: `9.876.543-1` lo cumple y no existe. Medido sobre
    # las 2004 cedulas del corpus, 10 tienen el verificador mal y 8 de esas 10
    # estan en la misma columna —la de cedulas manuscritas del Acta—, que es
    # justo donde el protocolo dice que no habia con que contrastar. Ahora si.
    # S13 y S16 cruzan por cedula: una con el verificador mal no cruza con nada
    # y el control concluye que falta una persona que si esta.
    elif fmt == "N.NNN.NNN-N o NNN.NNN-N" and isinstance(valor, str) and rx:
        d = re.sub(r"\D", "", valor)
        cuerpo, dv = d[:-1], d[-1]
        if verificador_ci(cuerpo) != dv:
            out.append(f"cedula  {donde} vale {valor!r} y el digito verificador "
                       f"no cierra: para esos {len(cuerpo)} digitos seria "
                       f"-{verificador_ci(cuerpo)}. O el verificador esta mal "
                       f"leido, o lo estan los otros {len(cuerpo)}.")
    return out


def nivel_de(ficha):
    """'C' o 'S': de que nivel son los controles que le tocan a esta ficha."""
    return "C" if ficha.get("tipo") == "cooperativa" else "S"


def aplica_a_la_ficha(cat, ficha):
    """Si el `aplica_a` del control alcanza a esta unidad.

    Esta a nivel de modulo y no adentro de `cobertura()` porque es la regla que
    decide `no_aplica`, y la necesita tambien `preevaluar.py`: el Cuadro de
    Division es solo de usuarios y la planilla solo de propietarios de primera
    vez, asi que en una cooperativa de propietarios C16-C19 no se evaluan, no se
    incumplen. Tenerla escrita dos veces es tenerla distinta.
    """
    a = cat.get("aplica_a")
    if a in (None, "todas", "todos"):
        return True
    ident = ficha.get("identificacion") or {}
    regimen = ident.get("regimen")
    if a == "usuarios":
        return regimen == "usuarios"
    if a == "propietarios":
        return regimen == "propietarios"
    if a == "propietarios_primera_vez":
        return regimen == "propietarios" and bool(ident.get("primera_vez"))
    return True


def cobertura(ficha):
    """Controles que el catálogo exige para esta unidad y la ficha no trae.

    Sin esto, agregar un control al catálogo no rompe nada ni avisa nada: las
    fichas viejas simplemente no lo tienen y el visor no lo dibuja.
    """
    nivel = nivel_de(ficha)
    faltan = [cid for cid, cat in sorted(CATALOGO.items())
              if cid.startswith(nivel) and aplica_a_la_ficha(cat, ficha)
              and cid not in (ficha.get("controles") or {})]
    if not faltan:
        return []
    return [f"cobertura  la ficha no evalúa {len(faltan)} control(es) del catálogo: "
            f"{', '.join(faltan)}. Si se agregaron después, hay que reprocesar o "
            f"resolverlos a mano en el visor."]


def controles_por_documento(ficha):
    """Las claves de `documentos.<t>.controles` tienen que ser transversales.

    El catalogo declara unos pocos controles con `documento: todos` —«controles
    que cada documento debe cumplir, se evaluan por documento y aparecen en el
    encabezado de cada uno»—: hoy S01 (pertenencia) y S02 (legibilidad). Los
    escribe el extractor, que es el unico con la pagina abierta.

    Nada los validaba. `cobertura()` recorre los controles de RAIZ y filtra por
    el prefijo del id, asi que un S01 escrito en una ficha de cooperativa no
    entra en ningun chequeo: ni se exige ni se objeta. En COVIDECO 1 el hallazgo
    mas grave del paquete —una marca agregada al F20 el dia despues de firmado—
    quedo archivado justo ahi, bajo una clave que para esa ficha nadie mira.

    Esto no arregla la asimetria de nombres —S01 en una ficha de cooperativa
    sigue leyendose raro—, pero cierra el agujero: una clave que el catalogo no
    declara transversal, o un documento que no existe, ahora se cantan.
    """
    out = []
    transversales = {cid for cid, cat in CATALOGO.items()
                     if cat.get("documento") == "todos"}
    for tipo, doc in sorted((ficha.get("documentos") or {}).items()).__iter__():
        if not isinstance(doc, dict):
            continue
        for cid in sorted((doc.get("controles") or {})):
            if cid not in CATALOGO:
                out.append(f"control  documentos.{tipo}.controles trae {cid!r}, "
                           f"que no esta en el catalogo")
            elif cid not in transversales:
                out.append(f"control  documentos.{tipo}.controles trae {cid!r}, "
                           f"que el catalogo declara para el documento "
                           f"{CATALOGO[cid].get('documento')!r} y no como "
                           f"transversal (`documento: todos`)")
    return out


def _ver(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


UMBRAL_CONFIANZA = 0.85


def concluye_sin_respaldo(ficha):
    """Controles que concluyen apoyados en un dato por debajo del umbral.

    Es la regla central de `confiabilidad-extraccion.md` y del protocolo —«una
    confianza baja no observa»— y hasta ahora dependia de que cada agente se
    acordara. Medido: 7 controles del corpus concluyen bajo 0,85, **dos de ellos
    observaciones ya emitidas**. Y otros 49 lo harian al corregir la confianza al
    minimo de sus entradas, que es como el esquema la define.

    Observar sobre un dato flojo le cuesta a la cooperativa una ronda entera. Por
    debajo del umbral el control va a `revision_humana` con su `hallazgo`: la
    analista mira la pagina, que es barato, y decide.
    """
    malos = []
    for cid, c in sorted((ficha.get("controles") or {}).items()):
        conf = c.get("confianza")
        if conf is None or c.get("estado") not in ("cumple", "observado"):
            continue
        if conf < UMBRAL_CONFIANZA:
            malos.append(f"{cid} ({c['estado']}, confianza {conf})")
    if not malos:
        return []
    return [f"confianza  {len(malos)} control(es) concluyen sobre un dato por debajo "
            f"de {UMBRAL_CONFIANZA}: {', '.join(malos)}. Por debajo del umbral el "
            f"control deriva a la analista, no concluye."]



def derivados_viejos(ficha):
    """Campos derivados que ya no coinciden con lo que los deriva.

    Un valor calculado y guardado se pone viejo solo cuando su insumo cambia, y
    nadie se entera. `acta.fecha.dias_hasta_solicitud` de Covitrau decia 3 y
    eran 5: se calculo cuando la fecha de solicitud era un supuesto y despues la
    analista la confirmo dos dias mas tarde. Lo encontro un agente leyendo la
    ficha, no el validador, que es al reves de como deberia ser.
    """
    sol = (ficha.get("identificacion") or {}).get("fecha_solicitud")
    if not sol:
        return []
    try:
        d_sol = datetime.date.fromisoformat(sol)
    except (ValueError, TypeError):
        return []
    avisos = []
    acta = (ficha.get("documentos") or {}).get("acta_asamblea") or {}
    for v in acta.get("versiones", []):
        val = ((v.get("datos") or {}).get("fecha") or {}).get("valor")
        for fila in (val if isinstance(val, list) else [val]):
            if not isinstance(fila, dict) or fila.get("dias_hasta_solicitud") is None:
                continue
            try:
                real = (d_sol - datetime.date.fromisoformat(fila.get("fecha"))).days
            except (ValueError, TypeError):
                continue
            if real != fila["dias_hasta_solicitud"]:
                avisos.append(
                    f"derivado  acta.fecha.dias_hasta_solicitud dice "
                    f"{fila['dias_hasta_solicitud']} y son {real}: de "
                    f"{fila.get('fecha')} a la solicitud del {sol}. Se calculo "
                    f"contra otra fecha, o la de solicitud cambio despues.")
    return avisos



def sin_hallazgo(ficha):
    """Controles resueltos que no explican por que.

    El esquema solo exige `estado`, asi que un control puede quedar sin una sola
    palabra para la analista y validar igual. Paso en la primera corrida del
    evaluador: 16 de 30 controles `cumple` salieron con el `hallazgo` vacio. El
    visor los dibuja en blanco y la analista no sabe si el control se miro de
    verdad o si alguien puso `cumple` para cerrar.

    `no_aplica` y `pendiente_dato` tambien lo llevan, y los escribe el script:
    decir «no se evalua porque la cooperativa es de propietarios» es informacion.
    """
    faltan = [cid for cid, c in sorted((ficha.get("controles") or {}).items())
              if not str(c.get("hallazgo") or "").strip()]
    if not faltan:
        return []
    return [f"hallazgo  {len(faltan)} control(es) resueltos sin explicar por que: "
            f"{', '.join(faltan[:12])}"
            f"{'…' if len(faltan) > 12 else ''}. El visor los dibuja vacios."]


def version_esquema(ficha):
    """Avisa si la ficha quedó en una versión de esquema anterior a la vigente.

    La vigente es el destino de la última migración declarada en
    `diseno/migraciones/`: no hay una constante que pueda discrepar. Se lee del
    nombre del archivo para no tener que ejecutarlas sólo para preguntar.
    """
    destinos = []
    for f in (RAIZ / "esquema/migraciones").glob("*.py"):
        if f.name.startswith("_") or "-a-" not in f.stem:
            continue
        destinos.append(f.stem.split("-a-")[-1])
    if not destinos:
        return []
    vigente = max(destinos, key=_ver)
    actual = ficha.get("schema_version", "1.0")
    if _ver(actual) < _ver(vigente):
        return [f"esquema  la ficha está en la versión {actual} y la vigente es "
                f"{vigente}. Correr: python diseno/migrar.py <ficha>"]
    return []


def evidencia_sin_archivo(ficha):
    """`evidencia.archivo` que no coincide con ninguna `archivos[].ruta`.

    Importa mas de lo que parece: el chequeo de corroboracion de manuscritos
    junta el dato con su archivo POR LA RUTA, y si no coinciden no se dispara.
    O sea que un error de ruta no solo pierde la trazabilidad: **apaga en
    silencio un control de calidad**. Lo mismo si el archivo no declara
    `naturaleza`.
    """
    avisos = []
    # Contra TODA la ficha, no contra la version: hay documentos que citan
    # archivos de otro a proposito. `bps` ("respaldo por integrante") apunta a
    # las paginas que tiene `bps_hln`, y eso es correcto.
    todas = {a.get("ruta")
             for d in (ficha.get("documentos") or {}).values()
             for ver in d.get("versiones", [])
             for a in (ver.get("archivos") or []) if isinstance(a, dict)}
    for tipo, doc in (ficha.get("documentos") or {}).items():
        for v in doc.get("versiones", []):
            archivos = [a for a in (v.get("archivos") or []) if isinstance(a, dict)]
            rutas = todas
            sin_nat = [a.get("ruta") for a in archivos if not a.get("naturaleza")]
            for campo, dato in (v.get("datos") or {}).items():
                if not isinstance(dato, dict):
                    continue
                ruta = (dato.get("evidencia") or {}).get("archivo")
                if ruta and ruta not in rutas:
                    avisos.append(
                        f"evidencia  {tipo}.{campo} (v{v.get('v')}) cita "
                        f"'{ruta}', que no figura en los archivos de ninguna "
                        f"versión de la ficha. La cita queda huérfana y el "
                        f"chequeo de manuscritos no puede dispararse.")
            if sin_nat:
                avisos.append(
                    f"evidencia  {tipo} (v{v.get('v')}): {len(sin_nat)} archivo(s) "
                    f"sin `naturaleza`. Sin eso no se puede saber si un dato salió "
                    f"de un manuscrito, y la corroboración no se exige.")
    return avisos


def archivos_sin_hash(ficha):
    """Archivos sin `hash`. Nivel aviso, no problema: hay 475 ya escritos asi.

    El flujo de reenvio depende de esto —un archivo de ronda 2 que es byte a
    byte uno de la ronda 1, renombrado, no se re-analiza— y hoy la cobertura es
    del 51% y bajando: Covidusa tiene 100% y Covitrau, el mas nuevo, 2,9%.
    Nadie lo detectaba porque ni el esquema ni el validador lo reclamaban.
    """
    sin = tot = 0
    for doc in (ficha.get("documentos") or {}).values():
        for v in doc.get("versiones", []):
            for a in (v.get("archivos") or []):
                if isinstance(a, dict):
                    tot += 1
                    sin += not a.get("hash")
    if not sin:
        return []
    return [f"hash  {sin} de {tot} archivo(s) sin `hash`: un reenvío no va a poder "
            f"detectar que mandaron el mismo archivo renombrado. Lo rellena "
            f"`fusionar-extraido.py --rellenar-hash`, no hace falta reprocesar."]


def manuscrito_sin_corroborar(ficha):
    """Lecturas manuscritas con confianza alta que no dicen con qué se verificaron.

    Medido sobre 33 socios: el cuadro de gastos del F21 es manuscrito en todos y
    acertó 25 de 25 cuando se leyó con confianza alta, porque el formulario
    escribe su propio total y la suma cierra. La columna de cédulas del Acta
    también es manuscrita, también se escribió con confianza alta, y acertó 13
    de 23: ahí no hay con qué contrastar.

    No es la letra lo que decide, es si algo puede verificarla.
    """
    avisos = []
    for tipo, doc in (ficha.get("documentos") or {}).items():
        for v in doc.get("versiones", []):
            # naturaleza vive en el archivo; el dato la alcanza por su evidencia
            natura = {a.get("ruta"): a.get("naturaleza")
                      for a in (v.get("archivos") or []) if isinstance(a, dict)}
            for campo, dato in (v.get("datos") or {}).items():
                if not isinstance(dato, dict):
                    continue
                conf = dato.get("confianza")
                if dato.get("origen") != "extraido" or conf is None or conf < 0.85:
                    continue
                if dato.get("corroborado"):
                    continue
                ruta = (dato.get("evidencia") or {}).get("archivo")
                if natura.get(ruta) != "manuscrito":
                    continue
                avisos.append(
                    f"corroboracion  {tipo}.{campo} (v{v.get('v')}) se leyó de un "
                    f"manuscrito con confianza {conf} y no dice con qué se verificó. "
                    f"O se corrobora —la suma que el documento declara, un segundo "
                    f"documento, una fuente estructurada— y se escribe en "
                    f"`corroborado`, o la confianza baja de 0.85 y el control deriva.")
    return avisos


def declarado(campo, campos):
    """¿`campo` esta declarado en `campos`?

    Hay claves que llevan punto a proposito porque espejan una ruta
    —`historico.documento.version_previa`—, asi que no alcanza con partir por el
    primer punto: primero se prueba el nombre entero y despues la raiz.
    """
    return campo in campos or campo.split(".")[0] in campos


def catalogo_coherente():
    """Entradas del catalogo que no resuelven contra nada declarado.

    Es un chequeo del CATALOGO, no de una ficha: corre siempre, aunque no se
    pase ningun archivo. Existe porque la etapa de evaluacion es un script que
    sigue `entradas` hasta un campo concreto, y una entrada que no resuelve la
    rompe en silencio. Antes de la tabla de alias habia 31; el objetivo es cero.
    """
    problemas = []
    for cid, cat in sorted(CATALOGO.items()):
        for e in (cat.get("entradas") or []):
            clase, doc, campo = resolver_entrada(e)
            if clase is None:
                problemas.append(f"catálogo  {cid}: la entrada '{e}' no resuelve "
                                 f"contra ningún documento, alias ni bloque declarado")
            elif clase == "documento" and campo:
                campos = DOCUMENTOS[doc].get("campos") or {}
                if not declarado(campo, campos):
                    problemas.append(f"catálogo  {cid}: la entrada '{e}' nombra "
                                     f"'{campo}', que no es un campo de {doc}")
                elif "." in campo and campo not in campos:
                    # La entrada baja a una COLUMNA: `f21.ingresos.nominal`. Se
                    # usa cuando el control no necesita el campo entero sino una
                    # columna concreta —S08 compara contra nominales, no contra
                    # liquidos— y entonces `cobertura-datos.py` puede ver que el
                    # documento esta pero esa columna no. Si la columna no existe
                    # hay que decirlo: una entrada que no resuelve rompe el
                    # evaluador en silencio.
                    raiz, _, col = campo.partition(".")
                    cols = ((campos.get(raiz) or {}).get("columnas") or {})
                    if col and col not in cols:
                        problemas.append(
                            f"catálogo  {cid}: la entrada '{e}' nombra la columna "
                            f"'{col}', que no está declarada en {doc}.{raiz}. "
                            f"Declaradas: {', '.join(sorted(cols)) or 'ninguna'}")
            elif clase == "estructura" and campo:
                # Mismo chequeo para archivo/documento/historico. Sin esto, una
                # entrada puede apuntar a un campo inventado del bloque
                # `estructura` y nadie se entera: paso con S01 y S02, que durante
                # un rato apuntaron a cuatro campos que ningun archivo escribia.
                campos = (ESTRUCTURA[doc].get("campos") or {})
                if not declarado(campo, campos):
                    problemas.append(f"catálogo  {cid}: la entrada '{e}' nombra "
                                     f"'{campo}', que no es un campo declarado de "
                                     f"estructura.{doc}")
    return problemas


def validar_manifiesto(doc):
    """`db/manifiesto.json`: que es cada pagina. Lo escribe el clasificador.

    Lo que se chequea mas alla del esquema es que lo que dijo el agente sea
    usable aguas abajo: que los documentos existan en el diccionario, que el
    nivel y el socio sean coherentes, y que el modelo elegido o siga la tabla o
    explique por que no.
    """
    problemas = [
        f"esquema  {'/'.join(map(str, e.path)) or '(raíz)'}: {e.message}"
        for e in sorted(Draft202012Validator(ESQUEMA_MANIFIESTO).iter_errors(doc),
                        key=lambda x: list(x.path))]
    avisos, notas = [], []

    vistos = {}
    for a in doc.get("archivos") or []:
        ruta = a.get("ruta", "?")
        tipo = a.get("documento")
        if tipo and tipo not in DOCUMENTOS:
            problemas.append(f"manifiesto  {ruta}: '{tipo}' no es un documento del "
                             f"diccionario. Si no se reconoce, va a sin_clasificar.")
            continue
        decl = DOCUMENTOS.get(tipo) or {}
        if decl.get("nivel") and a.get("nivel") and decl["nivel"] != a["nivel"]:
            problemas.append(f"manifiesto  {ruta}: dice nivel '{a['nivel']}' pero "
                             f"'{tipo}' es de nivel '{decl['nivel']}'")
        if a.get("nivel") == "cooperativa" and a.get("socio") is not None:
            problemas.append(f"manifiesto  {ruta}: es de cooperativa y trae socio")
        if a.get("nivel") == "socio" and a.get("socio") is None:
            problemas.append(f"manifiesto  {ruta}: es de socio y no dice cuál")
        # El modelo o sigue la tabla, o se explica. Un ruteo silencioso no se
        # puede auditar ni calibrar.
        esperado = modelo_de(tipo)
        if a.get("modelo") and a["modelo"] != esperado and not a.get("excepcion"):
            avisos.append(f"manifiesto  {ruta}: usa {a['modelo']} y la tabla dice "
                          f"{esperado}, sin decir por qué (falta `excepcion`)")
        # La excepcion tiene que ser coherente con lo que el propio agente dijo
        # del archivo. Paso en COVIMA 90: un F21 con `naturaleza: manuscrito` y
        # la excepcion «F21 impreso, no manuscrito» para bajarlo a sonnet. Los
        # dos no pueden ser ciertos, y de `naturaleza` depende ademas la regla de
        # corroboracion del protocolo: si el archivo es manuscrito de verdad, el
        # dato leido con confianza alta tiene que decir con que se verifico.
        if (a.get("excepcion") and a.get("naturaleza") == "manuscrito"
                and re.search(r"impres|digital|no manuscrit", a["excepcion"], re.I)):
            avisos.append(f"manifiesto  {ruta}: dice `naturaleza: manuscrito` y la "
                          f"excepcion dice lo contrario ({a['excepcion']!r}). Una de "
                          f"las dos esta mal, y de `naturaleza` depende la regla de "
                          f"corroboracion, no solo el ruteo.")
        if a.get("confianza") is not None and a["confianza"] < 0.85:
            notas.append(f"manifiesto  {ruta}: clasificado con confianza "
                         f"{a['confianza']} — conviene que lo mire la analista")
        if ruta in vistos:
            problemas.append(f"manifiesto  {ruta}: aparece dos veces")
        vistos[ruta] = True

    if not doc.get("archivos"):
        problemas.append("manifiesto  no clasificó ningún archivo")
    for s in doc.get("sin_clasificar") or []:
        notas.append(f"manifiesto  sin clasificar: {s.get('ruta')} — {s.get('motivo')}")
    return problemas, avisos, notas


def grupos_de(manifiesto):
    """Las tandas de extraccion: una por (unidad x modelo).

    Es deterministico, asi que lo hace un script y no un agente. Agrupar por
    modelo —y no un agente por documento— deja ~2 agentes por socio en vez de 7,
    con el mismo ruteo: medido, el 92% de los archivos van a sonnet y el 7% a
    opus, y los manuscritos se concentran en cuatro tipos de documento.
    """
    g = {}
    for a in manifiesto.get("archivos") or []:
        unidad = "cooperativa" if a.get("nivel") == "cooperativa"             else f"socio-{a.get('socio')}"
        clave = (unidad, a.get("modelo") or modelo_de(a.get("documento")))
        d = g.setdefault(clave, {"unidad": unidad, "modelo": clave[1],
                                 "documentos": set(), "archivos": 0})
        d["documentos"].add(a.get("documento"))
        d["archivos"] += 1
    return sorted(({"unidad": v["unidad"], "modelo": v["modelo"],
                    "documentos": sorted(x for x in v["documentos"] if x),
                    "archivos": v["archivos"]} for v in g.values()),
                  key=lambda x: (x["unidad"] != "cooperativa", x["unidad"], x["modelo"]))


def validar_paquete(doc):
    """`db/paquete.json` no es una ficha: tiene su propio esquema.

    Sin esto, `validar.py db/*.json` —que es como esta documentado— fallaba en
    todos los paquetes en cuanto aparecio este archivo.
    """
    problemas = [
        f"esquema  {'/'.join(map(str, e.path)) or '(raíz)'}: {e.message}"
        for e in sorted(Draft202012Validator(ESQUEMA_PAQUETE).iter_errors(doc),
                        key=lambda x: list(x.path))]
    avisos, notas = [], []
    ident = doc.get("identificacion") or {}
    for k in ("fecha_solicitud", "mes_carga"):
        if not ident.get(k):
            avisos.append(f"paquete  falta {k}: es un dato que carga la analista, "
                          f"no sale de ningún documento")
    if not ident.get("regimen"):
        notas.append("paquete  el régimen todavía no está determinado: lo fija el cabezal")
    if ident.get("fecha_solicitud") and not ident.get("fecha_solicitud_confirmada"):
        notas.append("paquete  la fecha de solicitud es un supuesto sin confirmar contra "
                     "el correo: los controles de ventana van a derivar a revisión")
    inv = doc.get("inventario") or {}
    if inv.get("sin_renderizar"):
        avisos.append(f"paquete  {inv['sin_renderizar']} PDF sin renderizar: "
                      f"ilegibles para el análisis con visión")
    return problemas, avisos, notas


IDENT_OK = ("cooperativa", "departamento", "regimen", "mes_carga",
            "socio", "vivienda", "primera_vez", "fecha_solicitud")


def rutas_del_manifiesto(db: pathlib.Path):
    """{ruta: (unidad, modelo, documento)} de lo que el manifiesto clasifico.

    Las `sin_clasificar` NO entran: esas la analista las ve en el informe, con
    su motivo. Lo que se cuenta aca es lo que alguien dijo que ES un documento.
    """
    f = db / "manifiesto.json"
    if not f.exists():
        return {}
    try:
        man = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for a in man.get("archivos") or []:
        ruta = a.get("ruta")
        if not ruta:
            continue
        unidad = ("cooperativa" if a.get("nivel") == "cooperativa"
                  else f"socio-{a.get('socio')}")
        out[ruta] = (unidad, a.get("modelo"), a.get("documento"))
    return out


def rutas_reclamadas(ficha):
    """Las rutas que una ficha o un fragmento dice haber leido o no ubicado."""
    out = set()
    for doc in (ficha.get("documentos") or {}).values():
        if not isinstance(doc, dict):
            continue
        for ver in (doc.get("versiones") or []):
            for a in (ver.get("archivos") or []):
                if isinstance(a, dict) and a.get("ruta"):
                    out.add(a["ruta"])
    for a in (ficha.get("archivos_sin_ubicar") or []):
        r = a.get("ruta") if isinstance(a, dict) else a
        if r:
            out.add(r)
    return out


def paginas_perdidas(fragmento, p_ruta):
    """Rutas que el manifiesto le asigno a este fragmento y el fragmento no trae.

    El peor modo de falla del pipeline, y no es teorico: un clasificador puso 29
    paginas seguidas de un socio como `servicios`, el extractor leyo el grupo y
    no reclamo cuatro de ellas —dos Historias Laborales Nominadas—, y la ficha
    quedo diciendo que ese documento no habia llegado. `--estricto` la aprobo,
    `cobertura-datos.py` dijo que la extraccion alcanzaba, y cuatro controles
    derivaron a la analista con el hallazgo «no hay bps_hln en la ficha».

    Las paginas estaban en disco, clasificadas con 0,95 de confianza. Si nadie
    hubiera leido el informe del extractor, la analista le habria pedido a la
    cooperativa un documento que ya estaba en la carpeta.

    Es exacto, no heuristico: una ruta clasificada esta reclamada o no esta.
    """
    # `db/extraido/<unidad>/<modelo>.json`: db esta DOS niveles arriba,
    # igual que en `identificacion_del_paquete()`.
    db = p_ruta.parents[2]
    unidad, modelo = p_ruta.parent.name, p_ruta.stem
    asignadas = {r for r, (u, m, _) in rutas_del_manifiesto(db).items()
                 if u == unidad and m == modelo}
    if not asignadas:
        return []                 # sin manifiesto no se puede comparar
    faltan = sorted(asignadas - rutas_reclamadas(fragmento))
    if not faltan:
        return []
    docs = rutas_del_manifiesto(db)
    detalle = ", ".join(f"{r} ({docs[r][2]})" for r in faltan[:4])
    return [f"perdidas  el manifiesto te asigno {len(faltan)} archivo(s) que este "
            f"fragmento no reclama ni pone en `archivos_sin_ubicar`: {detalle}"
            + (f" y {len(faltan) - 4} mas" if len(faltan) > 4 else "")
            + ". Una pagina clasificada y no leida desaparece: la ficha va a "
              "decir que el documento no llego."]


def identificacion_del_paquete(p_ruta):
    """La `identificacion` de `db/paquete.json`, para validar un fragmento.

    El fragmento no la trae porque no es suya —la pone `fusionar-extraido.py`—
    pero el esquema la exige. Leerla del paquete en vez de inventarla hace que un
    paquete mal preparado se note acá y no tres pasos despues.
    """
    pq = p_ruta.parents[2] / "paquete.json"
    if not pq.exists():
        return {}
    doc = json.loads(pq.read_text(encoding="utf-8"))
    ident = {k: v for k, v in (doc.get("identificacion") or {}).items()
             if k in IDENT_OK and v is not None}
    unidad = p_ruta.parent.name
    if unidad.startswith("socio-"):
        ident["socio"] = int(unidad.split("-", 1)[1])
    return ident


def validar(ruta, solo_extraccion=False):
    """`solo_extraccion=True` valida una ficha a MITAD de camino: documentos y
    datos escritos, controles todavia vacios. Es el modo del extractor."""
    ficha = json.loads(pathlib.Path(ruta).read_text(encoding="utf-8"))
    perdidas_frag = []          # paginas que el manifiesto asigno y nadie leyo
    if pathlib.Path(ruta).name == "manifiesto.json":
        return validar_manifiesto(ficha)
    # Un TROZO de manifiesto: `db/manifiesto/<unidad>.json`. Clasificar es por
    # unidad —285 paginas no entran en la ventana de un agente— y sin esto el
    # agente no tiene como chequear lo que escribio: se enteraria recien al
    # fundir, con diez trozos ya pagados. El andamiaje lo pone el fusionador,
    # asi que se completa aca para poder correr el mismo chequeo.
    # Un FRAGMENTO de extraccion: `db/extraido/<unidad>/<modelo>.json`. Un socio
    # se extrae con dos o tres agentes —uno por modelo— y cada uno escribe
    # `{documentos}` sin andamiaje. Sin esto, el agente no tiene con que
    # chequearse: las instrucciones le decian que validara la ficha, que recien
    # existe despues de fundir, y entonces el validador le reclamaba seis cosas
    # que no son suyas (`schema_version`, `tipo`, `identificacion`, `estado`,
    # `controles`, `version_actual`). Paso al extraer el cabezal de COVIMA 90.
    p_ruta = pathlib.Path(ruta)
    if len(p_ruta.parents) > 1 and p_ruta.parents[1].name == "extraido":
        if not isinstance(ficha, dict) or not isinstance(ficha.get("documentos"), dict):
            return ([f"fragmento  tiene que ser un objeto con `documentos`; "
                     f"es {type(ficha).__name__}"], [], [])
        if not ficha["documentos"]:
            return ([f"fragmento  `documentos` esta vacio: no se extrajo nada. "
                     f"Si de verdad no habia nada que leer, eso se dice en el "
                     f"informe, no entregando un fragmento vacio."], [], [])
        # El guardia de paginas perdidas. Va ACA, que es el punto mas barato:
        # el extractor corre esto antes de entregar, asi que el error se atrapa
        # antes de fundir y antes de gastar un evaluador.
        perdidas_frag = paginas_perdidas(ficha, p_ruta)
        ficha = {
            "schema_version": ESQUEMA.get("properties", {}).get(
                "schema_version", {}).get("const", "1.2"),
            "tipo": "cooperativa" if p_ruta.parent.name == "cooperativa" else "socio",
            "generado": "2000-01-01T00:00:00Z",
            "actualizado": "2000-01-01T00:00:00Z",
            # La identificacion sale de `db/paquete.json`, que esta dos niveles
            # arriba: el esquema la exige y el fragmento no la trae porque no es
            # suya. Inventar valores taparia un paquete mal preparado.
            "identificacion": identificacion_del_paquete(p_ruta),
            "estado": {"resultado": "en_analisis", "ronda": 1},
            "controles": {},
            **{k: v for k, v in ficha.items()
               if k in ("documentos", "archivos_sin_ubicar")},
        }
        for d in ficha["documentos"].values():
            vs = [v.get("v") for v in (d.get("versiones") or [])
                  if isinstance(v.get("v"), int)]
            if vs:
                d.setdefault("version_actual", max(vs))
        solo_extraccion = True

    if pathlib.Path(ruta).parent.name == "manifiesto":
        if not isinstance(ficha, dict):
            return ([f"manifiesto  el trozo es {type(ficha).__name__} y tiene que "
                     f"ser un objeto con `archivos`, `sin_clasificar` y `avisos`"],
                    [], [])
        return validar_manifiesto({
            "schema_version": "1.0",
            "paquete": pathlib.Path(ruta).parents[2].name,
            **{k: v for k, v in ficha.items()
               if k in ("archivos", "sin_clasificar", "avisos",
                        "generado", "modelo_usado")},
        })
    if pathlib.Path(ruta).name == "paquete.json" or (
            "identificacion" in ficha and "controles" not in ficha
            and "inventario" in ficha):
        return validar_paquete(ficha)
    problemas = list(perdidas_frag)

    for e in sorted(Draft202012Validator(ESQUEMA).iter_errors(ficha), key=lambda x: list(x.path)):
        problemas.append(f"esquema  {'/'.join(map(str, e.path)) or '(raíz)'}: {e.message}")

    # Coherencia con el catálogo
    for cid, ctrl in ficha.get("controles", {}).items():
        cat = CATALOGO.get(cid)
        if not cat:
            problemas.append(f"catálogo  {cid}: no existe en el catálogo")
            continue
        for campo in ("efecto", "decide"):
            if campo in ctrl and ctrl[campo] != cat.get(campo):
                problemas.append(
                    f"catálogo  {cid}.{campo}: la ficha dice '{ctrl[campo]}', "
                    f"el catálogo dice '{cat.get(campo)}'")
        if ctrl.get("estado") == "pendiente_dato" and not cat.get("campo_analista"):
            problemas.append(f"catálogo  {cid}: pendiente_dato pero el catálogo no define campo_analista")

    # El vocabulario se exige a las fichas nuevas. Las escritas antes de que
    # existiera documentos.yml traen deriva de nombres que no vale la pena mapear
    # a mano: se re-analizan con el diccionario en el prompt.
    avisos = vocabulario(ficha)
    if not solo_extraccion:
        # En etapa de extraccion los controles todavia no existen: exigir
        # cobertura ahi haria que el extractor reporte `x` siempre.
        avisos += cobertura(ficha)
    avisos += controles_por_documento(ficha)
    avisos += sin_hallazgo(ficha)
    avisos += derivados_viejos(ficha)
    avisos += concluye_sin_respaldo(ficha)
    avisos += version_esquema(ficha)
    avisos += evidencia_sin_archivo(ficha)
    # El hash va como NOTA y no como aviso: hay 475 archivos ya escritos sin el,
    # y `--estricto` promueve avisos. Invalidar fichas correctas escritas antes
    # de que existiera el chequeo seria castigar el historial, que es la misma
    # razon por la que las notas existen.
    notas = manuscrito_sin_corroborar(ficha) + archivos_sin_hash(ficha)
    problemas += claves_desconocidas(ficha)

    # El campo que declara el control tiene que existir en el documento
    for cid, ctrl in ficha.get("controles", {}).items():
        cat = CATALOGO.get(cid)
        if not cat or not cat.get("campo"):
            continue
        decl = DOCUMENTOS.get(cat["documento"]) or {}
        if cat["campo"] not in (decl.get("campos") or {}):
            problemas.append(
                f"catálogo  {cid}.campo '{cat['campo']}' no existe en "
                f"{cat['documento']}")

    # Un campo_analista marcado como no conforme tiene que observar
    for cid, campo in ficha.get("campos_analista", {}).items():
        if campo.get("conforme") is False:
            est = ficha.get("controles", {}).get(cid, {}).get("estado")
            if est not in ("observado", "detenido"):
                problemas.append(
                    f"coherencia  {cid}: el analista marcó que el dato no cumple "
                    f"pero el control está '{est}'")

    # El veredicto de la analista sobre un control sin campo_analista tiene que
    # coincidir con el estado: si dijo que no cumple, el control observa.
    for cid, ctrl in ficha.get("controles", {}).items():
        ver = ctrl.get("veredicto_analista") or {}
        if not ver:
            continue
        conforme, est = ver.get("conforme"), ctrl.get("estado")
        if conforme is False and est not in ("observado", "detenido"):
            problemas.append(
                f"coherencia  {cid}: la analista marcó que no cumple pero el control está '{est}'")
        if conforme is True and est != "cumple":
            problemas.append(
                f"coherencia  {cid}: la analista marcó que cumple pero el control está '{est}'")
        if conforme is False and not (ctrl.get("observacion") or {}).get("texto"):
            problemas.append(
                f"coherencia  {cid}: marcado como no cumple pero sin texto de observación")

    # Un campo_analista sin cargar obliga a pendiente_dato en su control
    for cid, campo in ficha.get("campos_analista", {}).items():
        if not campo.get("cargado"):
            est = ficha.get("controles", {}).get(cid, {}).get("estado")
            if est not in (None, "pendiente_dato", "no_aplica"):
                problemas.append(f"coherencia  {cid}: dato sin cargar pero el control está '{est}'")

    # version_actual tiene que existir entre las versiones
    for tipo, doc in ficha.get("documentos", {}).items():
        vs = {v["v"] for v in doc.get("versiones", [])}
        va = doc.get("version_actual")
        if vs and va not in vs:
            problemas.append(f"documentos  {tipo}: version_actual {va} no está en {sorted(vs)}")
        for v in doc.get("versiones", []):
            if v.get("compara_con") and v["compara_con"] not in vs:
                problemas.append(f"documentos  {tipo} v{v['v']}: compara_con apunta a una versión inexistente")

    # Un cambio no observado tiene que disparar S12
    hay_no_observado = any(
        c.get("era_lo_observado") is False
        for doc in ficha.get("documentos", {}).values()
        for v in doc.get("versiones", [])
        for c in v.get("cambios", []))
    cid = "S12" if ficha.get("tipo") == "socio" else "C21"
    if hay_no_observado:
        ctrl = ficha.get("controles", {}).get(cid)
        if ctrl is None:
            problemas.append(
                f"coherencia  hay cambios con era_lo_observado:false y {cid} no está en la ficha")
        elif ctrl.get("estado") == "cumple":
            problemas.append(
                f"coherencia  {cid}: hay cambios no observados pero el control figura como cumple")

    # responde_a sólo puede nombrar controles cuya observación se comunicó
    for tipo, doc in ficha.get("documentos", {}).items():
        for v in doc.get("versiones", []):
            for rid in v.get("responde_a", []):
                obs = ficha.get("controles", {}).get(rid, {}).get("observacion") or {}
                if not obs.get("enviada"):
                    problemas.append(
                        f"coherencia  {tipo} v{v['v']}: responde_a nombra {rid}, cuya observación "
                        f"nunca se envió. Si el documento aporta sobre un pendiente, va en aporta_a.")

    return problemas, avisos, notas


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    estricto = "--estricto" in sys.argv
    verbose = "--avisos" in sys.argv
    # El extractor escribe documentos y deja `controles: {}`. Exigirle cobertura
    # seria pedirle que haga el trabajo de la etapa siguiente.
    extraccion = "--extraccion" in sys.argv
    # Sin argumentos corre SOLO el guardia de catalogo. Antes apuntaba a una
    # ficha de muestra del corpus, y cuando esa ficha dejo de existir el
    # comando empezo a crashear: el chequeo mas usado del repo dependia de un
    # archivo de datos que nadie prometio conservar.
    rutas = args
    Draft202012Validator.check_schema(ESQUEMA)
    fallos = 0
    incoherente = catalogo_coherente()
    if not rutas and not incoherente:
        print("✓ catálogo  las entradas de controles.yml resuelven contra "
              "documentos.yml")
        return 0
    if incoherente:
        print(f"✗ catálogo  ({len(incoherente)} entrada(s) que no resuelven)")
        for x in incoherente[:8]:
            print(f"    {x}")
        fallos += 1
    for r in rutas:
        p, avisos, notas = validar(r, solo_extraccion=extraccion)
        nombre = pathlib.Path(r).name
        if estricto:
            # Los avisos son defectos de la ficha y --estricto los exige. Las
            # notas señalan algo que mejorar respecto de un criterio más nuevo
            # que la ficha: invalidar por eso una ficha correcta escrita antes
            # sería castigar el historial, no la calidad.
            p, avisos = p + avisos, []
        if p:
            fallos += 1
            print(f"✗ {nombre}")
            for x in p:
                print(f"    {x}")
        else:
            extra = []
            if avisos:
                extra.append(f"{len(avisos)} aviso{'s' if len(avisos) != 1 else ''}")
            if notas:
                extra.append(f"{len(notas)} nota{'s' if len(notas) != 1 else ''}")
            print(f"✓ {nombre}" + (f"  ({', '.join(extra)})" if extra else ""))
        if avisos and verbose:
            for x in avisos:
                print(f"    aviso  {x}")
        if notas and verbose:
            for x in notas:
                print(f"    nota   {x}")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
