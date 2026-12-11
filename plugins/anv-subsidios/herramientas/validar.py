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
from comun import en_area_de_lectura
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


def documento_de(prefijo: str) -> str | None:
    """La clave del diccionario para un prefijo de `entradas`, o None.

    Devuelve None para los prefijos que NO son documentos: `paquete` y los de
    `estructura` (`archivo`, `documento`, `historico`), que apuntan a la ficha
    misma y no al diccionario. `gapev` y `sigb` SÍ son documentos: los carga un
    script en vez de un lector, pero están declarados como cualquier otro.
    """
    if prefijo in DOCUMENTOS:
        return prefijo
    return ALIAS.get(prefijo)


def resolver_entrada(entrada: str) -> tuple[str | None, str, str]:
    """`acta.socios` -> ('documento', 'acta_asamblea', 'socios').

    El primer elemento dice contra que se resuelve:
      documento   -> DOCUMENTOS[clave].campos[campo]
      paquete     -> el bloque `paquete` del diccionario
      externo     -> DOCUMENTOS[gapev|sigb].campos[campo]: un documento que
                     carga un script (`lee: script`) y no un lector, asi que
                     `cobertura-datos.py` no lo cuenta como hueco de extraccion
      estructura  -> la propia ficha (archivo/documento/historico)
      previo      -> DOCUMENTOS[clave].campos[campo] de un documento que el
                     analista resuelve al armar el paquete, fuera de la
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
    suma = sum(int(d) * p for d, p in zip(siete, _PESOS_CI, strict=False))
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


def regimen_de(ficha):
    """El régimen de la cooperativa: `usuarios`, `propietarios` o None si no se sabe.

    Vale el de `identificacion`, que es el que confirma la analista. Si falta,
    se toma el que declara el F20 del propio cabezal, cuando todos sus
    formularios dicen lo mismo.
    """
    regimen = (ficha.get("identificacion") or {}).get("regimen")
    if regimen:
        return regimen
    versiones = ((ficha.get("documentos") or {}).get("f20") or {}).get("versiones") or []
    if not versiones:
        return None
    filas = ((versiones[-1].get("datos") or {}).get("datos_institucionales") or {}).get("valor") or []
    if isinstance(filas, dict):
        filas = [filas]
    declarados = {f.get("regimen") for f in filas if isinstance(f, dict) and f.get("regimen")}
    declarados &= {"usuarios", "propietarios"}
    return declarados.pop() if len(declarados) == 1 else None


def aplica_a_la_ficha(cat, ficha):
    """Si el `aplica_a` del control alcanza a esta unidad.

    Esta a nivel de modulo y no adentro de `cobertura()` porque es la regla que
    decide `no_aplica`, y la necesita tambien `preevaluar.py`: el Cuadro de
    Division es solo de usuarios y la planilla solo de propietarios de primera
    vez, asi que en una cooperativa de propietarios C16-C19 no se evaluan, no se
    incumplen. Tenerla escrita dos veces es tenerla distinta.
    """
    # Un control retirado no le aplica a nadie: quedó en el catálogo sólo porque
    # las fichas viejas lo traen.
    if cat.get("estado") == "retirado":
        return False
    a = cat.get("aplica_a")
    if a in (None, "todas", "todos"):
        return True
    ident = ficha.get("identificacion") or {}
    regimen = regimen_de(ficha)
    # Sin régimen no se descarta nada. Un `no_aplica` es una conclusión, y
    # «no sé de qué régimen es» no la sostiene: en un paquete de usuarios el
    # régimen se escribió después de preevaluar y C16-C19 —todo el Cuadro de
    # División— quedaron como «no aplica» sin que nadie los mirara.
    if regimen is None:
        return True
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
    entra en ningun chequeo: ni se exige ni se objeta. En P4 el hallazgo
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
        for cid in sorted(doc.get("controles") or {}):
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
    nadie se entera. `acta.fecha.dias_hasta_solicitud` de P12 decia 3 y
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
    del 51% y bajando: P14 tiene 100% y P12, el mas nuevo, 2,9%.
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


# Las clases de `recibos.partidas` que restan. Son las `legal_*` y las de
# descuento que no son legales; el resto del vocabulario suma, salvo `no_se`.
# Un test comprueba que esto y el `valores` del diccionario digan lo mismo.
CLASES_DESCUENTO_NO_LEGAL = frozenset({
    "prestamo", "cuota_sindical", "adelanto", "embargo", "pension_alimenticia",
    "falta", "otro_descuento"})
TOLERANCIA_PARTIDAS = 1.0     # pesos: los recibos redondean al peso


def clase_es_legal(clase: str) -> bool:
    """¿Es un descuento legal, de los únicos que el calculador resta?"""
    return clase.startswith("legal_")


def clase_de_descuento(clase: str) -> bool:
    """¿Esta clase de partida resta del líquido?"""
    return clase_es_legal(clase) or clase in CLASES_DESCUENTO_NO_LEGAL


def _datos_de(ficha: dict, tipo: str, campo: str):
    """(versión, filas) de cada versión de `documentos.<tipo>.<campo>`."""
    for v in ((ficha.get("documentos") or {}).get(tipo) or {}).get("versiones", []):
        valor = ((v.get("datos") or {}).get(campo) or {}).get("valor")
        filas = valor if isinstance(valor, list) else []
        yield v.get("v"), [f for f in filas if isinstance(f, dict)]


def partidas_que_no_cierran(ficha: dict) -> list[str]:
    """Notas sobre `recibos.partidas`: lo que no cierra contra el recibo.

    Es una señal para la analista y para medir la lectura, no un defecto de
    la ficha: por eso son notas y `--estricto` no las promueve. Por recibo
    —(ci, mes, empleador)—: la suma de los haberes contra `nominal`, la de los
    descuentos contra `descuentos`, y haberes − descuentos contra `liquido`.
    También avisa de una partida cuya clase y columna se contradicen, de las
    que quedaron en `no_se` y de las que no tienen fila en `nominal`.
    """
    notas: list[str] = []
    for v, filas in _datos_de(ficha, "recibos", "partidas"):
        if not filas:
            continue
        nominales: dict[tuple, dict] = {}
        for _, ns in _datos_de(ficha, "recibos", "nominal"):
            for n in ns:
                k = (n.get("ci"), n.get("mes"), n.get("empleador"))
                acc = nominales.setdefault(k, {})
                for col in ("nominal", "descuentos", "liquido"):
                    if isinstance(n.get(col), (int, float)):
                        acc[col] = acc.get(col, 0) + n[col]
        recibos: dict[tuple, dict] = {}
        for p in filas:
            k = (p.get("ci"), p.get("mes"), p.get("empleador"))
            r = recibos.setdefault(k, {"haber": 0.0, "descuento": 0.0, "no_se": 0})
            clase, col, imp = p.get("clase"), p.get("columna"), p.get("importe")
            if clase == "no_se":
                r["no_se"] += 1
            elif clase and col and (clase_de_descuento(clase) != (col == "descuento")):
                notas.append(
                    f"partidas  {k[0]} {k[1]} v{v}: «{p.get('concepto')}» es "
                    f"`{clase}` pero está en la columna `{col}`: una de las dos está mal")
            if isinstance(imp, (int, float)) and col in ("haber", "descuento"):
                r[col] += imp
        for k, r in recibos.items():
            donde = f"partidas  {k[0]} {k[1]} v{v}"
            if r["no_se"]:
                notas.append(f"{donde}: {r['no_se']} partida(s) en `no_se`: la analista "
                             f"las clasifica")
            esperado = nominales.get(k)
            if esperado is None:
                notas.append(f"{donde}: hay partidas y no hay fila en `nominal` con el "
                             f"mismo ci, mes y empleador: no se puede cerrar")
                continue
            h, d = r["haber"], r["descuento"]
            for que, suma, total in (
                    ("haberes contra nominal", h, esperado.get("nominal")),
                    ("descuentos contra el total de descuentos", d, esperado.get("descuentos")),
                    ("haberes − descuentos contra líquido", h - d, esperado.get("liquido"))):
                if total is not None and abs(suma - total) > TOLERANCIA_PARTIDAS:
                    notas.append(f"{donde}: no cierra {que}: las partidas suman "
                                 f"{suma:.2f} y el recibo dice {total:.2f} "
                                 f"(diferencia {suma - total:+.2f})")
    return notas


def declarado(campo: str, campos: dict) -> bool:
    """¿`campo` esta declarado en `campos`?

    Hay claves que llevan punto a proposito porque espejan una ruta
    —`historico.documento.version_previa`—, asi que no alcanza con partir por el
    primer punto: primero se prueba el nombre entero y despues la raiz.
    """
    return campo in campos or campo.split(".")[0] in campos


def _campo_incoherente(donde: str, dueno: str, campo: str, campos: dict) -> list[str]:
    """Que `campo` —o `campo.columna`— este declarado en `campos` de `dueno`."""
    if not declarado(campo, campos):
        return [f"catálogo  {donde} nombra '{campo}', que no es un campo declarado "
                f"de {dueno}"]
    if "." not in campo or campo in campos:
        return []
    # La entrada baja a una COLUMNA: `f21.ingresos.nominal`. Se usa cuando el
    # control no necesita el campo entero sino una columna concreta —S08 compara
    # contra nominales, no contra liquidos; C10 cuenta los socios ACTIVOS de
    # GAPEV, no el total— y entonces `cobertura-datos.py` puede ver que el
    # documento esta pero esa columna no. Si la columna no existe hay que
    # decirlo: una entrada que no resuelve rompe el evaluador en silencio.
    raiz, _, col = campo.partition(".")
    cols = (campos.get(raiz) or {}).get("columnas") or {}
    if col and col not in cols:
        return [f"catálogo  {donde} nombra la columna '{col}', que no está "
                f"declarada en {dueno}.{raiz}. Declaradas: "
                f"{', '.join(sorted(cols)) or 'ninguna'}"]
    return []


def _entrada_incoherente(cid: str, entrada: str) -> list[str]:
    """Por que una entrada de `cid` no resuelve contra documentos.yml, si no lo hace.

    Las cinco clases de `resolver_entrada` se chequean todas. Hasta el
    09/12/2026 solo se miraban `documento` y `estructura`, asi que las entradas
    de GAPEV, SIGB y el correo pasaban sin que nadie preguntara si el campo
    existia: seis de ellas no existian (`sigb.historial_subsidios`,
    `correo.remitente`…) y el guardia decia que el catalogo estaba limpio.
    """
    clase, doc, campo = resolver_entrada(entrada)
    donde = f"{cid}: la entrada '{entrada}'"
    if clase is None:
        return [f"catálogo  {donde} no resuelve contra ningún documento, alias ni "
                f"bloque declarado"]
    if not campo:
        return []
    if clase == "paquete":
        return _campo_incoherente(donde, "paquete", campo, _DOCS.get("paquete") or {})
    if clase == "estructura":
        # Sin esto, una entrada puede apuntar a un campo inventado del bloque
        # `estructura` y nadie se entera: paso con S01 y S02, que durante un rato
        # apuntaron a cuatro campos que ningun archivo escribia.
        return _campo_incoherente(donde, f"estructura.{doc}", campo,
                                  ESTRUCTURA[doc].get("campos") or {})
    # documento, externo, previo: los tres son documentos del diccionario.
    if doc not in DOCUMENTOS:
        return [f"catálogo  {donde} apunta a '{doc}', que no es un documento "
                f"declarado en documentos.yml"]
    return _campo_incoherente(donde, doc, campo, DOCUMENTOS[doc].get("campos") or {})


def _control_incoherente(cid: str, cat: dict) -> list[str]:
    """`documento`, `campo` y `remedia_con` de un control, contra documentos.yml.

    `remedia_con` tiene que nombrar un documento que declare `subsana`: es el que
    llega para remediar la observacion de otro. S31 nombraba ahi a la Liquidacion
    Presuntiva, que es lo que el control EXIGE, no lo que subsana.
    """
    problemas = []
    doc = cat.get("documento")
    if doc not in DOCUMENTOS:
        problemas.append(f"catálogo  {cid}: `documento: {doc}` no está declarado en "
                         f"documentos.yml")
    elif cat.get("campo") and cat["campo"] not in (DOCUMENTOS[doc].get("campos") or {}):
        problemas.append(f"catálogo  {cid}: `campo: {cat['campo']}` no es un campo "
                         f"de {doc}")
    remedio = cat.get("remedia_con")
    if not remedio:
        return problemas
    if remedio not in DOCUMENTOS:
        problemas.append(f"catálogo  {cid}: `remedia_con: {remedio}` no está declarado "
                         f"en documentos.yml")
        return problemas
    subsana = DOCUMENTOS[remedio].get("subsana")
    if not subsana:
        problemas.append(f"catálogo  {cid}: `remedia_con: {remedio}` no declara "
                         f"`subsana`. ¿Es el documento que el control exige, en vez "
                         f"del que remedia la observación?")
    elif subsana not in DOCUMENTOS:
        problemas.append(f"catálogo  {cid}: `remedia_con: {remedio}` subsana "
                         f"'{subsana}', que no está declarado en documentos.yml")
    return problemas


def catalogo_coherente() -> list[str]:
    """Lo de controles.yml que no resuelve contra documentos.yml.

    Es un chequeo del CATALOGO, no de una ficha: corre siempre, aunque no se
    pase ningun archivo. Existe porque la etapa de evaluacion es un script que
    sigue `entradas` hasta un campo concreto, y una entrada que no resuelve la
    rompe en silencio. Antes de la tabla de alias habia 31; el objetivo es cero.

    Mira las `entradas` de todas las clases, el `documento` y el `campo` de cada
    control, y su `remedia_con`. Lo exige tambien `tests/test_catalogo.py`, sin
    lista de excepciones.

    Desde el 09/12/2026 mira tambien quien debe que y quien lo observa: el
    `requiere` y el `cede_a` de cada control, y el bloque `exigibilidad` de
    documentos.yml. Que cada señal y cada documento resuelvan contra el
    diccionario, que los `valores` esten en el vocabulario de su columna, que
    ningun `lo_observa` requiera lo que observa —no lo veria faltar—, que no haya
    ciclos, y que ninguna celda `a_validar` quede sin la nota que dice que
    preguntar. Todavia ningun script decide con esto: por eso el guardia, para
    que el dia que alguno lo haga la tabla ya este sana.
    """
    problemas = []
    for cid, cat in sorted(CATALOGO.items()):
        for e in (cat.get("entradas") or []):
            problemas += _entrada_incoherente(cid, str(e))
        problemas += _control_incoherente(cid, cat)

    def mal(donde: str, texto: str) -> str:
        return f"catálogo  {donde}: {texto}"

    def con_paginas(doc) -> bool:
        # Un documento `sin_paginas` —el correo, el cuadro `bps`— nunca llega en
        # el paquete: requerirlo o exigirlo deja algo sin resolver para siempre.
        return doc in DOCUMENTOS and not DOCUMENTOS[doc].get("sin_paginas")

    def ciclo(grafo: dict) -> list | None:
        """Un ciclo de `grafo` ({nodo: {nodos}}), o None."""
        hechos, en_curso = set(), []

        def visitar(nodo):
            en_curso.append(nodo)
            for otro in sorted(grafo.get(nodo, ())):
                if otro in en_curso:
                    return en_curso[en_curso.index(otro):] + [otro]
                if otro not in hechos and (hallado := visitar(otro)):
                    return hallado
            hechos.add(en_curso.pop())
            return None

        for nodo in sorted(grafo):
            if nodo not in hechos and (hallado := visitar(nodo)):
                return hallado
        return None

    # --- requiere y cede_a, control por control ----------------------------
    cede = {}
    for cid, cat in sorted(CATALOGO.items()):
        req = cat.get("requiere")
        if not isinstance(req, list):
            problemas.append(mal(cid, "no declara `requiere`: es una lista, `[]` si no le "
                                      "falta nada para evaluarse"))
        else:
            problemas += [mal(cid, f"`requiere` nombra '{d}', que no es un documento con "
                                   f"páginas de documentos.yml") for d in req if not con_paginas(d)]
        for c in cat.get("cede_a") or []:
            dueno = c.get("control") if isinstance(c, dict) else None
            if dueno not in CATALOGO or dueno == cid:
                problemas.append(mal(cid, f"`cede_a` nombra '{dueno}', que no es otro control "
                                          f"del catálogo"))
                continue
            if not str(c.get("falta") or "").strip():
                problemas.append(mal(cid, f"`cede_a: {dueno}` no dice qué falta le cede"))
            cede.setdefault(cid, set()).add(dueno)
    if hallado := ciclo(cede):
        problemas.append(mal("cede_a", f"hay un ciclo, {' -> '.join(hallado)}: ninguno de "
                                       f"esos controles quedaría como dueño de la falta"))

    # --- el bloque `exigibilidad` de documentos.yml ------------------------
    exig = _DOCS.get("exigibilidad")
    if not isinstance(exig, dict):
        return problemas + [mal("documentos.yml", "no declara el bloque `exigibilidad`")]
    ventanas = exig.get("ventanas") or {}
    situaciones = exig.get("situaciones") or {}

    def columna(campo: str) -> dict | None:
        """La declaración de la columna —o del campo escalar— que nombra `campo`."""
        clase, doc, resto = resolver_entrada(campo)
        if clase in (None, "paquete", "estructura") or doc not in DOCUMENTOS:
            return None
        raiz, _, col = resto.partition(".")
        decl = (DOCUMENTOS[doc].get("campos") or {}).get(raiz) or {}
        if col:
            return (decl.get("columnas") or {}).get(col)
        return decl if decl.get("forma") == "escalar" else None

    def valores_ok(donde: str, campo: str, valores) -> list[str]:
        """Que `valores` estén en el vocabulario de la columna, o sean de su tipo."""
        spec = columna(campo)
        if spec is None:
            return [mal(donde, f"'{campo}' no baja a una columna, y los valores necesitan una")]
        if not isinstance(valores, list) or not valores:
            return [mal(donde, f"los valores de '{campo}' van en una lista no vacía")]
        canon, tipo = spec.get("valores"), spec.get("tipo", "texto")
        malos = [v for v in valores if (v not in canon if canon else not TIPOS[tipo](v))]
        return [mal(donde, f"'{campo}' no admite {v!r}: " + (f"el vocabulario es {', '.join(map(str, canon))}"
                                                            if canon else f"es de tipo {tipo}"))
                for v in malos]

    def sin_nota(donde: str, fila: dict) -> list[str]:
        if fila.get("estado") not in (None, "validado", "a_validar"):
            return [mal(donde, f"`estado: {fila['estado']}` no es validado ni a_validar")]
        dudosa = fila.get("estado") == "a_validar" or "a_validar" in fila.values()
        if dudosa and not str(fila.get("nota") or "").strip():
            return [mal(donde, "está a_validar y no tiene la `nota` que dice qué preguntar")]
        return []

    def claves(donde: str, fila: dict, permitidas: set) -> list[str]:
        return [mal(donde, f"clave desconocida `{k}`") for k in fila if k not in permitidas]

    def segun(donde: str, ids) -> list[str]:
        return [mal(donde, f"`segun` nombra '{i}', que no es un control") for i in ids or []
                if i not in CATALOGO]

    def senal(donde: str, s) -> list[str]:
        if not isinstance(s, dict) or not s.get("campo"):
            return [mal(donde, "una señal sin `campo`")]
        out = (claves(donde, s, {"campo", "valores", "condicion", "ventana", "estado", "nota"})
               + sin_nota(donde, s))
        resuelve = _entrada_incoherente(donde, str(s["campo"]))
        out += resuelve
        if "valores" not in s and not s.get("condicion"):
            out.append(mal(donde, f"la señal sobre '{s['campo']}' no dice qué la dispara "
                                  f"(`valores` o `condicion`)"))
        if "valores" in s and not resuelve:
            out += valores_ok(donde, str(s["campo"]), s["valores"])
        if s.get("ventana") and s["ventana"] not in ventanas:
            out.append(mal(donde, f"`ventana: {s['ventana']}` no está en `exigibilidad.ventanas`"))
        return out

    exige_claves = {"documento", "uno_de", "cantidad", "consecutivos", "ventana", "tipo_comprobante",
                    "servicio", "por", "lo_observa", "presentado_si", "no_lo_sustituye", "salvo",
                    "se_subsana_con", "segun", "estado", "nota"}
    # Qué vocabulario restringe cada clave, y de qué documento es.
    restringe = {"tipo_comprobante": ("recibos", "recibos.comprobante.tipo"),
                 "servicio": ("servicios", "servicios.facturas.servicio")}

    def exigencia(donde: str, e, hogar: bool) -> list[str]:
        if not isinstance(e, dict):
            return [mal(donde, "una exigencia tiene que ser un mapa")]
        out = claves(donde, e, exige_claves) + sin_nota(donde, e) + segun(donde, e.get("segun"))
        docs = [e["documento"]] if "documento" in e else list(e.get("uno_de") or [])
        if ("documento" in e) == ("uno_de" in e) or not docs:
            out.append(mal(donde, "va `documento` o `uno_de`, uno de los dos"))
        out += [mal(donde, f"'{d}' no es un documento con páginas de documentos.yml")
                for d in docs if not con_paginas(d)]
        out += [mal(donde, f"`se_subsana_con` nombra '{d}', que no es un documento con páginas "
                           f"de documentos.yml") for d in e.get("se_subsana_con") or []
                if not con_paginas(d)]
        cant = e.get("cantidad")
        if cant not in (None, "a_validar") and not (type(cant) is int and cant > 0):
            out.append(mal(donde, f"`cantidad: {cant!r}` no es un entero positivo"))
        if "consecutivos" in e and not isinstance(e["consecutivos"], bool):
            out.append(mal(donde, "`consecutivos` es true o false"))
        if e.get("ventana") and e["ventana"] not in ventanas:
            out.append(mal(donde, f"`ventana: {e['ventana']}` no está en `exigibilidad.ventanas`"))
        if hogar and e.get("por") not in ("ficha", "integrante"):
            out.append(mal(donde, "en `hogar`, `por` es ficha o integrante"))
        if not hogar and "por" in e:
            out.append(mal(donde, "`por` es sólo de `hogar`: una situación ya dice su `unidad`"))
        for clave, (doc, campo) in restringe.items():
            if clave in e:
                if docs != [doc]:
                    out.append(mal(donde, f"`{clave}` es sólo para `{doc}`"))
                vals = e[clave] if isinstance(e[clave], list) else [e[clave]]
                out += valores_ok(f"{donde} `{clave}`", campo, vals)
        dueno = e.get("lo_observa")
        if dueno is None:
            out.append(mal(donde, "no dice quién observa que falte (`lo_observa`, o `a_validar`)"))
        elif dueno != "a_validar" and dueno not in CATALOGO:
            out.append(mal(donde, f"`lo_observa: {dueno}` no es un control"))
        elif dueno != "a_validar":
            requiere = CATALOGO[dueno].get("requiere") or []
            out += [mal(donde, f"`lo_observa: {dueno}`, y {dueno} requiere '{d}': nunca lo "
                               f"vería faltar") for d in docs if d in requiere]
        for clave in ("presentado_si", "no_lo_sustituye", "salvo"):
            for i, s in enumerate(e.get(clave) or []):
                out += senal(f"{donde}.{clave}[{i}]", s)
        return out

    problemas += claves("exigibilidad", exig, {"ventanas", "hogar", "situaciones"})
    for vid, v in ventanas.items():
        v = v or {}
        if not v.get("descripcion"):
            problemas.append(mal(f"exigibilidad.ventanas.{vid}", "no tiene `descripcion`"))
        problemas += segun(f"exigibilidad.ventanas.{vid}", v.get("segun"))
    if not exig.get("hogar"):
        problemas.append(mal("exigibilidad", "no declara lo que se le exige al `hogar`"))
    for i, e in enumerate(exig.get("hogar") or []):
        problemas += exigencia(f"exigibilidad.hogar[{i}]", e, hogar=True)
    situacion_claves = {"nombre", "unidad", "estado", "segun", "se_reconoce_por", "dentro_de",
                        "salvo_si", "exige", "deja_de_pedirse", "nota"}
    dentro = {}
    for sid, s in situaciones.items():
        donde = f"exigibilidad.{sid}"
        if not isinstance(s, dict):
            problemas.append(mal(donde, "una situación tiene que ser un mapa"))
            continue
        problemas += claves(donde, s, situacion_claves) + sin_nota(donde, s)
        if not s.get("nombre"):
            problemas.append(mal(donde, "no tiene `nombre`"))
        if s.get("unidad") not in ("integrante", "renglon_f21"):
            problemas.append(mal(donde, "`unidad` es integrante o renglon_f21"))
        if not s.get("segun"):
            problemas.append(mal(donde, "no dice en qué controles está escrita (`segun`)"))
        problemas += segun(donde, s.get("segun"))
        if not s.get("se_reconoce_por"):
            problemas.append(mal(donde, "no dice cómo se reconoce (`se_reconoce_por`)"))
        for i, x in enumerate(s.get("se_reconoce_por") or []):
            problemas += senal(f"{donde}.se_reconoce_por[{i}]", x)
        if not s.get("exige"):
            problemas.append(mal(donde, "no dice qué exige"))
        for i, x in enumerate(s.get("exige") or []):
            problemas += exigencia(f"{donde}.exige[{i}]", x, hogar=False)
        deja = s.get("deja_de_pedirse")
        if deja not in (None, "a_validar"):
            problemas += [mal(donde, f"`deja_de_pedirse` nombra '{d}', que no es un documento con "
                                     f"páginas") for d in (deja if isinstance(deja, list) else [deja])
                          if not con_paginas(d)]
        for clave in ("dentro_de", "salvo_si"):
            otras = s.get(clave)
            for otra in [otras] if isinstance(otras, str) else otras or []:
                if otra not in situaciones or otra == sid:
                    problemas.append(mal(donde, f"`{clave}` nombra '{otra}', que no es otra "
                                                f"situación"))
                elif clave == "dentro_de":
                    dentro.setdefault(sid, set()).add(otra)
    if hallado := ciclo(dentro):
        problemas.append(mal("exigibilidad", f"`dentro_de` tiene un ciclo, {' -> '.join(hallado)}"))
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
        # `ambos` (GAPEV) vale en los dos niveles. Es el primer documento con
        # ese nivel, y este chequeo nunca habia tenido que contemplarlo.
        if (decl.get("nivel") and a.get("nivel") and decl["nivel"] != "ambos"
                and decl["nivel"] != a["nivel"]):
            problemas.append(f"manifiesto  {ruta}: dice nivel '{a['nivel']}' pero "
                             f"'{tipo}' es de nivel '{decl['nivel']}'")
        if a.get("nivel") == "cooperativa" and a.get("socio") is not None:
            problemas.append(f"manifiesto  {ruta}: es de cooperativa y trae socio")
        if a.get("nivel") == "socio" and a.get("socio") is None:
            problemas.append(f"manifiesto  {ruta}: es de socio y no dice cuál")
        # Que modelo leyo el archivo o coincide con la tabla, o se explica. Ya
        # no es una prediccion que se puede contradecir: el `modelo` del
        # manifiesto derivado es QUIEN LEYO DE HECHO. Asi que lo que se audita
        # es lo unico que importa para la plata y para la calidad: un archivo
        # que la tabla manda al modelo caro y que leyo uno barato, sin decir por
        # que. El caso al revés —la tabla dice barato y lo leyo el caro— no es
        # un problema de lectura sino de costo, y lo reporta el derivador con el
        # reparto, que es donde se ve si vale la pena.
        esperado = modelo_de(tipo)
        orden = {"haiku": 0, "sonnet": 1, "opus": 2}
        usado = a.get("modelo")
        if (usado and usado != esperado
                and orden.get(usado, 1) < orden.get(esperado, 1)
                and not a.get("excepcion")):
            avisos.append(f"manifiesto  {ruta}: lo leyó {usado} y la tabla lo manda a "
                          f"{esperado}, sin decir por qué (falta `excepcion`). Si vino "
                          f"impreso, eso es la excepción y hay que escribirla: es el "
                          f"único insumo para calibrar la tabla")
        # La excepcion tiene que ser coherente con lo que el propio agente dijo
        # del archivo. Paso en P8: un F21 con `naturaleza: manuscrito` y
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


# ---------------------------------------------------------------- el disco
# Lo que sigue mira el disco en vez de creerle a un agente. Vivia en
# `fusionar-manifiesto.py`, que era quien chequeaba la cobertura al fundir los
# trozos del clasificador; desde que clasificar y extraer son un solo acto, el
# chequeo se hace ANTES —cuando el lector valida su fragmento, con las paginas
# todavia en contexto— asi que las funciones suben aca, donde las ve todo el
# mundo: `validar.py` ya lo importan como modulo `estado-paquete.py`,
# `cobertura-datos.py` y los fusionadores.

RUIDO = ("Thumbs.db",)

# Lo que se puede legitimamente leer. El `.xlsx` no es un descuido: el Cuadro de
# Division de Cuotas TIENE que ser un xlsx de verdad —C16 observa si llega como
# PDF o escaneo— asi que es un documento, no ruido. Medido: el corpus tiene tres
# Cuadros en .xlsx, y con el filtro viejo —solo .jpg— el primer paquete de
# usuarios habria dicho que su Cuadro «no existe».
CLASIFICABLE = (".jpg", ".xlsx")


def es_original_con_renders(p: pathlib.Path):
    """Un PDF cuyas paginas ya estan renderizadas al lado: es el origen, no un
    documento.

    Vale aunque no viva en `PDFsORI/`: P4 lo deja suelto en `DOCS/` y un
    clasificador lo tomo por un Acta mas. Leerlo hace que el mismo documento se
    lea —y ahora, con el merge, se EXTRAIGA— dos veces: una por el PDF y otra
    por sus renders, y las dos copias caen en el mismo tipo.
    """
    if p.suffix.lower() != ".pdf":
        return False
    return any(p.parent.glob(p.stem + "-[0-9][0-9][0-9][0-9].jpg"))


RE_RENDER = re.compile(r"^(.*)-\d{4}$")


def renders_de_scripts(raiz: pathlib.Path):
    """(carpeta, stem) de los PDF que lee un script, segun `paquete.json`.

    `lee: script` evita que esos PDF se rendericen, pero los renders que
    quedaron de antes siguen en disco. Sin esto el guardia exigia que un lector
    los nombrara: en P11 eran 13 paginas del padron, y un lector las
    nombro como un `gapev` vacio que despues bloqueo la carga del padron.
    """
    try:
        inv = (json.loads((raiz / "db" / "paquete.json").read_text(encoding="utf-8"))
               .get("inventario") or {})
    except (OSError, ValueError):
        return set()
    out = set()
    for x in inv.get("lee_script") or []:
        r = pathlib.PurePosixPath(x.get("ruta") or "")
        out.add((r.parent.as_posix(), r.stem))
        if r.parent.name == "PDFsORI":
            out.add((r.parent.parent.as_posix(), r.stem))
    return out


def renders_del_paquete(raiz: pathlib.Path):
    """Lo que de verdad hay en disco para leer, relativo a la raiz."""
    raiz = pathlib.Path(raiz)
    de_scripts = renders_de_scripts(raiz)
    out = set()
    for p in raiz.rglob("*"):
        if p.is_dir() or p.suffix.lower() not in CLASIFICABLE:
            continue
        rel = p.relative_to(raiz).as_posix()
        if not en_area_de_lectura(rel) or "/PDFsORI/" in rel or p.name in RUIDO:
            continue
        # `<pagina>-limpio.jpg` es la MISMA pagina renderizada sin anotaciones,
        # para que el lector compare y vea que se dibujo encima. No es una
        # pagina mas: contarla la dejaria eternamente «sin leer».
        if p.stem.endswith("-limpio"):
            continue
        m = RE_RENDER.match(p.stem)
        if m and (pathlib.PurePosixPath(rel).parent.as_posix(), m.group(1)) in de_scripts:
            continue
        # Y el archivo mismo, cuando no es un PDF: la planilla de SIGB es un
        # `.xlsx` que lee `parsear-sigb.py`, no una página para el lector.
        if (pathlib.PurePosixPath(rel).parent.as_posix(), p.stem) in de_scripts:
            continue
        out.add(rel)
    return out


def originales_del_paquete(raiz: pathlib.Path):
    """Los PDF que son origen de renders, relativos a la raiz."""
    out = set()
    for p in pathlib.Path(raiz).rglob("*.pdf"):
        rel = p.relative_to(raiz).as_posix()
        if not en_area_de_lectura(rel) or not es_original_con_renders(p):
            continue
        out.add(rel)
    return out


def unidad_de_ruta(rel: str):
    """A que unidad pertenece una pagina, POR CARPETA.

    Ojo con para que sirve: esto NO es el nivel del documento —un Acta de
    Asamblea dentro de `12/Obs/` es de cooperativa aunque viva en la carpeta del
    socio 12— y se usa SOLO para cobertura, o sea para contar que ninguna pagina
    del disco quede sin leer. Para decidir el nivel hay que haber leido la
    pagina, y eso no lo puede hacer un script.

    Se puede usar para eso porque esta medido: de los 1.866 archivos de los
    manifiestos del corpus, 0 tienen la carpeta discrepando de la unidad que se
    les asigno. Y sirve en los tres layouts, porque hasta el preclasificado
    —P3, con su `Socio N - Nombre - Vivienda M/` adentro— tiene el numero
    de socio en la carpeta de primer nivel.
    """
    cab = (rel or "").split("/")[0]
    return f"socio-{int(cab)}" if re.fullmatch(r"\d{1,3}", cab) else "cooperativa"


def docs_sin_paginas():
    """Las claves que el diccionario declara SIN papel en la carpeta.

    `bps` es un cuadro de control —que mayor de 18 presento que respaldo— y el
    papel vive en `bps_hln`, `bps_negativo` o `bps_consulta_actividad`; un recibo
    de pago del BPS es un ingreso y va en `recibos`. Fallo en 7 unidades, y con
    el merge el dano es mayor: el lector ya no solo rutea a `bps`, EXTRAE ahi, y
    entonces `cobertura-datos.py` lo cuenta como documento presentado y dice que
    la extraccion alcanza — con la Liquidacion Presuntiva perdida.
    """
    return {k for k, v in (DOCUMENTOS or {}).items() if v.get("sin_paginas")}


# Los fragmentos de las corridas anteriores, cuando el nombre del archivo era el
# modelo y no la etapa. Se reconocen para que un paquete ya extraido no aparezca
# como pendiente: `estado-paquete.py` es el unico lugar que decide que falta, y
# no puede pedir trabajo que ya esta hecho.
ETAPAS_VIEJAS = ("sonnet.json", "opus.json", "haiku.json")


def diferidos_de(fragmento):
    """Los documentos que un fragmento de lectura reconocio y NO leyo."""
    return [d for d in (fragmento.get("diferidos") or []) if isinstance(d, dict)]


def _leer(f: pathlib.Path):
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def grupos_de(raiz):
    """Las tandas de lectura de un paquete, derivadas del DISCO.

    Antes salian del manifiesto, con una tanda por (unidad x modelo), porque el
    ruteo era una precondicion: habia que saber que documento era cada pagina
    para elegirle el modelo. Eso costaba una pasada de vision entera que el
    extractor despues repetia, y producia un reparto medido en 91,7% sonnet y
    6,6% opus — casi constante.

    Ahora hay una tanda de `lectura` por unidad, y una de `diferidos` SOLO si la
    lectura dejo algo diferido. Las dos cosas salen del disco: las unidades del
    inventario y las paginas de la carpeta. Lo que hace derivable «falta la
    pasada opus de la unidad N» es que el fragmento de lectura declara
    `diferidos` siempre, vacio incluido: si esta vacio no se genera grupo, asi
    que una unidad sin manuscritos no espera a nadie. Con el ruteo predicho eso
    no se podia expresar — el grupo `<unidad>/opus` existia o no segun lo que un
    clasificador hubiera adivinado.
    """
    raiz = pathlib.Path(raiz)
    db = raiz / "db"
    inv = _leer(db / "paquete.json").get("inventario") or {}

    paginas = {}
    for r in renders_del_paquete(raiz):
        paginas[unidad_de_ruta(r)] = paginas.get(unidad_de_ruta(r), 0) + 1

    unidades = ["cooperativa"] + [f"socio-{n}" for n in (inv.get("socios") or [])]
    # Una unidad con paginas en disco que el inventario no nombra va igual: el
    # inventario puede estar desfasado, y una pagina que nadie lee es el peor
    # modo de falla del pipeline.
    unidades += sorted(u for u in paginas if u not in unidades)

    out = []
    for u in unidades:
        carpeta = db / "extraido" / u
        lectura = carpeta / "lectura.json"
        hecho = lectura.exists() or any((carpeta / v).exists() for v in ETAPAS_VIEJAS)
        out.append({"unidad": u, "etapa": "lectura",
                    "modelo": MODELOS.get("por_defecto", "sonnet"),
                    "documentos": [], "archivos": paginas.get(u, 0),
                    "hecho": hecho})
        dif = diferidos_de(_leer(lectura)) if lectura.exists() else []
        if dif:
            out.append({"unidad": u, "etapa": "diferidos", "modelo": "opus",
                        "documentos": sorted({d.get("documento") for d in dif
                                              if d.get("documento")}),
                        "archivos": sum(len(d.get("archivos") or []) for d in dif),
                        "hecho": (carpeta / "diferidos.json").exists()})
    return sorted(out, key=lambda x: (x["unidad"] != "cooperativa", x["unidad"],
                                      x["etapa"] != "lectura"))


def validar_gapev(doc):
    """`db/gapev.json` tampoco es una ficha: es lo que un script sacó del padrón.

    Y es un artefacto **de la convención vieja**: desde el refactor de GAPEV el
    parseado no queda en disco —va a un `tempfile.mkdtemp()` y de ahí a
    `documentos.gapev` de cada ficha—. Quedan cuatro en el corpus, de cuando se
    escribía, y `validar.py db/*.json` los sigue encontrando. Por eso esto existe:
    no para gobernar un formato vivo, sino para que un residuo no grite.

    Sin esto caía en el validador de fichas y daba 12-13 errores de esquema
    FALSOS por paquete —`schema_version` requerido, `(raiz).cabezal no declarada`,
    «esta en la version 1.0 y la vigente es 1.2»— en P6, P7,
    P10 y P13. `validar.py db/*.json` es como esta documentado el
    comando, asi que el ruido lo veia cualquiera.

    **No se le exige un esquema a proposito.** Los cuatro del corpus tienen
    cuatro formas distintas —las claves opcionales `fuente`, `correccion_manual`,
    `identificacion` y `actualizado` aparecen y desaparecen— porque los escribio
    el parser en versiones distintas, y el parser se acaba de reescribir. Fijar
    un esquema ahora congelaria una forma que todavia se esta acomodando. Se
    chequea lo invariante: las tres claves que los cuatro traen.
    """
    problemas, avisos, notas = [], [], []
    for clave, tipo, como in (("cabezal", dict, "un objeto"),
                              ("padron", dict, "un objeto"),
                              ("problemas", list, "una lista")):
        if clave not in doc:
            problemas.append(f"gapev  falta `{clave}`")
        elif not isinstance(doc[clave], tipo):
            problemas.append(f"gapev  `{clave}` tiene que ser {como}, no "
                             f"{type(doc[clave]).__name__}")
    if isinstance(doc.get("padron"), dict) and not doc["padron"]:
        avisos.append("gapev  el padrón vino vacío: ocho controles —C03, C04, C05, "
                      "C10, C18, S05, S09, S10— se resuelven contra él")
    for p in (doc.get("problemas") or [])[:6]:
        avisos.append(f"gapev  el parser avisó: {str(p)[:160]}")
    notas.append("gapev  no tiene esquema: se chequean `cabezal`, `padron` y "
                 "`problemas`, y nada más")
    return problemas, avisos, notas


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


# Lo que un fragmento de lectura puede traer. Es la lista blanca que
# `validar()` aplica y que `fusionar-extraido.py` tiene que fundir: las dos
# tienen que decir lo mismo, porque lo que una deja pasar y la otra no, se
# pierde entre la validacion y la ficha.
CLAVES_FRAGMENTO = ("documentos", "archivos_sin_ubicar", "diferidos",
                    "sin_clasificar", "avisos", "modelo_usado")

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


def paginas_sin_cuenta(raiz):
    """{unidad: [(ruta, documento|None)]} — paginas en DISCO que nadie contabilizo.

    Vivia duplicada en `estado-paquete.py` y en `cobertura-datos.py`, con la
    misma logica escrita dos veces; esta aca porque los dos importan este modulo
    y porque dos copias de un invariante terminan diciendo cosas distintas.

    Una pagina esta contabilizada si pasa cualquiera de estas cuatro cosas, y
    las cuatro son respuestas:
      - una ficha la reclama (la leyeron),
      - un fragmento la difirio (la reconocieron y la va a leer la pasada cara),
      - un fragmento la dejo en `sin_clasificar` (el catalogo no la declara),
      - el manifiesto la dejo en `sin_clasificar` (idem, en las corridas que
        tenian una etapa de clasificacion aparte).

    Lo que queda afuera de las cuatro es el peor modo de falla del pipeline: la
    pagina llego y la ficha dice que ese documento no existe. Paso de verdad y
    los tres guardias lo aprobaron — `--estricto` dio ✓, la compuerta de
    cobertura dijo «la extraccion alcanza» contando la Historia Laboral entre
    los documentos no presentados, y cuatro controles derivaron a la analista
    con el hallazgo «no hay bps_hln en la ficha». Las paginas estaban en disco.

    SOLO cuenta unidades que ya tienen ficha: una unidad sin ficha tiene todas
    sus paginas sin reclamar y eso no es una perdida, es trabajo que no se hizo
    —y eso ya lo dice el renglon `siguiente:`—. Sin esa distincion, un paquete a
    mitad de camino reporta 652 paginas «perdidas» y el aviso deja de significar
    nada.
    """
    raiz = pathlib.Path(raiz)
    db = raiz / "db"
    en_disco = renders_del_paquete(raiz)
    if not en_disco:
        return {}

    reclamadas, con_ficha = set(), set()
    for f in sorted(db.glob("*.json")):
        if f.name in ("paquete.json", "manifiesto.json"):
            continue
        doc = _leer(f)
        if not doc:
            continue
        con_ficha.add(f.stem)
        reclamadas |= rutas_reclamadas(doc)

    apartadas = set()
    ext = db / "extraido"
    if ext.is_dir():
        for f in sorted(ext.glob("*/*.json")):
            frag = _leer(f)
            if not frag:
                continue
            apartadas |= {x["ruta"] for x in (frag.get("sin_clasificar") or [])
                          if isinstance(x, dict) and x.get("ruta")}
            apartadas |= rutas_diferidas(frag)
    man = _leer(db / "manifiesto.json")
    apartadas |= {x["ruta"] for x in (man.get("sin_clasificar") or [])
                  if isinstance(x, dict) and x.get("ruta")}
    # De que documento es cada ruta, para el detalle. Sale del manifiesto si
    # esta; si no, la ruta sola alcanza para ir a mirarla.
    de_que = {a["ruta"]: a.get("documento") for a in (man.get("archivos") or [])
              if isinstance(a, dict) and a.get("ruta")}

    out = {}
    for ruta in sorted(en_disco - reclamadas - apartadas):
        unidad = unidad_de_ruta(ruta)
        if unidad in con_ficha:
            out.setdefault(unidad, []).append((ruta, de_que.get(ruta)))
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


def rutas_diferidas(fragmento):
    """Las rutas que un fragmento reconocio y difirio a la pasada cara."""
    out = set()
    for d in diferidos_de(fragmento):
        for a in (d.get("archivos") or []):
            if isinstance(a, dict) and a.get("ruta"):
                out.add(a["ruta"])
    return out


def paginas_sin_cubrir(fragmento, p_ruta):
    """Paginas que estan en DISCO, en la carpeta de esta unidad, y que el
    fragmento no nombra en ningun lado.

    El peor modo de falla del pipeline, y no es teorico: 29 paginas seguidas de
    un socio se clasificaron como `servicios`, el extractor leyo el grupo y no
    reclamo cuatro de ellas —dos Historias Laborales Nominadas—, y la ficha
    quedo diciendo que ese documento no habia llegado. `--estricto` la aprobo,
    `cobertura-datos.py` dijo que la extraccion alcanzaba, y cuatro controles
    derivaron a la analista con el hallazgo «no hay bps_hln en la ficha». Las
    paginas estaban en disco, con 0,95 de confianza.

    Compara contra el disco y no contra el manifiesto, por dos razones medidas:

    1. Contra el manifiesto el guardia se APAGA SOLO cuando no hay con que
       comparar, y la version anterior lo hacia en silencio (`if not asignadas:
       return []`, mas un filtro por modelo). Un guardia que se apaga callado es
       peor que ninguno. El disco no tiene estado de apagado: la carpeta existe
       o la unidad no existe.
    2. Una pagina que NADIE nombro no estaba en el manifiesto, asi que el
       guardia viejo no la veia — la veia recien el fusionador, despues de
       pagar todos los fragmentos. Contra el disco, un solo invariante tapa los
       dos agujeros.

    Es exacto, no heuristico: una pagina del disco esta nombrada o no esta.
    """
    # `<raiz>/db/extraido/<unidad>/<etapa>.json`
    if len(p_ruta.parents) < 4:
        return []
    raiz, unidad = p_ruta.parents[3], p_ruta.parent.name

    # Un fragmento cuyo nombre es un MODELO viene de la arquitectura de dos
    # pasadas, donde la cobertura era por (unidad x modelo): ese fragmento
    # legitimamente cubria una parte de la carpeta, asi que compararlo contra la
    # carpeta entera inventaria paginas faltantes. No se chequea, y `validar()`
    # lo dice en un aviso — no en silencio, que es el modo de falla que esta
    # funcion existe para no repetir.
    if p_ruta.name in ETAPAS_VIEJAS:
        return []

    # La pasada de diferidos cubre SOLO lo que le difirio la de lectura, no la
    # carpeta entera: pedirle el resto seria pedirle que lea lo que ya se leyo.
    if p_ruta.stem == "diferidos":
        lect = p_ruta.with_name("lectura.json")
        if not lect.exists():
            return ["perdidas  hay un fragmento de diferidos y no hay `lectura.json` "
                    "al lado: la lista de diferidos sale de la pasada de lectura, "
                    "asi que no se puede saber que te tocaba."]
        pedidas = rutas_diferidas(_leer(lect))
        faltan = sorted(pedidas - rutas_reclamadas(fragmento))
        if not faltan:
            return []
        return [f"perdidas  la pasada de lectura te difirió {len(faltan)} archivo(s) "
                f"que este fragmento no reclama: {', '.join(faltan[:4])}"
                + (f" y {len(faltan) - 4} mas" if len(faltan) > 4 else "")
                + ". Si alguno no era para vos, decilo en `archivos_sin_ubicar`; "
                  "si lo dejas afuera, la ficha va a decir que no llego."]

    en_disco = {r for r in renders_del_paquete(raiz) if unidad_de_ruta(r) == unidad}
    if not en_disco:
        return []
    cubiertas = (rutas_reclamadas(fragmento) | rutas_diferidas(fragmento)
                 | {x.get("ruta") for x in (fragmento.get("sin_clasificar") or [])
                    if isinstance(x, dict) and x.get("ruta")})
    faltan = sorted(en_disco - cubiertas)
    if not faltan:
        return []
    return [f"perdidas  tu carpeta tiene {len(faltan)} pagina(s) que este fragmento "
            f"no nombra en ningun lado: {', '.join(faltan[:4])}"
            + (f" y {len(faltan) - 4} mas" if len(faltan) > 4 else "")
            + ". Toda pagina de tu unidad tiene que aparecer: leida en "
              "`documentos`, diferida en `diferidos`, sin ubicar en "
              "`archivos_sin_ubicar` o sin reconocer en `sin_clasificar`. Una "
              "pagina que no esta en ninguno desaparece, y la ficha va a decir "
              "que el documento no llego."]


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


def mensaje_esquema(e):
    """El mensaje de jsonschema, y para el caso frecuente, POR QUE.

    `'motivo_baja' is a required property` no dice de donde sale la exigencia:
    el esquema la pone en un `allOf/if` —sólo cuando `origen: extraido` y
    `confianza < 0.85`— y eso no lo lee nadie. Un lector recibio ese mensaje,
    no tenia con que deducir la condicion, y costo una ronda entera de
    escribir, validar y corregir. El dato para explicarlo esta ahi, en la
    instancia que fallo.
    """
    if e.validator == "required" and "'motivo_baja'" in e.message:
        c = e.instance.get("confianza") if isinstance(e.instance, dict) else None
        return (f"falta `motivo_baja`, y lo exige la confianza {c}: por debajo "
                f"de 0,85 con `origen: extraido` hay que decir QUE tendria que "
                f"verificar la analista. Si el dato es firme, subi la confianza; "
                f"si no, explica la duda.")
    return e.message


def validar(ruta, solo_extraccion=False):
    """`solo_extraccion=True` valida una ficha a MITAD de camino: documentos y
    datos escritos, controles todavia vacios. Es el modo del extractor."""
    ficha = json.loads(pathlib.Path(ruta).read_text(encoding="utf-8"))
    perdidas_frag = []          # paginas del disco que el fragmento no nombra
    if pathlib.Path(ruta).name == "manifiesto.json":
        return validar_manifiesto(ficha)
    # Un FRAGMENTO de lectura: `db/extraido/<unidad>/lectura.json`, o
    # `diferidos.json` si es la pasada cara. El agente escribe `{documentos}` y
    # sus tres claves de unidad, sin andamiaje. Sin esto no tiene con que
    # chequearse: las instrucciones le decian que validara la ficha, que recien
    # existe despues de fundir, y entonces el validador le reclamaba seis cosas
    # que no son suyas (`schema_version`, `tipo`, `identificacion`, `estado`,
    # `controles`, `version_actual`). Paso al extraer el cabezal de P8.
    #
    # Y es el punto mas barato para chequear la cobertura: el lector corre esto
    # con las paginas todavia abiertas, asi que un error que antes aparecia al
    # fundir —y costaba relanzar el agente desde cero— lo corrige el mismo.
    p_ruta = pathlib.Path(ruta)
    sin_fecha = []              # lo que le falta a `paquete.json`, que no es del fragmento
    if len(p_ruta.parents) > 1 and p_ruta.parents[1].name == "extraido":
        if not isinstance(ficha, dict) or not isinstance(ficha.get("documentos"), dict):
            return ([f"fragmento  tiene que ser un objeto con `documentos`; "
                     f"es {type(ficha).__name__}"], [], [])
        if not ficha["documentos"] and not diferidos_de(ficha):
            return (["fragmento  `documentos` esta vacio y no difirio nada: no se "
                     "leyo ni se reconocio nada. Si de verdad no habia nada que "
                     "leer, eso se dice en el informe, no entregando un fragmento "
                     "vacio."], [], [])
        # Un fragmento de lectura PUEDE no extraer nada y ser correcto: pasa con
        # un cabezal cuyos unicos documentos son el Acta y el F20, que son los
        # dos manuscritos y van los dos a la pasada cara. Exigirle `documentos`
        # haria que ese fragmento no pudiera ser valido.
        # Una clave que no esta en la lista blanca se DESCARTA antes de validar,
        # asi que un typo desaparecia sin ruido: `diferidoss` en vez de
        # `diferidos` dejaba el fragmento ✓ y la pasada opus sin lanzar. El
        # chequeo va antes del descarte, que es el unico lugar donde se puede
        # ver lo que se va a tirar.
        _sobran = sorted(k for k in ficha if k not in CLAVES_FRAGMENTO)
        if _sobran:
            return ([f"fragmento  clave(s) que un fragmento no declara: "
                     f"{', '.join(_sobran)}. Las que puede traer son "
                     f"{', '.join(sorted(CLAVES_FRAGMENTO))}. Si es un typo, el "
                     f"contenido se perdia en silencio; si es un campo nuevo, hay "
                     f"que declararlo en el esquema y en CLAVES_FRAGMENTO."], [], [])

        # Los guardias del fragmento. Van ACA, que es el punto mas barato: el
        # lector corre esto antes de entregar, asi que el error se atrapa en su
        # propia corrida —con las paginas todavia en contexto— y no al fundir,
        # cuando corregir cuesta relanzar el agente desde cero. De las 15
        # reclasificaciones de un paquete de 41 unidades, las que disparaba el
        # fusionador eran estas tres.
        perdidas_frag = paginas_sin_cubrir(ficha, p_ruta)

        # Un documento que el diccionario declara SIN paginas no puede traer
        # archivos. Antes el clasificador solo lo RUTEABA mal; ahora el lector
        # extrae ahi, y entonces `cobertura-datos.py` lo cuenta como presentado
        # y dice que la extraccion alcanza, con el papel perdido.
        _sin_pag = docs_sin_paginas()
        for _tipo, _d in ficha["documentos"].items():
            if _tipo not in _sin_pag or not isinstance(_d, dict):
                continue
            if any((v.get("archivos") or []) for v in (_d.get("versiones") or [])
                   if isinstance(v, dict)):
                perdidas_frag.append(
                    f"fragmento  `documentos.{_tipo}` trae archivos y el diccionario "
                    f"lo declara `sin_paginas`: es un cuadro de control, no un papel. "
                    f"El papel del BPS va en `bps_hln`, `bps_negativo` o "
                    f"`bps_consulta_actividad`, y un recibo de pago del BPS es un "
                    f"ingreso y va en `recibos`.")

        # Un PDF que tiene sus renders al lado es el ORIGEN de esas paginas, no
        # un documento aparte. Leerlo hace que el mismo documento se extraiga
        # dos veces, y las dos copias caen en el mismo tipo.
        _orig = originales_del_paquete(p_ruta.parents[3]) if len(p_ruta.parents) > 3 else set()
        _reclamados = (rutas_reclamadas(ficha) | rutas_diferidas(ficha)) & _orig
        if _reclamados:
            perdidas_frag.append(
                f"fragmento  reclamas {len(_reclamados)} PDF que tiene sus renders "
                f"`-0001.jpg`… al lado: {', '.join(sorted(_reclamados)[:3])}. Es el "
                f"original del que salieron las paginas, no un documento aparte; el "
                f"documento se lee de los `.jpg`, una sola vez.")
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
            **{k: v for k, v in ficha.items() if k in CLAVES_FRAGMENTO},
        }
        for d in ficha["documentos"].values():
            vs = [v.get("v") for v in (d.get("versiones") or [])
                  if isinstance(v.get("v"), int)]
            if vs:
                d.setdefault("version_actual", max(vs))
        solo_extraccion = True
        # La fecha de solicitud y el mes de carga se le piden a la analista EN
        # PARALELO con la lectura: leer no los usa. Mientras no estén, el
        # esquema los reclamaba en todo fragmento, y el lector recibía un error
        # que no tiene cómo corregir. Se dice como nota, no como problema.
        sin_fecha = [k for k in ("fecha_solicitud", "mes_carga")
                     if k not in ficha["identificacion"]]

    # Aca vivia la rama del TROZO de manifiesto —`db/manifiesto/<unidad>.json`—,
    # que un clasificador escribia por unidad y un fusionador juntaba. No hay
    # trozos: el manifiesto se deriva de los fragmentos, y lo que el clasificador
    # escribia por unidad ahora lo escribe el lector dentro de su fragmento. Los
    # trozos de las corridas viejas siguen validando como manifiesto completo si
    # alguien los pasa a mano, por el nombre del archivo.
    if pathlib.Path(ruta).name == "gapev.json":
        return validar_gapev(ficha)
    if pathlib.Path(ruta).name == "paquete.json" or (
            "identificacion" in ficha and "controles" not in ficha
            and "inventario" in ficha):
        return validar_paquete(ficha)
    problemas = list(perdidas_frag)
    # Un fragmento de la arquitectura de dos pasadas: la cobertura no se pudo
    # chequear, y eso se dice. Es la unica forma honesta de no chequear algo.
    avisos_previos = []
    if (len(pathlib.Path(ruta).parents) > 1
            and pathlib.Path(ruta).parents[1].name == "extraido"
            and pathlib.Path(ruta).name in ETAPAS_VIEJAS):
        avisos_previos.append(
            f"fragmento  se llama `{pathlib.Path(ruta).name}`, que es de la "
            f"arquitectura de dos pasadas (un agente por unidad x modelo). La "
            f"cobertura de paginas NO se chequeo: hoy se compara contra el disco, y "
            f"este fragmento cubria solo su parte de la carpeta. Los fragmentos "
            f"nuevos se llaman `lectura.json` y `diferidos.json`.")

    for e in sorted(Draft202012Validator(ESQUEMA).iter_errors(ficha), key=lambda x: list(x.path)):
        if (e.validator == "required" and list(e.path) == ["identificacion"]
                and any(f"'{k}'" in e.message for k in sin_fecha)):
            continue
        problemas.append(
            f"esquema  {'/'.join(map(str, e.path)) or '(raíz)'}: {mensaje_esquema(e)}")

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
    avisos = avisos_previos + vocabulario(ficha)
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
    notas = manuscrito_sin_corroborar(ficha)
    notas += partidas_que_no_cierran(ficha)
    # El hash no se le muestra a quien esta extrayendo: lo rellena
    # `fusionar-extraido.py --rellenar-hash` —lo dice el texto de la nota
    # misma— y el lector no tiene con que calcularlo ni donde ponerlo.
    # Medido: un agente lo vio al validar su fragmento, no pudo hacer nada con
    # el, y volvio a correr el validador para ver si se iba. Una nota dirigida
    # a otra etapa no es informacion para esta: es un turno.
    if not solo_extraccion:
        notas += archivos_sin_hash(ficha)
    if sin_fecha:
        notas.append(f"paquete  db/paquete.json todavía no tiene {', '.join(sin_fecha)}: "
                     f"no es de este fragmento —se le pide a la analista— y recién "
                     f"hace falta para fundir la ficha.")
    problemas += claves_desconocidas(ficha)

    # El campo que declara el control tiene que existir en el documento
    for cid in ficha.get("controles", {}):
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


BANDERAS = {
    "--estricto": "exige el vocabulario del diccionario y promueve los avisos a problemas",
    "--extraccion": "una ficha o un fragmento a MITAD de camino: los controles todavía vacíos",
    "--avisos": "imprime los avisos y las notas, no sólo el veredicto (alias: -v)",
    "-v": None,     # alias de --avisos
    "--help": "muestra esto (alias: -h)",
    "-h": None,     # alias de --help
}


def uso() -> None:
    """Las banderas que hay, una por renglón."""
    print("uso: validar.py [bandera ...] [ficha.json | fragmento.json ...]")
    for b, para_que in sorted(BANDERAS.items()):
        if para_que:
            print(f"  {b:14} {para_que}")
    print(f"  {'(sin nada)':14} corre sólo el guardia de catálogo")


def main():
    # Las banderas se reconocen por lista, y lo que no esta en la lista corta
    # con un uso de un renglon. Antes el filtro era `not a.startswith("--")`,
    # asi que una bandera de UN guion caia entre las rutas y se le hacia
    # `read_text()`: `validar.py --extraccion -v <fragmento>` moria con
    # `FileNotFoundError: '-v'` y doce renglones de traceback.
    #
    # Le paso a un agente de verdad, y costo tres turnos: el traceback no decia
    # ni que `-v` no existe ni como se llama la que buscaba, asi que se puso a
    # leer el fuente de este script —`sed -n '1350,1375p'`, `grep -n verbose`—
    # para deducirlo. Un mensaje que nombra las banderas que hay cuesta cero.
    desconocidas = [a for a in sys.argv[1:]
                    if a.startswith("-") and a not in BANDERAS]
    if desconocidas:
        print(f"no conozco {', '.join(desconocidas)}")
        uso()
        return 2
    if "--help" in sys.argv or "-h" in sys.argv:
        uso()
        return 0
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    estricto = "--estricto" in sys.argv
    verbose = "--avisos" in sys.argv or "-v" in sys.argv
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
        print("✓ catálogo  las entradas, los campos y los remedia_con de "
              "controles.yml resuelven contra documentos.yml")
        return 0
    if incoherente:
        print(f"✗ catálogo  ({len(incoherente)} cosa(s) de controles.yml que no "
              f"resuelven contra documentos.yml)")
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
