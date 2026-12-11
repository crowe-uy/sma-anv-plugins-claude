#!/usr/bin/env python3
"""Resuelve los controles que NO necesitan un agente, y dice qué queda.

Uso:  python preevaluar.py "<paquete>"
      python preevaluar.py "<paquete>" --unidad socio-43
      python preevaluar.py "<paquete>" --aplicar
      python preevaluar.py "<paquete>" --unidad socio-43 --solo S31 --aplicar

Corre ANTES del agente evaluador. Hay cinco clases de control cuyo veredicto
sale del catálogo y de la ficha, sin leer un criterio ni juzgar nada:

  no_aplica       el `aplica_a` no alcanza a esta unidad. El Cuadro de División
                  es sólo de usuarios: en una cooperativa de propietarios
                  C16-C19 **no se evalúan**, que no es lo mismo que incumplirse.
  no_exigible     el control compara contra una versión anterior
                  (`entradas` con prefijo `historico.`) y estamos en ronda 1:
                  no hay versión previa contra la cual comparar. C21, S11, S12.
  sin F21         **un socio que no presentó el Formulario F21 no se sigue
                  analizando** (validado con la analista el 11/12/2026): el control
                  que `exigibilidad.hogar` declara dueño de esa falta —S04— queda
                  `observado`, con la primera variante de su observación, y todos
                  los demás controles del socio quedan `no_exigible`, «No se
                  evalúa: falta el Formulario F21, que se observa». No queda nada
                  para el agente.
  requiere        un control del socio cuyo `requiere` nombra un documento con
                  páginas que no se presentó queda `no_exigible`, y el hallazgo
                  nombra el documento. Que ese documento falte lo observa otro
                  control (`lo_observa`). Un documento que lee un script —GAPEV,
                  SIGB— no cuenta: su ausencia es `pendiente_dato`, y lo carga la
                  analista a mano.
  pendiente_dato  el dato vive en GAPEV o en SIGB (`fuente: externo`) y la
                  analista todavía no lo cargó; o el control es de `alcance:
                  previo`, que vive fuera de la herramienta —el correo está en
                  Outlook—. Medido sobre el corpus: los 236 `pendiente_dato` son
                  externos, los 236.

Y además **arma los `campos_analista`** que esos controles necesitan, con la
etiqueta y el sistema que declara el catálogo, para que el visor dibuje el campo
donde la analista carga lo que encontró en GAPEV.

**Con la planilla de SIGB** (`documentos.sigb`, que carga `cargar-sigb.py`) los
cuatro controles de SIGB dejan de esperar el dato. C19 y S30 son una comparación
directa y se resuelven acá: la Cuota total del Cuadro contra la de SIGB y contra
la suma de su columna, y el «al día» del socio. S03 también, cuando la
Modificación tiene menos de 3 meses: eso se observa sin mirar nada más. C11 y el
resto de S03 cruzan con el Acta y van al agente. Una Modificación sin la fecha
de la última queda para la analista. Si ella ya cargó el dato a mano, manda lo
suyo y la planilla no se usa.

Medido: resuelve ~7 de los 30 controles de un socio y ~12 de los 25 de un
cabezal de propietarios. Lo que queda es juicio, y para eso está el agente.

Si no queda nada para el agente —un socio sin F21, por ejemplo— escribe también un
`juicio.json` vacío: no hay nada que juzgar, y `fusionar-evaluado.py` funde igual
lo del script sin esperar a un evaluador.

Cada corrida **abre una ronda de evaluación**: `mecanico.json` lleva la huella de
la lectura que tiene la ficha (`lectura`), y un `juicio.json` de una ronda sobre
otra lectura se aparta a `juicio-anterior.json`. Así el juicio que escriba el
agente dice sobre qué lectura se hizo, sin pedírselo.

**`--solo`** abre una ronda que abarca sólo esos controles: es para los que el
catálogo sumó después de evaluar la unidad —S31 en las fichas de antes de
0.5.0—. `para_el_agente` lista sólo esos, así que el evaluador no rehace el
resto, y `fusionar-evaluado.py` lee `solo` en `mecanico.json` y deja los demás
controles de la ficha como estaban.

Simula por defecto.
"""
import argparse
import calendar
import datetime
import json
import pathlib
import sys

