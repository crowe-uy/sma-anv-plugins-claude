#!/usr/bin/env python3
"""Qué falta hacer en un paquete. El único lugar que lo decide.

Uso:  python estado-paquete.py "<paquete>"
      python estado-paquete.py "<paquete>" --json

**El estado de la orquestación vive en el disco, no en el contexto de nadie.**
Una corrida de P3 perdió 18 agentes en vuelo cuando se acabó la sesión;
sobrevivieron sólo las fichas que ya estaban escritas. Si el orquestador guardara
su progreso en su propia cabeza, ese corte habría costado todo el paquete.

Acá no: lo que falta se deriva de qué archivos hay en `db/` y cuáles validan.
Volver a invocar después de un corte retoma donde estaba, sin repetir nada. Y
equivocarse en el tamaño de una tanda no cuesta nada, porque el estado no
depende de cuántos agentes salieron.

También avisa de la deriva: si una ficha dice una fecha de solicitud distinta a
la del paquete, alguien corrigió en un lado y no en el otro.

Las reglas que no se ven en el código de un vistazo:

  - **nunca se dice «completo» con un control aplicable sin evaluar**: si la
    unidad quedó a medias se evalúa, y si el catálogo lo sumó después se
    evalúa sólo eso (ver `que_falta_evaluar`);
  - **un aviso de `validar.py` no deja una ficha sin terminar**; un problema sí;
  - **falta fundir** cuando un agente ya escribió —`lectura.json`, `juicio.json`—
    algo que la ficha no tiene: se funde, no se relanza el agente. Se compara
    CONTENIDO, con la huella que dejan los fusionadores en `fundido.json`;
  - **un juicio sólo se funde sobre la lectura en que se hizo**: si la ficha se
    refundió después, o si choca con `mecanico.json`, se evalúa de nuevo;
  - **un visor que no trae las fichas de `db/` no está terminado**: se regenera;
  - **la fecha de solicitud no frena la lectura**: se pide en paralelo y recién
    bloquea al fundir, que es cuando la ficha la necesita.
"""
import argparse
import datetime
import json
import os
import pathlib
import re
import sys

from comun import (
    TOLERANCIA_COPIA,
    cargar_herramienta,
    en_area_de_lectura,
    ficha_evaluada,
    huella_lectura,
    leer_fundido,
)

RAIZ = pathlib.Path(__file__).resolve().parents[1]

# Los controles que NUNCA puede cerrar un agente: necesitan GAPEV o SIGB. El
# conjunto es predecible por régimen y no depende de lo que digan los
# documentos, así que se puede decir antes de leer una sola página.
# El limite de tokens es POR CUENTA, no por sesion. Dos sesiones analizando el
# mismo paquete en paralelo no se estorban en el disco —cada una escribe lo
# suyo— pero suman contra el mismo techo, y la unica senal de que estaba
# pasando llego cuando ya no quedaba nada. Medido sobre un paquete: de 3.142 M
# de tokens, 2.262 M —el 72%— los puso una segunda sesion que nadie sabia que
# estaba corriendo.
#
# `estado-paquete.py` es la puerta: todas las skills arrancan por aca, asi que
# el candado se chequea sin que nadie tenga que acordarse.
VENTANA_CANDADO = 25 * 60     # segundos sin refrescar para darlo por abandonado


def _yo():
    """Quien soy, para el candado: el id de sesion si lo hay, si no el PID."""
    return (os.environ.get("CLAUDE_CODE_SESSION_ID")
            or os.environ.get("CLAUDE_SESSION_ID")
            or f"pid-{os.getpid()}")


def paginas_sin_leer(db: pathlib.Path, val):
    """{unidad: [rutas]} que estan en DISCO y nadie contabilizo.

    El invariante vive en `validar.py::paginas_sin_cuenta`, que es la unica
    copia: esto estaba escrito dos veces —aca y en `cobertura-datos.py`— y dos
    copias de un invariante terminan diciendo cosas distintas.
    """
    return {u: [r for r, _doc in v]
            for u, v in val.paginas_sin_cuenta(db.parent).items()}


def inventario_al_dia(raiz: pathlib.Path, inv: dict):
    """Avisa si el disco ya no coincide con lo que dice `inventario`.

    Un paquete puede crecer DESPUES de inventariarlo: la carpeta se termina de
    copiar, alguien agrega lo que faltaba, se extrae un zip encima. Y no se
    nota, porque una copia de archivo preserva los mtime: buscar archivos
    recientes no encuentra nada.

    Paso de verdad y costo un socio entero: el inventario quedo con 304 PDF
    cuando en disco habia 306, y un socio aparecio con 2 paginas visibles en
    vez de 22. Nadie lo vio hasta que un extractor se quedo sin documentos.

    El conteo es gratis —ya se recorre el arbol— y es la unica senal que hay.
    """
    if not inv:
        return []
    pag = pdf = 0
    for f in raiz.rglob("*"):
        if not f.is_file():
            continue
        ext = f.suffix.lower()
        if f.name in ("Thumbs.db",) or ext == ".zip":
            continue
        # El render sin anotaciones es la misma pagina de nuevo: si se contara,
        # este invariante disparia solo en cuanto apareciera uno.
        if f.stem.endswith("-limpio"):
            continue
        if not en_area_de_lectura(f.relative_to(raiz)):
            continue
        if ext in (".jpg", ".jpeg", ".png"):
            pag += 1
        elif ext == ".pdf":
            pdf += 1
    out = []
    for clave, ahora_n, etiqueta in (("paginas", pag, "pagina(s)"),
                                     ("pdf", pdf, "PDF")):
        antes = inv.get(clave)
        if isinstance(antes, int) and antes != ahora_n:
            out.append(f"el disco tiene {ahora_n} {etiqueta} y el inventario "
                       f"anoto {antes}: el paquete cambio despues de "
                       f"prepararlo. Volve a correr preparar-paquete.py "
                       f"--aplicar antes de gastar un agente.")
    return out


