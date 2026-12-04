#!/usr/bin/env python3
"""Qué falta hacer en un paquete. El único lugar que lo decide.

Uso:  python analisis/estado-paquete.py "<paquete>"
      python analisis/estado-paquete.py "<paquete>" --json

**El estado de la orquestación vive en el disco, no en el contexto de nadie.**
Una corrida de COVICELAM perdió 18 agentes en vuelo cuando se acabó la sesión;
sobrevivieron sólo las fichas que ya estaban escritas. Si el orquestador guardara
su progreso en su propia cabeza, ese corte habría costado todo el paquete.

Acá no: lo que falta se deriva de qué archivos hay en `db/` y cuáles validan.
Volver a invocar después de un corte retoma donde estaba, sin repetir nada. Y
equivocarse en el tamaño de una tanda no cuesta nada, porque el estado no
depende de cuántos agentes salieron.

También avisa de la deriva: si una ficha dice una fecha de solicitud distinta a
la del paquete, alguien corrigió en un lado y no en el otro.
"""
import argparse
import importlib.util
import json
import os
import datetime
import pathlib
import re
import sys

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
    """{unidad: [rutas]} que el manifiesto clasifico y su ficha no reclamo.

    El peor modo de falla del pipeline: la pagina llego, alguien dijo que era un
    documento, y la ficha dice que ese documento no existe. Medido en dos
    paquetes distintos, las dos veces sobre `bps_hln`.

    Solo cuenta unidades que YA tienen ficha: una unidad sin ficha tiene todas
    sus paginas sin reclamar y eso es trabajo pendiente, no perdida.
    """
    clasificadas = val.rutas_del_manifiesto(db)
    if not clasificadas:
        return {}
    reclamadas, con_ficha = set(), set()
    for f in sorted(db.glob("*.json")):
        if f.name in ("paquete.json", "manifiesto.json"):
            continue
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        con_ficha.add(f.stem)
        reclamadas |= val.rutas_reclamadas(doc)
    out = {}
    for ruta, (unidad, _m, _d) in clasificadas.items():
        if unidad in con_ficha and ruta not in reclamadas:
            out.setdefault(unidad, []).append(ruta)
    return out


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
        if f.relative_to(raiz).parts[:1] == ("db",):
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
    ahora_dt = datetime.datetime.now(datetime.timezone.utc)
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
    S05, S09, S10, S30). Para COVIMA 90 decia 5 consultas y el catalogo exige 52.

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
    for cid in ya:
        consultas.pop(cid, None)
    return ya


COMPARTIDOS = ("cooperativa", "departamento", "regimen", "mes_carga", "fecha_solicitud")


