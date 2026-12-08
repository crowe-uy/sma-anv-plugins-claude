#!/usr/bin/env python3
"""Carga en las fichas los datos de GAPEV que la analista ya trajo.

Corre ENTRE `normalizar-vocabulario.py` y `preevaluar.py`: preevaluar lee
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
import argparse, datetime, json, pathlib, re, sys


def iso(ddmmaaaa):
    """«12/01/27» o «12/01/2027» -> «2027-01-12». GAPEV imprime los dos."""
    d, m, a = ddmmaaaa.split("/")
    if len(a) == 2:
        a = ("20" if int(a) < 70 else "19") + a
    return f"{a}-{m}-{d}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    # Con default, porque el comando que la skill documenta —`cargar-gapev.py
    # "<paquete>" --aplicar`— no podia correr: argparse exigia el posicional.
    # Y de paso fija `db/gapev.json` como LA ruta canonica: el corpus tiene tres
    # convenciones conviviendo (`db/gapev.json`, `db/gapev/padron.json`, y una con
    # el PDF aparte) porque nunca se dijo cual era.
    ap.add_argument("gapev", nargs="?",
                    help="el JSON que escribio parsear-gapev.py "
                         "(default: <paquete>/db/gapev-fuente/gapev.json)")
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    # Va al lado de su PDF y NO en `db/`, porque en `db/` viven las fichas y hay
    # dieciseis `db.glob("*.json")` que listan fichas: con el padron ahi, tres
    # herramientas lo trataron como una —le escribieron `identificacion`, lo
    # contaron como ficha, y le inventaron una unidad con 23 controles para un
    # agente—. El fallback es por los paquetes del corpus que ya lo tienen en el
    # lugar viejo; no hay que migrarlos a mano.
    if args.gapev:
        ruta_g = pathlib.Path(args.gapev)
    else:
        ruta_g = db / "gapev-fuente" / "gapev.json"
        if not ruta_g.exists() and (db / "gapev.json").exists():
            ruta_g = db / "gapev.json"
            print(f"  nota  el padrón está en db/gapev.json, que es el lugar viejo. "
                  f"Ahí lo ven los globs que listan fichas; moverlo a "
                  f"db/gapev-fuente/ lo saca del camino.")
    if not ruta_g.exists():
        sys.exit(f"No hay {ruta_g}. Corré primero parsear-gapev.py sobre el PDF del "
                 f"padrón, que preparar-paquete.py deja en db/gapev-fuente/.")
    g = json.loads(ruta_g.read_text(encoding="utf-8"))
    cab, padron = g["cabezal"], g["padron"]
    sello = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # De que archivo salio, de verdad. Estaba hardcodeado como "GAPEV.pdf", que es
    # falso en 4 de los 5 padrones del corpus —los reales se llaman `GAPEV
    # P10.pdf`, `GAPEV P11.pdf`, `GAPEV P13.pdf` y uno con el
    # nombre de otro documento del catalogo—. Una ficha que declara la procedencia
    # de C03, C04, C10 y S05 citando un archivo que no existe es peor que una que
    # no cita ninguno.
    fuente = (g.get("fuente") or {}).get("ruta")
    de_donde = (f"{fuente} (impresión que trajo la analista)" if fuente
                else "la impresión de GAPEV que trajo la analista")

    def campo(valor, etiqueta):
        return {"etiqueta": etiqueta, "sistema": "GAPEV", "valor": valor,
                "cargado": True, "por": de_donde, "fecha": sello}

    plan = {}
    coop = {}
    if cab.get("fin_autoridades"):
        coop["C03"] = campo(iso(cab["fin_autoridades"]),
                            "Fecha de vencimiento del Certificado de Autoridades "
                            "seg\u00fan GAPEV")
    if cab.get("regularidad_valido_hasta"):
        coop["C04"] = campo(iso(cab["regularidad_valido_hasta"]),
                            "Fecha de vigencia del Certificado de Regularidad en "
                            "GAPEV (el F20 declara una fecha; el dato v\u00e1lido es "
                            "el de GAPEV)")
    if cab.get("total_socios"):
        coop["C10"] = campo(int(cab["total_socios"]),
                            "Cantidad de socios de la cooperativa seg\u00fan GAPEV")
    # C05: las autoridades que GAPEV tiene registradas. El evaluador las compara
    # contra las firmas del Acta, del F20 y del F21 — dos conjuntos de datos, que
    # es exactamente lo que sabe hacer.
    if cab.get("consejo_directivo"):
        coop["C05"] = campo(
            [{"ci": x.get("ci"), "nombre": x.get("nombre"), "cargo": x.get("cargo")}
             for x in cab["consejo_directivo"]],
            "¿Las autoridades vigentes registradas en GAPEV coinciden con los "
            "firmantes del Acta, del F20 y del F21?")
    # C18: cuantas unidades declara el padron, para cruzar contra el Cuadro.
    if padron:
        coop["C18"] = campo(len(padron),
                            "Cantidad de unidades de la cooperativa según el "
                            "padrón de GAPEV")
    if coop:
        plan["cooperativa.json"] = coop

    for f in sorted(db.glob("socio-*.json")):
        n = re.match(r"socio-(\d+)\.json$", f.name).group(1)
        nuc = padron.get(str(int(n)))
        if nuc is None:
            print(f"  ! {f.name}: el socio {int(n)} no est\u00e1 en el padr\u00f3n de GAPEV")
            continue
        integrantes = nuc.get("integrantes") or []
        campos_socio = {"S05": campo(
            len(integrantes),
            "Integrantes registrados en el padrón social de GAPEV "
            "(es el mismo dato que pide S10)")}
        # S10: el nucleo que GAPEV tiene registrado, para cruzar contra el F21.
        # Es `efecto: detiene`, el mas caro del catalogo, y su criterio contempla
        # que una diferencia este justificada por un comprobante de tramite ante
        # el MVOT — eso lo resuelve el evaluador, que tiene las tres entradas.
        campos_socio["S10"] = campo(
            [{"ci": x.get("ci"), "nombre": x.get("nombre"),
              "parentesco": x.get("parentesco"), "nacimiento": x.get("nacimiento")}
             for x in integrantes],
            "¿El padrón social de GAPEV coincide con el núcleo "
            "declarado?")
        titular = next((x for x in integrantes if x.get("titular")), None)
        if titular:
            campos_socio["S09"] = campo(
                {"ci": titular.get("ci"), "nombre": titular.get("nombre")},
                "¿El socio titular que firmó el F21 coincide con el que "
                "figura en GAPEV?")
        plan[f.name] = campos_socio

    tocadas = 0
    for nombre, campos in sorted(plan.items()):
        ruta = db / nombre
        if not ruta.exists():
            print(f"  - {nombre}: todav\u00eda no existe, se saltea")
            continue
        ficha = json.loads(ruta.read_text(encoding="utf-8"))
        ca = ficha.setdefault("campos_analista", {})
        nuevos = []
        for cid, c in campos.items():
            # Era `por.startswith("GAPEV")`, un test de prefijo sobre una frase
            # legible: en cuanto `por` empieza con la ruta del archivo, este script
            # leeria su propia carga anterior como ajena y dejaria de actualizar
            # sus propios campos. `sistema` existe justamente para esto.
            ya = ca.get(cid) or {}
            if ya.get("cargado") and ya.get("sistema") != "GAPEV":
                print(f"  = {nombre} {cid}: ya lo carg\u00f3 alguien m\u00e1s, no se pisa")
                continue
            ca[cid] = c
            nuevos.append(f"{cid}={c['valor']}")
        if not nuevos:
            continue
        tocadas += 1
        print(f"  {'escribe' if args.aplicar else 'escribir\u00eda'} {nombre}: {' '.join(nuevos)}")
        if args.aplicar:
            ficha["actualizado"] = sello
            ruta.write_bytes(
                (json.dumps(ficha, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    print(f"\n{tocadas} ficha(s) {'actualizadas' if args.aplicar else 'a actualizar'}"
          f"{'' if args.aplicar else '  (simulaci\u00f3n: pas\u00e1 --aplicar)'}")
    print("Se carga el DATO, nunca el veredicto: la comparación la hace el evaluador.")
    print("C01 queda en `pendiente_dato` a propósito: necesita de qué casilla llegó el")
    print("correo, y eso vive en Outlook, no en el paquete.")


if __name__ == "__main__":
    main()