def candado(db: pathlib.Path, tomar: bool = True):
    """(None, None) si el paso esta libre; (quien, hace_cuantos_seg) si no.

    Si lo tiene esta misma sesion, lo refresca y deja pasar. Si lo tiene otra y
    el sello es fresco, devuelve quien. Si el sello esta vencido lo toma: una
    sesion que se corto no puede dejar el paquete bloqueado para siempre.
    """
    f = db / ".sesion"
    yo = _yo()
    ahora_dt = datetime.datetime.now(datetime.UTC)
    if f.exists():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        duenio = d.get("sesion")
        visto = None
        try:
            visto = datetime.datetime.fromisoformat(
                str(d.get("visto", "")).replace("Z", "+00:00"))
        except ValueError:
            pass
        if duenio and duenio != yo and visto is not None:
            edad = (ahora_dt - visto).total_seconds()
            if edad < VENTANA_CANDADO:
                return duenio, int(edad)
    if tomar and db.is_dir():
        visto_ahora = ahora_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        desde = visto_ahora
        if f.exists():
            try:
                viejo = json.loads(f.read_text(encoding="utf-8"))
                if viejo.get("sesion") == yo:
                    desde = viejo.get("desde") or visto_ahora
            except (OSError, ValueError):
                pass
        try:
            f.write_text(json.dumps(
                {"sesion": yo, "desde": desde, "visto": visto_ahora},
                ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass
    return None, None


def consultas_del_catalogo(val, nivel, ident):
    """{control: etiqueta} de lo que la analista tiene que ir a buscar afuera.

    Sale del CATALOGO, no de una constante. Antes estaba cableada acá y ya habia
    derivado dos veces: no conocia C01 ni C02 —que pasaron a declarar
    `campo_analista`— y **omitia enteros los cinco controles de socio** (S03,
    S05, S09, S10, S30). Para P8 decia 5 consultas y el catalogo exige 52.

    Es el trabajo concreto que le queda al analista cuando el paquete
    «termina»: decirlo mal es decirle que es diez veces menos.
    """
    ficha = {"tipo": "cooperativa" if nivel == "C" else "socio",
             "identificacion": ident or {}}
    out = {}
    for cid, cat in sorted(val.CATALOGO.items()):
        if not cid.startswith(nivel) or not cat.get("campo_analista"):
            continue
        if not val.aplica_a_la_ficha(cat, ficha):
            continue
        out[cid] = f"{cat.get('sistema') or 'analista'} · {cat['campo_analista']}"
    return out


def quitar_cargados(consultas, ficha_json):
    """Saca de la lista lo que la analista ya cargó.

    Pedirle de nuevo un dato que ya puso es la forma más rápida de que deje de
    leer estas listas.
    """
    campos = (ficha_json or {}).get("campos_analista") or {}
    ya = [cid for cid, c in campos.items()
          if isinstance(c, dict) and c.get("cargado") and cid in consultas]
    # Y lo que ya trajo en la planilla de SIGB: tampoco hay que ir a buscarlo.
    ya += sorted(c for c in cargar_herramienta("cargar-sigb").cubre(ficha_json or {})
                 if c in consultas and c not in ya)
    for cid in ya:
        consultas.pop(cid, None)
    return ya


COMPARTIDOS = ("cooperativa", "departamento", "regimen", "mes_carga", "fecha_solicitud")


def cargar_validador():
    return cargar_herramienta("validar")


def numero_de(nombre):
    m = re.match(r"^socio-(\d+)\.json$", nombre)
    return int(m.group(1)) if m else None


def fichas_atrasadas(db: pathlib.Path):
    """Unidades cuya lectura no es la que está fundida en su ficha.

    Pasa cuando se reanuda un extractor despues de haber fundido: su correccion
    queda en el fragmento y nunca llega a la ficha. Paso de verdad en P4
    —un extractor volvio a abrir el F20, descubrio que una marca estaba agregada
    sobre el escaneo y lo escribio en su fragmento; el evaluador leyo la ficha
    vieja y dijo, con razon, que ese dato no estaba— y **no se nota**: las dos
    cosas validan, cada una por su lado.

    Se arregla sin perder nada, porque las capas estan separadas y los
    fusionadores no pisan lo que decidio la analista: se refunde la lectura
    (con `--forzar` si estaba evaluada) y, si estaba evaluada, se la evalúa de
    nuevo —su juicio era de la lectura anterior—.

    Se compara por CONTENIDO: la huella de los fragmentos contra la que dejó
    `fusionar-extraido.py` en `fundido.json`. Por fecha, una copia del paquete
    que no preservara las fechas mandaba a `--forzar` una ficha al día. Sólo
    las fichas de antes de `fundido.json` se miran por fecha, con margen.
    """
    out = []
    extraido = db / "extraido"
    if not extraido.is_dir():
        return out
    for carpeta in sorted(extraido.iterdir()):
        if not carpeta.is_dir():
            continue
        ficha = db / (carpeta.name + ".json")
        if not ficha.exists():
            continue              # todavia no se fundio: eso lo dice `lecturas_sin_fundir`
        ahora = huella_lectura(db, carpeta.name)
        if ahora is None:
            continue
        fundida = leer_fundido(db, carpeta.name).get("lectura")
        if fundida:
            if ahora != fundida:
                out.append(carpeta.name)
            continue
        frag = list(carpeta.glob("*.json"))
        if max(f.stat().st_mtime for f in frag) > ficha.stat().st_mtime + TOLERANCIA_COPIA:
            out.append(carpeta.name)
    return out


def rondas_sin_fundir(db: pathlib.Path, unidades: list[str], val) -> tuple[list[str], dict[str, str]]:
    """(para fundir, para evaluar de nuevo): las unidades con un juicio que su ficha no tiene.

    El evaluador terminó y nadie corrió `fusionar-evaluado.py`: pasa cuando la
    sesión se corta entre las dos cosas. Si el juicio se puede fundir, se
    funde: relanzar el agente sería pagarlo dos veces. Si no —choca con
    `mecanico.json`, o se hizo sobre otra lectura—, mandarlo a fundir era un
    bucle: el fusionador no escribía y el estado volvía a decir lo mismo. Esas
    se evalúan de nuevo. Lo decide `fusionar-evaluado.ronda()`, la misma
    función con que el fusionador rechaza.
    """
    fe = cargar_herramienta("fusionar-evaluado")
    fundir, de_nuevo = [], {}
    for u in unidades:
        r = fe.ronda(db, u, val)
        if not r["pendiente"]:
            continue
        if r["motivo"]:
            de_nuevo[u] = r["motivo"]
        else:
            fundir.append(u)
    return fundir, de_nuevo


def visor_al_dia(raiz: pathlib.Path) -> bool | None:
    """Si `index.html` trae las fichas que hay en `db/`; None si no hay visor.

    El visor lleva las fichas adentro. Si alguna cambió después de generarlo
    —se refundió, se evaluó de nuevo—, la analista ve la de antes, y guardar
    desde ahí pisa lo que se fundió después. Se compara el contenido; con un
    `index.html` que no se deja leer así —de otra versión, anonimizado— se
    compara la fecha.
    """
    html = raiz / "db" / "index.html"
    if not html.exists():
        html = raiz / "index.html"          # paquetes generados antes de 0.8.6
    if not html.exists():
        return None
    db = raiz / "db"
    fichas = [p for p in [db / "cooperativa.json", *sorted(db.glob("socio-*.json"))] if p.exists()]
    try:
        m = re.search(r'<script id="datos" type="application/json">(.*?)</script>',
                      html.read_text(encoding="utf-8"), re.S)
        datos = json.loads(m.group(1)) if m else None
    except (OSError, ValueError):
        datos = None
    if not isinstance(datos, dict) or datos.get("anonimizado") or not isinstance(datos.get("fichas"), list):
        return all(html.stat().st_mtime >= p.stat().st_mtime for p in fichas)
    embebidas = {}
    for f in datos["fichas"]:
        if isinstance(f, dict):
            f = dict(f)
            embebidas[f.pop("_archivo", None)] = f
    return all(embebidas.get(p.name) == leer_json(p) for p in fichas)


def lecturas_sin_fundir(db: pathlib.Path, grupos: list[dict]) -> list[str]:
    """Unidades con la lectura —y sus diferidos— terminada y sin ficha todavía."""
    por_unidad: dict[str, bool] = {}
    for g in grupos:
        por_unidad[g["unidad"]] = por_unidad.get(g["unidad"], True) and g["hecho"]
    return [u for u, hecho in sorted(por_unidad.items())
            if hecho and not (db / f"{u}.json").exists()]


def validacion(val, ruta: pathlib.Path, solo_extraccion: bool = False) -> tuple[list, list]:
    """(problemas, avisos) de una ficha.

    Un aviso no es un error: un `hallazgo` vacío, una nota de estilo. Se
    muestra, pero no deja una ficha sin terminar —antes sí, y la única salida
    que se ofrecía era rehacerla—. El aviso de cobertura es la excepción, y
    no se decide acá: lo mira `que_falta_evaluar`.
    """
    problemas, avisos, _notas = val.validar(str(ruta), solo_extraccion=solo_extraccion)
    return problemas, avisos


def leer_json(p: pathlib.Path) -> dict | None:
    """El JSON de `p`, o None si no está o no se puede leer."""
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def controles_sin_evaluar(val, ficha: dict) -> list[str]:
    """Los controles que el catálogo le exige a esta unidad y la ficha no trae.

    Es la cuenta de `validar.cobertura()`, que la dice como aviso. Acá decide
    algo más: si la unidad está terminada.
    """
    nivel = val.nivel_de(ficha)
    controles = ficha.get("controles") or {}
    return [cid for cid, cat in sorted(val.CATALOGO.items())
            if cid.startswith(nivel) and val.aplica_a_la_ficha(cat, ficha)
            and cid not in controles]


def que_falta_evaluar(val, ficha: dict, mecanico: dict | None) -> tuple[list[str], list[str]]:
    """(a_medias, del_catalogo): los controles sin evaluar, según por qué faltan.

    **Nunca se dice «completo» con un control aplicable sin evaluar.** Pero no
    es lo mismo que falte porque la unidad no terminó de evaluarse que porque
    el catálogo lo sumó después, y lo que hay en disco alcanza para separarlos:

      a_medias      la última ronda lo abarcaba —su `mecanico.json` lo resolvió
                    o se lo dejó al agente en `para_el_agente`— y no llegó a la
                    ficha: el juicio vino incompleto o no se fundió. Falta
                    evaluar la unidad.
      del_catalogo  la última ronda no lo conocía. `preevaluar.py` recorre el
                    catálogo entero y cada control queda resuelto o en
                    `para_el_agente`, así que lo que no figura en ninguno de los
                    dos no existía cuando corrió: es S31 en las fichas de antes
                    de 0.5.0. Se evalúa sólo eso (`preevaluar.py --solo`):
                    rehacer la unidad tiraría un juicio que sigue valiendo.

    Sin `mecanico.json` —fichas de antes de `db/evaluado/`— no hay ronda que
    diga qué abarcó, y lo que falta se trata como del catálogo: evaluar sólo
    eso es exactamente el trabajo pendiente, y no rehace lo que ya está.
    """
    faltan = controles_sin_evaluar(val, ficha)
    if not faltan or mecanico is None:
        return [], faltan
    ronda = set(mecanico.get("controles") or {}) | set(mecanico.get("para_el_agente") or [])
    return [c for c in faltan if c in ronda], [c for c in faltan if c not in ronda]


def vuelto_a_cargar(ficha: dict, apartado: dict) -> bool:
    """Si la analista ya volvió a cargar un dato apartado: el mismo valor, puesto por ella, en ese documento."""
    valor = (apartado.get("dato") or {}).get("valor")
    doc = (ficha.get("documentos") or {}).get(apartado.get("documento")) or {}
    for v in doc.get("versiones") or []:
        d = (v.get("datos") or {}).get(apartado.get("campo"))
        if isinstance(d, dict) and d.get("origen") == "analista" and d.get("valor") == valor:
            return True
    return False


def datos_sin_lugar(db: pathlib.Path) -> dict[str, int]:
    """{unidad: cuántos} de los datos apartados en `db/sin-lugar/` que la analista no volvió a cargar.

    Los aparta `fusionar-extraido.py --apartar` cuando una relectura deja sin
    lugar algo que ella corrigió. No se pierden en silencio: mientras haya
    alguno, el paquete no está completo. Si ella decide que no van, se borra
    el archivo.
    """
    out = {}
    carpeta = db / "sin-lugar"
    for p in sorted(carpeta.glob("*.json")) if carpeta.is_dir() else []:
        ficha = leer_json(db / f"{p.stem}.json") or {}
        n = sum(1 for x in ((leer_json(p) or {}).get("datos") or [])
                if isinstance(x, dict) and not vuelto_a_cargar(ficha, x))
        if n:
            out[p.stem] = n
    return out


def lista_corta(xs: list, n: int = 6) -> str:
    """`a b c (+4)`: una lista que entra en un renglón."""
    xs = [str(x) for x in xs]
    return " ".join(xs[:n]) + (f" (+{len(xs) - n})" if len(xs) > n else "")


def evaluar_lo_nuevo(nuevos: dict[str, list[str]]) -> str:
    """El renglón que manda a evaluar sólo lo que el catálogo sumó, por grupo."""
    grupos: dict[tuple[str, ...], list[str]] = {}
    for u, cids in nuevos.items():
        grupos.setdefault(tuple(cids), []).append(u)
    partes = [f"{lista_corta(us, 8)}: preevaluar.py --unidad <u> --solo {' '.join(cids)} --aplicar"
              for cids, us in sorted(grupos.items())]
    return ("evaluar sólo los controles que el catálogo sumó después de evaluar, sin "
            "rehacer las unidades: " + "; ".join(partes)
            + "; después, por unidad, el agente evaluador —ve sólo esos en "
              "`para_el_agente`— y fusionar-evaluado.py --unidad <u> --aplicar, que "
              "deja el resto de la ficha como estaba")


def cierre(out: dict) -> str:
    """Lo que falta cuando todas las fichas están evaluadas: el último tramo."""
    nuevos = {}
    if out["cabezal"]["catalogo_nuevo"]:
        nuevos["cooperativa"] = out["cabezal"]["catalogo_nuevo"]
    for n, cids in sorted(out["socios"]["catalogo_nuevo"].items()):
        nuevos[out["socios"]["unidad"].get(n, f"socio-{n}")] = cids
    if nuevos:
        return evaluar_lo_nuevo(nuevos)
    if not out["visor"]:
        return "generar el visor: generar-ficha.py"
    if out.get("visor_al_dia") is False:
        return ("regenerar el visor: generar-ficha.py — alguna ficha cambió después de "
                "generarlo, y guardar desde ese visor pisaría lo que se fundió después")
    if out.get("sin_lugar"):
        sl = out["sin_lugar"]
        return (f"pedirle a la analista que vuelva a cargar en el visor {sum(sl.values())} dato(s) "
                f"que corrigió y una relectura dejó sin lugar: "
                + " ".join(f"db/sin-lugar/{u}.json" for u in sorted(sl))
                + " (cada uno dice documento, versión, campo, valor y por qué). Si decide que "
                  "no van, se borra el archivo")
    return "nada: el paquete está completo"


def estado(raiz: pathlib.Path):
    db = raiz / "db"
    val = cargar_validador()
    out = {
        "paquete": raiz.name,
        "ruta": str(raiz),
        "tiene_db": db.is_dir(),
        "identificacion": None,
        "inventario": None,

        "manifiesto": {"existe": False, "valida": False, "problemas": [],
                       "archivos": 0, "sin_clasificar": 0, "avisos": []},
        "grupos": [],
        "cabezal": {"existe": False, "evaluado": False, "valida": False,
                    "problemas": [], "avisos": [], "a_medias": [], "catalogo_nuevo": []},
        # `a_medias` y `catalogo_nuevo` son {socio: [controles sin evaluar]};
        # `unidad`, el nombre de la ficha de cada socio, que puede venir con
        # cero adelante (`socio-01`).
        "socios": {"esperados": [], "hechos": [], "extraidos": [],
                   "faltan": [], "invalidos": [], "con_avisos": [],
                   "a_medias": {}, "catalogo_nuevo": {}, "unidad": {}},
        "visor": (raiz / "db" / "index.html").exists() or (raiz / "index.html").exists(),
        "deriva": [],
        "consultas": {},
        "consultas_socio": {},
        "consultas_por_socio": {},
        "cargados": [],
        "siguiente": None,
    }

    pq = db / "paquete.json"
    if pq.exists():
        doc = json.loads(pq.read_text(encoding="utf-8"))
        out["identificacion"] = doc.get("identificacion") or {}
        out["inventario"] = doc.get("inventario") or {}
        out["socios"]["esperados"] = list(out["inventario"].get("socios") or [])

    ident = out["identificacion"] or {}
    if ident.get("regimen"):
        out["consultas"] = consultas_del_catalogo(val, "C", ident)
    out["consultas_socio"] = consultas_del_catalogo(val, "S", ident)
    out["consultas_por_socio"] = {}

    # Los grupos salen del DISCO y se calculan siempre. Antes salian del
    # manifiesto, y entonces un paquete sin manifiesto reportaba `grupos: []` —o
    # sea «no hay nada que hacer»— cuando lo que faltaba era justamente todo.
    out["grupos"] = val.grupos_de(raiz)

    man = db / "manifiesto.json"
    if man.exists():
        doc = json.loads(man.read_text(encoding="utf-8"))
        problemas, avisos, _ = val.validar_manifiesto(doc)
        out["manifiesto"] = {
            "existe": True,
            "valida": not problemas,
            "problemas": (problemas + avisos)[:4],
            "archivos": len(doc.get("archivos") or []),
            "sin_clasificar": len(doc.get("sin_clasificar") or []),
            "avisos": doc.get("avisos") or [],
        }

    coop = db / "cooperativa.json"
    if coop.exists():
        out["cabezal"]["existe"] = True
        doc_coop = json.loads(coop.read_text(encoding="utf-8"))
        out["cabezal"]["evaluado"] = ficha_evaluada(doc_coop)
        p, av = validacion(val, coop, solo_extraccion=not out["cabezal"]["evaluado"])
        out["cabezal"]["valida"] = not p
        out["cabezal"]["problemas"] = p[:4]
        out["cabezal"]["avisos"] = av[:4]
        if out["cabezal"]["evaluado"]:
            a_medias, nuevos = que_falta_evaluar(
                val, doc_coop, leer_json(db / "evaluado/cooperativa/mecanico.json"))
            out["cabezal"]["a_medias"], out["cabezal"]["catalogo_nuevo"] = a_medias, nuevos
        # Lo que la analista ya cargo sale de la lista: pedirle de nuevo un dato
        # que ya puso es la forma mas rapida de que deje de leer estas listas.
        out["cargados"] += quitar_cargados(
            out["consultas"], json.loads(coop.read_text(encoding="utf-8")))

    if db.is_dir():
        for f in sorted(db.glob("socio-*.json")):
            n = numero_de(f.name)
            if n is None:
                continue
            ficha = json.loads(f.read_text(encoding="utf-8"))
            # Lo que le falta a ESTE socio de GAPEV/SIGB. Son cinco controles
            # por socio y la lista vieja no los contaba: en un paquete de nueve
            # son 45 consultas, contra las 7 del cabezal.
            pendientes = dict(out["consultas_socio"])
            out["cargados"] += quitar_cargados(pendientes, ficha)
            if pendientes:
                out["consultas_por_socio"][n] = sorted(pendientes)
            # Con la ficha creciendo por etapas, que el archivo exista ya no
            # significa "hecho": el extractor la deja con `controles: {}` y la
            # llena el evaluador. Evaluado = tiene controles que no son sólo los
            # que decidió la analista: eso es lo que deja una re-extracción.
            evaluada = ficha_evaluada(ficha)
            out["socios"]["unidad"][n] = f.stem
            p, av = validacion(val, f, solo_extraccion=not evaluada)
            if p:
                out["socios"]["invalidos"].append(n)
            elif av:
                out["socios"]["con_avisos"].append(n)
            if not evaluada:
                out["socios"]["extraidos"].append(n)
                continue
            # Evaluada no es terminada: le alcanza un control. Terminada es
            # que no le falte ninguno de los que el catálogo le exige.
            a_medias, nuevos = que_falta_evaluar(
                val, ficha, leer_json(db / "evaluado" / f.stem / "mecanico.json"))
            if a_medias:
                out["socios"]["a_medias"][n] = a_medias
            elif nuevos:
                out["socios"]["catalogo_nuevo"][n] = nuevos
            elif not p:
                out["socios"]["hechos"].append(n)
            for k in COMPARTIDOS:
                esperado, tiene = ident.get(k), (ficha.get("identificacion") or {}).get(k)
                if esperado and tiene and esperado != tiene:
                    out["deriva"].append(f"socio-{n}: {k} dice {tiene!r} y el paquete {esperado!r}")

    if coop.exists():
        ficha = json.loads(coop.read_text(encoding="utf-8"))
        for k in COMPARTIDOS:
            esperado, tiene = ident.get(k), (ficha.get("identificacion") or {}).get(k)
            if esperado and tiene and esperado != tiene:
                out["deriva"].append(f"cooperativa: {k} dice {tiene!r} y el paquete {esperado!r}")

    hechos = (set(out["socios"]["hechos"]) | set(out["socios"]["invalidos"])
              | set(out["socios"]["extraidos"]) | set(out["socios"]["a_medias"])
              | set(out["socios"]["catalogo_nuevo"]))
    out["socios"]["faltan"] = [n for n in out["socios"]["esperados"] if n not in hechos]

    out["atrasadas"] = fichas_atrasadas(db)
    # Una unidad con la lectura sin fundir no tiene ronda que mirar todavía:
    # primero se refunde, y recién ahí se sabe si su juicio sirve.
    con_ficha = ((["cooperativa"] if coop.exists() else [])
                 + [out["socios"]["unidad"][n] for n in sorted(out["socios"]["unidad"])])
    para_fundir, out["reevaluar"] = rondas_sin_fundir(
        db, [u for u in con_ficha if u not in out["atrasadas"]], val)
    out["falta_fundir"] = {
        "extraccion": out["atrasadas"],
        "evaluacion": para_fundir,
        "lectura": lecturas_sin_fundir(db, out["grupos"]),
    }
    out["visor_al_dia"] = visor_al_dia(raiz)
    out["sin_lugar"] = datos_sin_lugar(db)
    # Refundir una relectura que deja sin lugar algo que corrigió la analista
    # sólo se puede con `--apartar`. Se pregunta antes de recomendarlo: sin eso
    # el estado mandaba a un paso que el fusionador rechaza, una y otra vez.
    fx = cargar_herramienta("fusionar-extraido")
    out["sin_lugar_al_fundir"] = {u: len(sl) for u in out["atrasadas"]
                                  if (sl := fx.sin_lugar_al_refundir(raiz, u))}
    out["desfasado"] = inventario_al_dia(raiz, out["inventario"] or {})
    # Lo «sin leer» se mide contra lo que reclaman las FICHAS: una relectura
    # todavía sin fundir que ya nombra una página nueva la mostraba como «nadie
    # la leyó» y mandaba a leer de nuevo en vez de a fundir. Esas unidades se
    # funden primero; si después sigue faltando algo, aparece.
    out["sin_leer"] = {u: v for u, v in paginas_sin_leer(db, val).items()
                       if u not in out["atrasadas"]}

    # La fecha y el mes los necesita la FICHA —el esquema los exige— y los
    # controles de ventana, no el lector: leer no usa la fecha para nada. Así
    # que se piden en paralelo con la lectura y recién bloquean al fundir.
    falta_ident = [k for k in ("fecha_solicitud", "mes_carga") if not ident.get(k)]
    pedir = (f"  — en el mismo mensaje, pedirle a la analista: {', '.join(falta_ident)}"
             if falta_ident else "")

    # Lo que hay que hacer ahora. Un solo renglón, para que el orquestador no
    # tenga que razonarlo.
    inv = out["inventario"] or {}
    fundir = out["falta_fundir"]
    if out["desfasado"]:
        out["siguiente"] = ("el paquete cambió después de prepararlo: "
                            "preparar-paquete.py --aplicar")
    elif not pq.exists():
        out["siguiente"] = "preparar el paquete: preparar-paquete.py --aplicar"
    elif inv.get("sin_renderizar"):
        out["siguiente"] = f"renderizar {inv['sin_renderizar']} PDF: preparar-paquete.py --aplicar"
    elif out["sin_leer"]:
        n = sum(len(v) for v in out["sin_leer"].values())
        out["siguiente"] = (
            f"volver a leer {len(out['sin_leer'])} unidad(es): el disco tiene "
            f"{n} página(s) que su ficha no reclama, y que nadie apartó ni difirió "
            f"—llegaron y nadie las leyó—: "
            + " ".join(sorted(out["sin_leer"]))
            + "  (cobertura-datos.py las lista)")
    elif fundir["extraccion"]:
        # Si estaba evaluada, su juicio es de la lectura anterior: después de
        # refundir se EVALÚA de nuevo. Fundir el juicio que hay —lo que esto
        # recomendaba antes— dejaba la ficha «completa» con veredictos viejos.
        out["siguiente"] = (
            f"falta fundir: {len(fundir['extraccion'])} unidad(es) con una lectura "
            f"que su ficha no tiene: " + " ".join(fundir["extraccion"])
            + "  (fusionar-extraido.py --unidad <u> --aplicar —con --forzar si ya "
              "estaba evaluada: no pisa lo de la analista—, cargar-gapev.py --aplicar, "
              "cargar-sigb.py --aplicar; "
              "y si estaba evaluada, evaluarla de nuevo: preevaluar.py --unidad <u> "
              "--aplicar, el agente evaluador y fusionar-evaluado.py --unidad <u> "
              "--aplicar, porque su juicio es de la lectura anterior)"
            + "".join(f"; en {u} la relectura deja sin lugar {n} dato(s) que corrigió la "
                      f"analista: sumale --apartar, que los guarda en db/sin-lugar/{u}.json "
                      f"para que ella los vuelva a cargar"
                      for u, n in sorted(out["sin_lugar_al_fundir"].items())))
    elif out["reevaluar"]:
        r = out["reevaluar"]
        out["siguiente"] = (
            f"evaluar de nuevo {len(r)} unidad(es): su juicio no se puede fundir — "
            + "; ".join(f"{u}: {m}" for u, m in sorted(r.items())[:4])
            + (f" (+{len(r) - 4})" if len(r) > 4 else "")
            + "  (preevaluar.py --unidad <u> --aplicar, el agente evaluador y "
              "fusionar-evaluado.py --unidad <u> --aplicar)")
    elif fundir["evaluacion"]:
        out["siguiente"] = (
            f"falta fundir: {len(fundir['evaluacion'])} unidad(es) con un juicio del "
            f"evaluador que su ficha no tiene: " + " ".join(fundir["evaluacion"])
            + "  (fusionar-evaluado.py --unidad <u> --aplicar; no hace falta "
              "relanzar el evaluador)")
    elif (out["cabezal"]["valida"] and out["cabezal"]["evaluado"]
          and not out["cabezal"]["a_medias"]
          and not out["socios"]["faltan"]
          and not out["socios"]["invalidos"] and not out["socios"]["extraidos"]
          and not out["socios"]["a_medias"]):
        # Todas las fichas evaluadas: queda el último tramo —lo que el catálogo
        # sumó, el visor—, que decide `cierre()`. El manifiesto y lo extraido
        # son MEDIOS para producir las fichas, no requisitos de un paquete que
        # ya las tiene: los 4 paquetes analizados con el pipeline anterior no
        # tienen manifiesto y estan bien.
        #
        # `extraidos` y `a_medias` SI son requisito: una ficha con
        # `controles: {}`, o con uno solo, existe pero no esta hecha. Sin esto
        # el paquete se daba por completo con seis socios extraidos y sin
        # evaluar, o con un cabezal de un control en veinte. El orquestador
        # obedece este renglon, asi que un falso «completo» corta la corrida.
        out["siguiente"] = cierre(out)
    elif out["cabezal"]["existe"] and not out["cabezal"]["valida"]:
        out["siguiente"] = "el cabezal no valida: revisarlo antes de seguir"
    elif out["socios"]["invalidos"]:
        out["siguiente"] = ("corregir las fichas que no validan —un aviso no cuenta, "
                            "esto es un problema—: socio " +
                            " ".join(str(x) for x in out["socios"]["invalidos"]) +
                            "  (validar.py <ficha> dice qué; referencia/senales.md, qué hacer)")
    # Leer: un agente por unidad, que clasifica y extrae en el mismo acto. Aca
    # vivian dos estados —«falta clasificar» y «falta fundir los trozos»— que no
    # existen mas: no hay etapa de clasificacion ni trozos que fundir.
    elif any(not g["hecho"] for g in out["grupos"] if g["etapa"] == "lectura"):
        faltan = [g for g in out["grupos"]
                  if g["etapa"] == "lectura" and not g["hecho"]]
        out["siguiente"] = (
            f"leer {len(faltan)} unidad(es) (agente lector, "
            f"{val.MODELOS.get('por_defecto', 'sonnet')}, una por unidad): "
            + " ".join(g["unidad"] for g in faltan[:6])
            + (f"  (+{len(faltan) - 6})" if len(faltan) > 6 else "") + pedir)
    # La pasada cara. Se sabe que falta porque el fragmento de lectura declara
    # `diferidos` SIEMPRE, vacio incluido: si esta vacio no se genera grupo, asi
    # que una unidad sin manuscritos no espera a nadie. Con el ruteo predicho
    # esto no se podia expresar — el grupo `<unidad>/opus` existia o no segun lo
    # que un clasificador hubiera adivinado.
    elif any(not g["hecho"] for g in out["grupos"] if g["etapa"] == "diferidos"):
        faltan = [g for g in out["grupos"]
                  if g["etapa"] == "diferidos" and not g["hecho"]]
        out["siguiente"] = (
            f"leer los diferidos de {len(faltan)} unidad(es) (agente lector con "
            f"model=opus): "
            + "  ".join(f"{g['unidad']} ({g['archivos']} pág.: "
                        f"{' '.join(g['documentos'][:3])})" for g in faltan[:4])
            + (f"  (+{len(faltan) - 4})" if len(faltan) > 4 else "") + pedir)
    elif falta_ident:
        out["siguiente"] = (f"pedirle a la analista: {', '.join(falta_ident)}. La lectura "
                            f"terminó, y sin eso la ficha no se puede fundir ni evaluar")
    elif fundir["lectura"]:
        out["siguiente"] = (
            f"fundir lo leído de {len(fundir['lectura'])} unidad(es): "
            "fusionar-extraido.py --aplicar, cargar-gapev.py --aplicar, cargar-sigb.py --aplicar, "
            "normalizar-vocabulario.py --aplicar y derivar-manifiesto.py --aplicar")
    elif not out["manifiesto"]["existe"]:
        out["siguiente"] = "derivar el manifiesto: derivar-manifiesto.py --aplicar"
    elif not out["cabezal"]["existe"] or not out["cabezal"]["evaluado"]:
        out["siguiente"] = ("evaluar el cabezal: preevaluar.py --unidad "
                            "cooperativa, el agente evaluador, y "
                            "fusionar-evaluado.py")
    elif out["cabezal"]["a_medias"]:
        out["siguiente"] = (f"evaluar el cabezal: la evaluación quedó a medias —faltan "
                            f"{lista_corta(out['cabezal']['a_medias'])}, que su ronda "
                            f"abarcaba—: preevaluar.py --unidad cooperativa, el agente "
                            f"evaluador, y fusionar-evaluado.py")
    elif out["socios"]["extraidos"] or out["socios"]["a_medias"]:
        e, m = out["socios"]["extraidos"], out["socios"]["a_medias"]
        partes = []
        if e:
            partes.append(f"evaluar {len(e)} socio(s) ya extraído(s) "
                          f"(preevaluar.py + agente evaluador + "
                          f"fusionar-evaluado.py): " +
                          " ".join(str(x) for x in e[:18]))
        if m:
            partes.append(f"evaluar {len(m)} socio(s) cuya evaluación quedó a medias "
                          f"—les faltan controles que su ronda abarcaba— (preevaluar.py "
                          f"+ agente evaluador + fusionar-evaluado.py): "
                          + " ".join(f"{n} ({lista_corta(c, 4)})" for n, c in sorted(m.items())[:18]))
        out["siguiente"] = "; ".join(partes)
    elif out["socios"]["faltan"]:
        f = out["socios"]["faltan"]
        out["siguiente"] = (f"evaluar {len(f)} socio(s): " +
                            " ".join(str(x) for x in f[:18]) +
                            (f"  (+{len(f) - 18} en la próxima tanda)" if len(f) > 18 else ""))
    else:
        out["siguiente"] = cierre(out)
    return out


def tilde(ok: bool) -> str:
    """✓ o ✗."""
    return "✓" if ok else "✗"


def imprimir(e):
    ident = e["identificacion"] or {}
    inv = e["inventario"] or {}

    print(e["paquete"])
    if not e["identificacion"]:
        print("    paquete      ✗  falta db/paquete.json")
    else:
        fecha = ident.get("fecha_solicitud") or "sin fecha"
        if ident.get("fecha_solicitud") and not ident.get("fecha_solicitud_confirmada"):
            fecha += " (supuesta)"
        print(f"    paquete      ✓  {ident.get('regimen') or 'régimen sin determinar'}"
              f" · solicitud {fecha} · carga {ident.get('mes_carga') or '—'}")
        if inv:
            extra = ""
            if inv.get("sin_renderizar"):
                extra = f" · {inv['sin_renderizar']} PDF SIN RENDERIZAR"
            print(f"                    {inv.get('layout')} · {inv.get('paginas')} página(s)"
                  f" · {len(inv.get('socios') or [])} socio(s){extra}")

    m = e["manifiesto"]
    if m["existe"]:
        extra = f" · {m['sin_clasificar']} sin clasificar" if m["sin_clasificar"] else ""
        print(f"    manifiesto   {tilde(m['valida'])}  {m['archivos']} archivo(s){extra}"
              + ("" if m["valida"] else f"  {m['problemas'][0] if m['problemas'] else ''}"))
        for a in (m["avisos"] or [])[:4]:
            print(f"                    aviso: {a.get('tipo')} — {a.get('detalle','')[:70]}")
    else:
        print("    manifiesto   ·  sin derivar (se deriva al final, de los "
              "fragmentos)")

    if e["grupos"]:
        hechos = sum(1 for g in e["grupos"] if g["hecho"])
        print(f"    leído        {hechos}/{len(e['grupos'])} tanda(s)")
        for g in e["grupos"]:
            if not g["hecho"]:
                print(f"                    falta {g['etapa']:10} {g['unidad']}"
                      f"  {g['archivos']} pág.  {' '.join(g['documentos'][:4])}")

    c = e["cabezal"]
    if not c["existe"]:
        cabezal = "falta db/cooperativa.json"
    elif not c["valida"]:
        cabezal = f"no valida: {c['problemas'][0] if c['problemas'] else ''}"
    else:
        cabezal = "ok" if c["evaluado"] else "extraído, sin evaluar"
        if c.get("a_medias"):
            cabezal = f"evaluado a medias: faltan {lista_corta(c['a_medias'])}"
        elif c.get("catalogo_nuevo"):
            cabezal = f"le faltan los que el catálogo sumó después: {lista_corta(c['catalogo_nuevo'])}"
        if c.get("avisos"):
            cabezal += f"  ({len(c['avisos'])} aviso(s), no bloquean)"
    print(f"    cabezal      {tilde(c['existe'] and c['valida'])}  {cabezal}")

    s = e["socios"]
    unir = " ".join
    extra_e = f"  extraídos sin evaluar: {unir(str(x) for x in s['extraidos'])}" if s.get("extraidos") else ""
    print(f"    socios       {len(s['hechos'])}/{len(s['esperados'])}{extra_e}"
          + (f"  faltan: {unir(str(x) for x in s['faltan'])}" if s["faltan"] else "")
          + (f"  NO VALIDAN: {unir(str(x) for x in s['invalidos'])}" if s["invalidos"] else ""))
    if s.get("a_medias"):
        print(f"                    evaluados a medias: "
              f"{unir(f'{n} ({lista_corta(x, 4)})' for n, x in sorted(s['a_medias'].items()))}")
    if s.get("catalogo_nuevo"):
        print(f"                    sin los controles que el catálogo sumó después: "
              f"{unir(f'{n} ({lista_corta(x, 4)})' for n, x in sorted(s['catalogo_nuevo'].items()))}")
    if s.get("con_avisos"):
        print(f"                    con avisos, que no bloquean: {unir(str(x) for x in s['con_avisos'])}"
              f"  (validar.py --avisos <ficha>)")
    print(f"    visor        {tilde(e['visor'] and e.get('visor_al_dia') is not False)}"
          + ("  de antes de la última versión de alguna ficha" if e.get("visor_al_dia") is False else ""))

    porsocio = e.get("consultas_por_socio") or {}
    n_socio = sum(len(v) for v in porsocio.values())
    if e["consultas"] or n_socio:
        print()
        print(f"    a cargar en GAPEV/SIGB ({len(e['consultas']) + n_socio}):")
        if e["consultas"]:
            print(f"      del cabezal ({len(e['consultas'])}):")
            for cid, que in sorted(e["consultas"].items()):
                print(f"        {cid}  {que[:86]}")
        if n_socio:
            distintos = sorted({c for v in porsocio.values() for c in v})
            print(f"      por socio ({len(distintos)} control(es) x "
                  f"{len(porsocio)} socio(s) = {n_socio}):")
            for cid in distintos:
                que = (e.get("consultas_socio") or {}).get(cid, "")
                cuantos = sum(1 for v in porsocio.values() if cid in v)
                extra = f"   (en {cuantos} de {len(porsocio)})" if cuantos != len(porsocio) else ""
                print(f"        {cid}  {que[:74]}{extra}")

    if e["deriva"]:
        print("\n    DERIVA — alguien corrigió en un lado y no en el otro:")
        for d in e["deriva"][:6]:
            print(f"      {d}")

    for aviso in e.get("desfasado") or []:
        print("\n    \u2717 " + aviso)
    if e.get("sin_leer"):
        n = sum(len(v) for v in e["sin_leer"].values())
        print("\n    \u2717 " + str(n) + " p\u00e1gina(s) clasificadas que su ficha "
              "no reclama, en: " + " ".join(sorted(e["sin_leer"])))
        print("      Llegaron, alguien dijo que eran un documento, y la ficha dice "
              "que ese documento no existe.")
    fundir = e.get("falta_fundir") or {}
    if fundir.get("extraccion"):
        print("\n    \u2717 falta fundir: " + str(len(fundir["extraccion"])) + " ficha(s) con una "
              "lectura que no tienen: " + " ".join(fundir["extraccion"]))
        print("      Alguien volvió a correr un lector después de fundir. Lo que "
              "corrigió no está en la ficha.")
    for u, motivo in sorted((e.get("reevaluar") or {}).items()):
        print(f"\n    \u2717 {u}: su juicio no se puede fundir —{motivo}—. "
              "Hay que evaluarla de nuevo.")
    if fundir.get("evaluacion"):
        print("\n    \u2717 falta fundir: " + str(len(fundir["evaluacion"])) + " ficha(s) con un "
              "juicio del evaluador que no tienen: " + " ".join(fundir["evaluacion"]))
        print("      El evaluador terminó y no se corrió fusionar-evaluado.py.")
    if e.get("visor_al_dia") is False:
        print("\n    \u2717 el visor es de antes de la última versión de alguna ficha: "
              "generar-ficha.py lo pone al día.")
    for u, n in sorted((e.get("sin_lugar") or {}).items()):
        print(f"\n    ✗ {u}: {n} dato(s) que corrigió la analista quedaron sin lugar después de "
              f"una relectura: db/sin-lugar/{u}.json. Los tiene que volver a cargar en el visor.")
    if fundir.get("lectura"):
        print("\n    \u00b7 leído y sin fundir todavía: " + " ".join(fundir["lectura"]))
    print(f"\n    siguiente: {e['siguiente']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--json", action="store_true", help="para que lo lea una skill")
    ap.add_argument("--liberar", action="store_true",
                    help="borrar el candado de sesion de este paquete")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    if not raiz.is_dir():
        sys.exit(f"No existe la carpeta: {raiz}")

    if args.liberar:
        f = raiz / "db" / ".sesion"
        if f.exists():
            f.unlink()
            print(f"candado liberado: {f}")
        else:
            print("no habia candado")
        return 0

    # G2: una sola sesion por paquete. El limite de tokens es por cuenta.
    duenio, edad = candado(raiz / "db")
    if duenio is not None:
        sys.exit(
            f"Este paquete lo esta analizando OTRA sesion ({duenio}), que "
            f"refresco su candado hace {edad}s.\n"
            f"El limite de tokens es POR CUENTA: dos sesiones sobre el mismo "
            f"paquete suman contra el mismo techo. Medido: el 72% del gasto de "
            f"una corrida lo puso una segunda sesion que nadie sabia que estaba "
            f"corriendo.\n"
            f"Si esa sesion ya no existe: estado-paquete.py \"<paquete>\" --liberar")

    e = estado(raiz)
    if args.json:
        print(json.dumps(e, ensure_ascii=False, indent=2))
    else:
        imprimir(e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