from comun import campo_con_trabajo, cargar_herramienta, huella_lectura, leer_fundido

RAIZ = pathlib.Path(__file__).resolve().parents[1]
# Por debajo de esto un dato no sostiene una conclusión: lo mira la analista.
UMBRAL = 0.85


def cargar_validador():
    return cargar_herramienta("validar")


# --- lo que falta de un socio: el F21 y los documentos que un control requiere ---


def _presentados(ficha: dict) -> set[str]:
    """Los documentos de la ficha que de verdad llegaron (con archivos o con datos)."""
    return cargar_herramienta("cobertura-datos").presentados(ficha)


def dueno_de_la_falta(val, documento: str) -> str | None:
    """El control que `exigibilidad.hogar` declara dueño de que falte `documento`."""
    for e in (val._DOCS.get("exigibilidad") or {}).get("hogar") or []:
        if e.get("documento") == documento and e.get("lo_observa") in val.CATALOGO:
            return e["lo_observa"]
    return None


def variante_inicial(plantilla: str, socio: object) -> str:
    """La primera variante de una plantilla `[A / B]`, con el número de socio puesto.

    Una plantilla sin variantes se devuelve entera. Los corchetes anidados
    (`[N]`, `[Nombre]`) no cortan: sólo el ` / ` del primer nivel.
    """
    texto = " ".join(str(plantilla or "").split())
    if texto.startswith("["):
        profundidad, corte, fin = 0, None, len(texto)
        for i, ch in enumerate(texto):
            profundidad += ch == "["
            profundidad -= ch == "]"
            if profundidad == 1 and texto.startswith(" / ", i) and corte is None:
                corte = i
            if profundidad == 0:
                fin = i
                break
        texto = texto[1:corte if corte is not None else fin]
    return texto.replace("[N]", str(socio)).strip()


def documento_requerido_que_falta(val, cat: dict, presentados: set[str]) -> str | None:
    """El primer documento con páginas que el control requiere y no se presentó."""
    for d in cat.get("requiere") or []:
        decl = val.DOCUMENTOS.get(d) or {}
        if decl.get("lee") == "script" or decl.get("sin_paginas"):
            continue
        if d not in presentados:
            return d
    return None