def cargar_validador():
    """`validar.py` vive en diseno/ y se usa como módulo, no por subproceso:
    así el estado se calcula en una sola pasada y sin arrancar 40 Python."""
    ruta = RAIZ / "diseno" / "validar.py"
    if not ruta.exists():                      # instalado, el plugin lo pone acá
        ruta = pathlib.Path(__file__).resolve().parent / "validar.py"
    spec = importlib.util.spec_from_file_location("validar_mod", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def numero_de(nombre):
    m = re.match(r"^socio-(\d+)\.json$", nombre)
    return int(m.group(1)) if m else None


def fichas_atrasadas(db: pathlib.Path):
    """Unidades cuyo fragmento extraido es MAS NUEVO que su ficha.

    Pasa cuando se reanuda un extractor despues de haber fundido: su correccion
    queda en el fragmento y nunca llega a la ficha. Paso de verdad en COVIDECO 1
    —un extractor volvio a abrir el F20, descubrio que una marca estaba agregada
    sobre el escaneo y lo escribio en su fragmento; el evaluador leyo la ficha
    vieja y dijo, con razon, que ese dato no estaba— y **no se nota**: las dos
    cosas validan, cada una por su lado.

    Se arregla sin perder nada, porque las capas estan separadas:
        fusionar-extraido.py <paquete> --unidad <u> --forzar --aplicar
        fusionar-evaluado.py <paquete> --unidad <u> --aplicar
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
            continue              # todavia no se fundio: eso ya lo dice otro renglon
        frag = [f for f in carpeta.glob("*.json")]
        if frag and max(f.stat().st_mtime for f in frag) > ficha.stat().st_mtime:
            out.append(carpeta.name)
    return out


def estado(raiz: pathlib.Path):
    db = raiz / "db"
    val = cargar_validador()
    out = {
        "paquete": raiz.name,
        "ruta": str(raiz),
        "tiene_db": db.is_dir(),
        "identificacion": None,
        "inventario": None,
        "trozos": [],
        "manifiesto": {"existe": False, "valida": False, "problemas": [],
                       "archivos": 0, "sin_clasificar": 0, "avisos": []},
        "grupos": [],
        "cabezal": {"existe": False, "evaluado": False, "valida": False,
                    "problemas": []},
        "socios": {"esperados": [], "hechos": [], "extraidos": [],
                   "faltan": [], "invalidos": []},
        "visor": (raiz / "index.html").exists(),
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

    def mirar(ruta):
        problemas, avisos, _ = val.validar(str(ruta))
        return problemas + avisos

    # Los trozos del clasificador. Clasificar es por unidad —285 paginas no
    # entran en un agente— asi que entre «no clasifico nadie» y «el manifiesto
    # esta» hay un estado intermedio que el analista necesita ver.
    trozos = sorted((db / "manifiesto").glob("*.json")) if (db / "manifiesto").is_dir() else []
    out["trozos"] = [t.stem for t in trozos]

    man = db / "manifiesto.json"
    if man.exists():
        doc = json.loads(man.read_text(encoding="utf-8"))
        problemas, avisos, _ = val.validar_manifiesto(doc)
        out["manifiesto"] = {
            "existe": True,
            "valida": not (problemas + avisos),
            "problemas": (problemas + avisos)[:4],
            "archivos": len(doc.get("archivos") or []),
            "sin_clasificar": len(doc.get("sin_clasificar") or []),
            "avisos": doc.get("avisos") or [],
        }
        out["grupos"] = val.grupos_de(doc)
        # Un grupo ya esta extraido si su archivo esta en db/extraido/.
        ext = db / "extraido"
        for g in out["grupos"]:
            destino = ext / g["unidad"] / f"{g['modelo']}.json"
            g["hecho"] = destino.exists()

    coop = db / "cooperativa.json"
    if coop.exists():
        out["cabezal"]["existe"] = True
        doc_coop = json.loads(coop.read_text(encoding="utf-8"))
        out["cabezal"]["evaluado"] = bool(doc_coop.get("controles") or {})
        p = mirar(coop) if out["cabezal"]["evaluado"] else             (lambda r: r[0] + r[1])(val.validar(str(coop), solo_extraccion=True))
        out["cabezal"]["valida"] = not p
        out["cabezal"]["problemas"] = p[:4]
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
            # llena el evaluador. Evaluado = tiene controles.
            if not (ficha.get("controles") or {}):
                out["socios"]["extraidos"].append(n)
                p = val.validar(str(f), solo_extraccion=True)[0] +                     val.validar(str(f), solo_extraccion=True)[1]
                if p:
                    out["socios"]["invalidos"].append(n)
                continue
            p = mirar(f)
            (out["socios"]["hechos"] if not p else out["socios"]["invalidos"]).append(n)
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
              | set(out["socios"]["extraidos"]))
    out["socios"]["faltan"] = [n for n in out["socios"]["esperados"] if n not in hechos]

    out["atrasadas"] = fichas_atrasadas(raiz / "db")
    out["desfasado"] = inventario_al_dia(raiz, out["inventario"] or {})
    out["sin_leer"] = paginas_sin_leer(raiz / "db", val)

    # Lo que hay que hacer ahora. Un solo renglón, para que el orquestador no
    # tenga que razonarlo.
    inv = out["inventario"] or {}
    if out["desfasado"]:
        out["siguiente"] = ("el paquete cambió después de prepararlo: "
                            "preparar-paquete.py --aplicar")
    elif not pq.exists():
        out["siguiente"] = "preparar el paquete: preparar-paquete.py --aplicar"
    elif inv.get("sin_renderizar"):
        out["siguiente"] = f"renderizar {inv['sin_renderizar']} PDF: preparar-paquete.py --aplicar"
    elif not ident.get("fecha_solicitud") or not ident.get("mes_carga"):
        falta = [k for k in ("fecha_solicitud", "mes_carga") if not ident.get(k)]
        out["siguiente"] = f"pedirle a la analista: {', '.join(falta)}"
    elif out["sin_leer"]:
        n = sum(len(v) for v in out["sin_leer"].values())
        out["siguiente"] = (
            f"re-extraer {len(out['sin_leer'])} unidad(es): el manifiesto clasificó "
            f"{n} página(s) que su ficha no reclama —llegaron y nadie las leyó—: "
            + " ".join(sorted(out["sin_leer"]))
            + "  (cobertura-datos.py las lista)")
    elif out["atrasadas"]:
        out["siguiente"] = (
            "refundir " + str(len(out["atrasadas"])) + " unidad(es) cuyo fragmento "
            "es más nuevo que su ficha: " + " ".join(out["atrasadas"])
            + "  (fusionar-extraido.py --unidad <u> --forzar --aplicar, y después "
              "fusionar-evaluado.py --unidad <u> --aplicar)")
    elif (out["cabezal"]["valida"] and not out["socios"]["faltan"]
          and not out["socios"]["invalidos"] and not out["socios"]["extraidos"]
          and out["visor"]):
        # Terminado. El manifiesto y lo extraido son MEDIOS para producir las
        # fichas, no requisitos de un paquete que ya las tiene: los 4 paquetes
        # analizados con el pipeline anterior no tienen manifiesto y estan bien.
        #
        # `extraidos` SI es requisito: una ficha con `controles: {}` existe
        # pero no esta hecha, y sin este chequeo el paquete se daba por
        # completo con seis socios extraidos y sin evaluar. El orquestador
        # obedece este renglon, asi que un falso «completo» corta la corrida.
        out["siguiente"] = "nada: el paquete está completo"
    elif out["cabezal"]["existe"] and not out["cabezal"]["valida"]:
        out["siguiente"] = "el cabezal no valida: revisarlo antes de seguir"
    elif out["socios"]["invalidos"]:
        out["siguiente"] = ("rehacer las fichas que no validan: " +
                            " ".join(str(x) for x in out["socios"]["invalidos"]))
    elif not out["manifiesto"]["existe"]:
        unidades = ["cooperativa"] + [f"socio-{n}"
                                      for n in out["socios"]["esperados"]]
        faltan = [u for u in unidades if u not in out["trozos"]]
        if faltan:
            out["siguiente"] = (
                f"clasificar {len(faltan)} unidad(es) (agente clasificador, haiku, "
                f"una por unidad): " + " ".join(faltan[:6])
                + (f"  (+{len(faltan) - 6})" if len(faltan) > 6 else ""))
        else:
            out["siguiente"] = ("fundir los trozos: python analisis/"
                                "fusionar-manifiesto.py \"<paquete>\" --aplicar")
    elif not out["manifiesto"]["valida"]:
        out["siguiente"] = ("el manifiesto no valida: " +
                            (out["manifiesto"]["problemas"][0] if out["manifiesto"]["problemas"] else ""))
    elif any(not g["hecho"] for g in out["grupos"]):
        faltan = [g for g in out["grupos"] if not g["hecho"]]
        out["siguiente"] = (f"extraer {len(faltan)} grupo(s): " +
                            " ".join(f"{g['unidad']}/{g['modelo']}" for g in faltan[:6]) +
                            (f"  (+{len(faltan) - 6})" if len(faltan) > 6 else ""))
    elif not out["cabezal"]["existe"] or not out["cabezal"]["evaluado"]:
        out["siguiente"] = ("evaluar el cabezal: preevaluar.py --unidad "
                            "cooperativa, el agente evaluador, y "
                            "fusionar-evaluado.py")
    elif out["socios"]["extraidos"]:
        e = out["socios"]["extraidos"]
        out["siguiente"] = (f"evaluar {len(e)} socio(s) ya extraído(s) "
                            f"(preevaluar.py + agente evaluador + "
                            f"fusionar-evaluado.py): " +
                            " ".join(str(x) for x in e[:18]))
    elif out["socios"]["faltan"]:
        f = out["socios"]["faltan"]
        out["siguiente"] = (f"evaluar {len(f)} socio(s): " +
                            " ".join(str(x) for x in f[:18]) +
                            (f"  (+{len(f) - 18} en la próxima tanda)" if len(f) > 18 else ""))
    elif not out["visor"]:
        out["siguiente"] = "generar el visor: generar-ficha.py"
    else:
        out["siguiente"] = "nada: el paquete está completo"
    return out


def imprimir(e):
    ident = e["identificacion"] or {}
    inv = e["inventario"] or {}
    tilde = lambda ok: "✓" if ok else "✗"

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
    elif e["trozos"]:
        print(f"    manifiesto   ✗  {len(e['trozos'])} trozo(s) sin fundir: "
              + " ".join(e["trozos"][:6])
              + (f"  (+{len(e['trozos']) - 6})" if len(e["trozos"]) > 6 else ""))
    else:
        print("    manifiesto   ✗  falta clasificar")

    if e["grupos"]:
        hechos = sum(1 for g in e["grupos"] if g["hecho"])
        print(f"    extraído     {hechos}/{len(e['grupos'])} grupo(s)")
        for g in e["grupos"]:
            if not g["hecho"]:
                print(f"                    falta {g['unidad']}/{g['modelo']}"
                      f"  {g['archivos']} archivo(s)  {' '.join(g['documentos'][:4])}")

    c = e["cabezal"]
    print(f"    cabezal      {tilde(c['existe'] and c['valida'])}  "
          + ("falta db/cooperativa.json" if not c["existe"]
             else "ok" if c["valida"] else f"no valida: {c['problemas'][0] if c['problemas'] else ''}"))

    s = e["socios"]
    extra_e = f"  extraídos sin evaluar: {' '.join(str(x) for x in s['extraidos'])}"         if s.get("extraidos") else ""
    print(f"    socios       {len(s['hechos'])}/{len(s['esperados'])}{extra_e}"
          + (f"  faltan: {' '.join(str(x) for x in s['faltan'])}" if s["faltan"] else "")
          + (f"  NO VALIDAN: {' '.join(str(x) for x in s['invalidos'])}" if s["invalidos"] else ""))
    print(f"    visor        {tilde(e['visor'])}")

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
        print(f"\n    DERIVA — alguien corrigió en un lado y no en el otro:")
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
    if e.get("atrasadas"):
        print("\n    \u2717 " + str(len(e["atrasadas"])) + " ficha(s) con el "
              "fragmento extraído más nuevo: " + " ".join(e["atrasadas"]))
        print("      Alguien volvió a correr un extractor después de fundir. Lo que "
              "corrigió no está en la ficha.")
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