def apartar_juicio_de_otra_lectura(carpeta: pathlib.Path, lectura: str | None, aplicar: bool) -> bool:
    """Aparta a `juicio-anterior.json` un `juicio.json` que no es de esta lectura.

    `preevaluar.py` abre la ronda y anota en `mecanico.json` sobre qué lectura
    se hace (`lectura`, la huella de lo que la ficha tiene fundido). Todo
    `juicio.json` que quede al lado lo escribió el agente en esta ronda, así
    que es de esa lectura: el juicio dice sobre qué lectura se hizo sin
    pedirle nada al agente. Para que eso sea cierto, el de una ronda sobre
    OTRA lectura no puede quedar ahí: si quedaba, `fusionar-evaluado.py` lo
    fundía sobre la lectura nueva y la ficha quedaba «completa» con
    veredictos viejos. Se aparta, no se borra: sirve para comparar.

    Si la ronda anterior era de la MISMA lectura, su juicio sigue valiendo y
    se queda: la skill corre `preevaluar.py` para todo el paquete en cada
    tanda, y un juicio todavía sin fundir no tiene por qué pagarse dos veces.
    Una ronda vieja sin `lectura` no dice de cuál era, y se aparta.
    """
    juicio = carpeta / "juicio.json"
    if not juicio.exists():
        return False
    try:
        viejo = json.loads((carpeta / "mecanico.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        viejo = {}
    if isinstance(viejo, dict) and "lectura" in viejo and viejo["lectura"] == lectura:
        return False
    if aplicar:
        juicio.replace(carpeta / "juicio-anterior.json")
    return True


def mira_el_historico(cat):
    """Si alguna entrada del control compara contra la versión anterior."""
    return any(str(e).startswith("historico.") for e in (cat.get("entradas") or []))


# --- la planilla de SIGB -----------------------------------------------------


def _num(x: object) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _ur(x: float) -> str:
    """324.78 -> «324,78»: como se escribe una cuota en UR."""
    entero, _, decimales = f"{float(x):.4f}".rstrip("0").partition(".")
    return f"{int(entero):,}".replace(",", ".") + "," + decimales.ljust(2, "0")


def _dma(iso: str) -> str:
    return datetime.date.fromisoformat(iso).strftime("%d/%m/%Y")


def mas_meses(fecha: datetime.date, meses: int) -> datetime.date:
    """El mismo día, `meses` después; el último del mes si ese día no existe."""
    m = fecha.month - 1 + meses
    anio, mes = fecha.year + m // 12, m % 12 + 1
    return datetime.date(anio, mes, min(fecha.day, calendar.monthrange(anio, mes)[1]))


def _dato_vigente(ficha: dict, documento: str, campo: str) -> tuple[dict, str] | None:
    """(dato, ruta) de un campo en la versión vigente de un documento de la ficha."""
    doc = (ficha.get("documentos") or {}).get(documento) or {}
    versiones = doc.get("versiones") or []
    indices = [i for i, v in enumerate(versiones) if v.get("v") == doc.get("version_actual")]
    if not indices and versiones:
        indices = [max(range(len(versiones)), key=lambda k: versiones[k].get("v") or 0)]
    for i in indices:
        dato = (versiones[i].get("datos") or {}).get(campo)
        if isinstance(dato, dict):
            return dato, f"documentos.{documento}.versiones[{i}].datos.{campo}"
    return None


def _texto_del_catalogo(cat: dict, socio: object) -> str:
    """La observación del catálogo con el número de socio puesto."""
    return " ".join(str(cat.get("observacion") or "").split()).replace("[N]", str(socio))


def _c19(sigb, ficha: dict) -> tuple[str, object]:
    """C19: la Cuota total del Cuadro contra la de SIGB y contra la suma de su columna."""
    datos, ruta = sigb.datos_de(ficha)
    cuota = datos["cuota_prestamo"]
    hallado = _dato_vigente(ficha, "cuadro_division", "encabezado")
    if hallado is None:
        return "agente", None
    enc, ruta_enc = hallado
    valor = enc.get("valor") if isinstance(enc.get("valor"), dict) else {}
    total, suma = valor.get("cuota_total"), valor.get("suma_cuota_resultante")
    # Un Cuadro mal leído no observa: lo mira el evaluador, y deriva.
    if not _num(total) or not _num(enc.get("confianza")) or enc["confianza"] < UMBRAL:
        return "agente", None
    otra_que_sigb = round(float(total), 4) != round(float(cuota), 4)
    otra_que_suma = _num(suma) and round(float(total), 4) != round(float(suma), 4)
    if not (otra_que_sigb or otra_que_suma) and not _num(suma):
        return "agente", None  # contra SIGB cierra; la suma de la columna la hace el evaluador
    entradas = {"cuadro.encabezado": ruta_enc, "sigb.cuota_prestamo": f"{ruta}.cuota_prestamo"}
    cifras = (f"Cuota total del Cuadro {_ur(total)} UR, cuota en SIGB {_ur(cuota)} UR"
              + (f", suma de la columna «Cuota resultante» {_ur(suma)} UR" if _num(suma) else ""))
    if not (otra_que_sigb or otra_que_suma):
        return "veredicto", {"estado": "cumple", "entradas_resueltas": entradas,
                             "hallazgo": f"{cifras}: coinciden las tres, sin margen."}
    contra = ([f"la cuota registrada para la cooperativa ({_ur(cuota)} UR)"] if otra_que_sigb else []) + (
        [f"la suma de la columna «Cuota resultante» ({_ur(suma)} UR)"] if otra_que_suma else [])
    return "veredicto", {
        "estado": "observado", "entradas_resueltas": entradas,
        "hallazgo": f"{cifras}: no coinciden, y el criterio no admite margen.",
        "observacion": {"texto": (f"La Cuota total del Cuadro de División de Cuotas ({_ur(total)} UR) no "
                                  f"coincide con {' ni con '.join(contra)}. Deben corregirla y reenviar "
                                  f"el Cuadro.")},
    }


def _s30(sigb, ficha: dict, cat: dict) -> tuple[str, object]:
    """S30: el «al día» del renglón del socio, tal cual lo anotó la analista."""
    fila, ruta = sigb.renglon_de(ficha)
    entradas = {"sigb.socios": ruta}
    if fila["al_dia"]:
        return "veredicto", {"estado": "cumple", "entradas_resueltas": entradas,
                             "hallazgo": f"La planilla de SIGB dice que el socio {fila['socio']} está al día."}
    return "veredicto", {
        "estado": "observado", "entradas_resueltas": entradas,
        "hallazgo": f"La planilla de SIGB dice que el socio {fila['socio']} no está al día con la cuota.",
        "observacion": {"texto": _texto_del_catalogo(cat, fila["socio"])},
    }


def _s03(sigb, ficha: dict, cat: dict) -> tuple[str, object] | None:
    """S03: una Modificación con menos de 3 meses se observa; sin la fecha, la completa la analista."""
    hallado = sigb.renglon_de(ficha)
    if hallado is None or not hallado[0].get("tipo"):
        return None
    fila, ruta = hallado
    if fila["tipo"] != "modificacion":
        return "agente", None
    if not fila.get("fecha_ultima_modificacion"):
        return "falta", (f"SIGB registra una Modificación para el socio {fila['socio']} y la planilla no trae "
                         f"la fecha de la última: hay que mirarla en SIGB para contar los 3 meses.")
    solicitud = (ficha.get("identificacion") or {}).get("fecha_solicitud")
    if not solicitud:
        return "agente", None
    ultima = datetime.date.fromisoformat(fila["fecha_ultima_modificacion"])
    plazo = mas_meses(ultima, 3)
    if datetime.date.fromisoformat(solicitud) >= plazo:
        return "agente", None  # el plazo se cumple; que el Acta lo aclare lo mira el evaluador
    return "veredicto", {
        "estado": "observado",
        "entradas_resueltas": {"sigb.socios": ruta, "paquete.fecha_solicitud": "identificacion.fecha_solicitud"},
        "hallazgo": (f"Modificación: la última es del {_dma(fila['fecha_ultima_modificacion'])} y la solicitud "
                     f"del {_dma(solicitud)}; los 3 meses se cumplen el {plazo.strftime('%d/%m/%Y')}."),
        "observacion": {"texto": _texto_del_catalogo(cat, fila["socio"])},
    }


def por_sigb(cid: str, ficha: dict, cat: dict) -> tuple[str, object] | None:
    """Qué hacer con un control de SIGB cuando la planilla trae su dato; None si no lo trae.

      ("veredicto", {…})  lo resuelve este script;
      ("agente", None)    el dato está, y el control cruza con el Acta: va al evaluador;
      ("falta", texto)    falta un dato que la planilla no trae: lo completa la analista.
    """
    if cid not in ("C11", "C19", "S03", "S30"):
        return None
    sigb = cargar_herramienta("cargar-sigb")
    cubre = sigb.cubre(ficha)
    if cid == "S03":
        return _s03(sigb, ficha, cat)
    if cid not in cubre:
        return None
    if cid == "C11":
        return "agente", None
    if cid == "C19":
        return _c19(sigb, ficha)
    return _s30(sigb, ficha, cat)


def resolver(ficha, val, solo=None):
    """({control: veredicto}, {control: campo_analista}, [los que quedan]).

    Nada de acá es un juicio: son cuatro preguntas al catálogo. Con `solo`,
    sólo esos controles.
    """
    nivel = val.nivel_de(ficha)
    ronda = ((ficha.get("estado") or {}).get("ronda")) or 1
    cargados = ficha.get("campos_analista") or {}
    presentados = _presentados(ficha) if nivel == "S" else set()
    socio = (ficha.get("identificacion") or {}).get("socio")
    dueno_f21 = dueno_de_la_falta(val, "f21") if nivel == "S" and "f21" not in presentados else None

    veredictos, campos, quedan = {}, {}, []
    for cid, cat in sorted(val.CATALOGO.items()):
        if not cid.startswith(nivel) or (solo and cid not in solo):
            continue
        base = {"efecto": cat.get("efecto"), "decide": cat.get("decide")}

        if cat.get("estado") == "retirado":
            veredictos[cid] = dict(base, estado="no_aplica", hallazgo=(
                "No se evalúa: este control se retiró del análisis documental."))
            continue
        if not val.aplica_a_la_ficha(cat, ficha):
            veredictos[cid] = dict(base, estado="no_aplica", hallazgo=(
                f"No se evalúa: el catálogo lo exige a «{cat.get('aplica_a')}» y "
                f"esta cooperativa es de «{val.regimen_de(ficha)}»."))
            continue

        # Sin F21 no se sigue con el socio: se observa eso y nada más.
        if nivel == "S" and "f21" not in presentados and dueno_f21:
            if cid == dueno_f21:
                veredictos[cid] = dict(base, estado="observado", entradas_resueltas={}, hallazgo=(
                    "No se presentó el Formulario F21 del socio: sin él no se analiza al socio, y se "
                    "observa que lo adjunten."), observacion={"texto": variante_inicial(
                        cat.get("observacion"), socio)})
            else:
                veredictos[cid] = dict(base, estado="no_exigible", hallazgo=(
                    "No se evalúa: falta el Formulario F21, que se observa."))
            continue

        if mira_el_historico(cat) and ronda == 1:
            veredictos[cid] = dict(base, estado="no_exigible", hallazgo=(
                "No exigible en la primera entrega: compara contra una versión "
                "anterior del documento y todavía no hay ninguna."))
            continue

        # Un documento que el control necesita y no llegó: sin dato, no observado.
        falta_doc = documento_requerido_que_falta(val, cat, presentados) if nivel == "S" else None
        if falta_doc:
            nombre = (val.DOCUMENTOS.get(falta_doc) or {}).get("nombre") or falta_doc
            veredictos[cid] = dict(base, estado="no_exigible", hallazgo=(
                f"No se evalúa: no se presentó {nombre}, que este control necesita."))
            continue

        # Un dato de GAPEV/SIGB, o uno que vive fuera de la herramienta.
        externo = cat.get("fuente") == "externo" or cat.get("alcance") == "previo"
        if externo:
            etiqueta = cat.get("campo_analista") or cat.get("nombre")
            prev = cargados.get(cid) or {}
            # La planilla de SIGB trae el dato: no se le pide a la analista.
            # Lo que ella ya cargó a mano manda sobre la planilla.
            por = None if campo_con_trabajo(prev) else por_sigb(cid, ficha, cat)
            falta = None
            if por and por[0] == "agente":
                quedan.append(cid)
                continue
            if por and por[0] == "veredicto":
                veredictos[cid] = dict(base, **por[1])
                continue
            if por and por[0] == "falta":
                falta = por[1]
            campos[cid] = {
                "etiqueta": etiqueta,
                **({"sistema": cat["sistema"]} if cat.get("sistema") else {}),
                "valor": prev.get("valor"),
                "cargado": bool(prev.get("cargado")),
                **({"conforme": prev["conforme"]} if "conforme" in prev else {}),
            }
            if not prev.get("cargado"):
                # C01 y C02 son los dos `alcance: previo`: el dato es el correo,
                # que vive en Outlook y no en el paquete. No es que no apliquen
                # —aplican a toda cooperativa—: es que el dato está afuera.
                de = (f"de {cat['sistema']}" if cat.get("sistema")
                      else ("del correo, que vive fuera del paquete"
                            if cat.get("alcance") == "previo" else "del analista"))
                veredictos[cid] = dict(base, estado="pendiente_dato", hallazgo=(
                    falta or f"Falta el dato {de}: {etiqueta}"))
                continue
            # Ya cargado: lo juzga el agente contra lo que la analista encontró.

        quedan.append(cid)
    return veredictos, campos, quedan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--unidad", help="sólo ésta: cooperativa, socio-43…")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--solo", nargs="+", metavar="CONTROL",
                    help="abrir una ronda sólo con estos controles (S31, o «C21,C25»): "
                         "los que el catálogo sumó después de evaluar")
    args = ap.parse_args()
    solo = sorted({c.strip() for x in (args.solo or []) for c in x.split(",") if c.strip()})
    if solo:
        desconocidos = [c for c in solo if c not in cargar_validador().CATALOGO]
        if desconocidos:
            sys.exit(f"No están en el catálogo: {', '.join(desconocidos)}")

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    if not db.is_dir():
        sys.exit(f"No hay db/ en {raiz}")
    val = cargar_validador()
    print(f"{raiz.name}" + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    fichas = [f for f in sorted(db.glob("*.json"))
              if f.name not in ("paquete.json", "manifiesto.json")]
    if args.unidad:
        fichas = [f for f in fichas if f.stem == args.unidad]
        if not fichas:
            sys.exit(f"No hay db/{args.unidad}.json")

    total_v = total_q = 0
    for f in fichas:
        ficha = json.loads(f.read_text(encoding="utf-8"))
        # Una ronda `--solo S31` no le abre nada al cabezal: pisarle el
        # `mecanico.json` con una ronda vacía le borraría qué abarcó la suya.
        if solo and not any(c.startswith(val.nivel_de(ficha)) for c in solo):
            continue
        ver, campos, quedan = resolver(ficha, val, solo)
        total_v += len(ver)
        total_q += len(quedan)
        por = {}
        for v in ver.values():
            por[v["estado"]] = por.get(v["estado"], 0) + 1
        print(f"    {f.stem:<14}{len(ver):>3} resuelto(s) sin agente "
              f"({' · '.join(f'{k} {n}' for k, n in sorted(por.items())) or '—'})"
              f"  ·  {len(quedan)} para el agente"
              + (f"  (sólo {' '.join(solo)})" if solo else ""))
        destino = db / "evaluado" / f.stem
        lectura = leer_fundido(db, f.stem).get("lectura") or huella_lectura(db, f.stem)
        if apartar_juicio_de_otra_lectura(destino, lectura, args.aplicar):
            print(f"{'':18}el juicio.json que había es de otra lectura: "
                  + ("queda en juicio-anterior.json" if args.aplicar else "se apartaría"))
        if not args.aplicar:
            continue
        destino.mkdir(parents=True, exist_ok=True)
        (destino / "mecanico.json").write_bytes(
            (json.dumps({"controles": ver, "campos_analista": campos,
                         "para_el_agente": quedan, **({"solo": solo} if solo else {}),
                         "lectura": lectura},
                        ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        # Nada para el agente: el juicio es vacío, y la ronda se funde sin él.
        if not quedan and not (destino / "juicio.json").exists():
            (destino / "juicio.json").write_bytes(
                (json.dumps({"controles": {}}, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    print(f"\n  {total_v} control(es) resueltos sin gastar un token · "
          f"{total_q} para el agente evaluador")
    if args.aplicar:
        print("  escrito en db/evaluado/<unidad>/mecanico.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
