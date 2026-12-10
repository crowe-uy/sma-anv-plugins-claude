#!/usr/bin/env python3
"""Junta lo que extrajeron los agentes de una unidad y arma la ficha.

Uso:  python analisis/fusionar-extraido.py "<paquete>"
      python analisis/fusionar-extraido.py "<paquete>" --aplicar
      python analisis/fusionar-extraido.py "<paquete>" --unidad socio-2 --aplicar
      python analisis/fusionar-extraido.py "<paquete>" --rellenar-hash --aplicar

Un socio se extrae con **un agente por grupo de modelo** —el F21 manuscrito en
Opus, los otros seis documentos en Sonnet—, así que lo que llega son dos o tres
fragmentos que hay que fundir. Cada uno escribe
`db/extraido/<unidad>/<modelo>.json` con la forma `{documentos, archivos_sin_ubicar}`.

**El agente escribe un fragmento, no una ficha.** Todo el andamiaje lo pone este
script, y por buenas razones:

  - `schema_version`, `tipo`, `identificacion` salen de `db/paquete.json`: son
    los mismos para todo el paquete y pedírselos a cada agente es una forma
    barata de que terminen discrepando.
  - `hash` es **contenido de archivo, no lectura**: calcularlo acá no le agrega
    un byte de contexto al agente. Hoy la cobertura es del 51% y bajando
    —P14 100%, P12 2,9%— y el flujo de reenvío depende de eso.
  - `version_actual` lo exige `validar.py` aunque el esquema no lo pida, y es
    `max(v)`: no hay nada que decidir.
  - `controles` arranca `{}`. Los llena el evaluador, que es la etapa siguiente.

`--rellenar-hash` corre sólo esa parte sobre las fichas que ya existen: sube la
cobertura sin reprocesar ni releer nada.

Simula por defecto.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import pathlib
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
# Lo que el esquema admite en `identificacion`. `paquete.json` trae alguna clave
# mas (`fecha_solicitud_confirmada`) que ahi no va: `claves_desconocidas()` la
# marcaria como problema.
IDENT_OK = ("cooperativa", "departamento", "regimen", "mes_carga",
            "socio", "vivienda", "primera_vez", "fecha_solicitud")


def ahora():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def md5(p: pathlib.Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    return h.hexdigest()


def cargar_validador():
    ruta = RAIZ / "diseno" / "validar.py"
    if not ruta.exists():
        ruta = pathlib.Path(__file__).resolve().parent / "validar.py"
    spec = importlib.util.spec_from_file_location("validar_mod", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def archivos_de(ficha):
    """Cada dict de `archivos[]` de la ficha, para recorrerlos y tocarlos."""
    for doc in (ficha.get("documentos") or {}).values():
        for v in doc.get("versiones", []):
            for a in (v.get("archivos") or []):
                if isinstance(a, dict):
                    yield a


def poner_hash(ficha, raiz: pathlib.Path):
    """(puestos, ya_tenian, no_existen). Sólo agrega; nunca pisa uno escrito."""
    puestos = tenian = faltan = 0
    for a in archivos_de(ficha):
        if a.get("hash"):
            tenian += 1
            continue
        ruta = a.get("ruta")
        p = raiz / ruta if ruta else None
        if not p or not p.exists():
            faltan += 1
            continue
        a["hash"] = md5(p)
        puestos += 1
    return puestos, tenian, faltan


def poner_version_actual(ficha):
    n = 0
    for doc in (ficha.get("documentos") or {}).values():
        vs = [v.get("v") for v in doc.get("versiones", []) if isinstance(v.get("v"), int)]
        if vs and doc.get("version_actual") != max(vs):
            doc["version_actual"] = max(vs)
            n += 1
    return n


def ronda_de(raiz: pathlib.Path, unidad: str):
    """2 si la carpeta de la unidad tiene `Obs/`. Lo dice el disco."""
    if unidad == "cooperativa":
        return 2 if list(raiz.glob("*/Obs")) else 1
    num = unidad.split("-", 1)[1]
    for d in raiz.iterdir():
        if d.is_dir() and d.name.lstrip("0") == num.lstrip("0") and (d / "Obs").is_dir():
            return 2
    return 1


def andamiaje(unidad, paquete, raiz):
    """La ficha vacía, con todo lo que no es extracción."""
    ident = {k: v for k, v in (paquete.get("identificacion") or {}).items()
             if k in IDENT_OK and v is not None}
    if unidad != "cooperativa":
        ident["socio"] = int(unidad.split("-", 1)[1])
    else:
        # Entrada de C15, que cruza los socios del Acta, los del F20 y los que
        # de verdad mandaron recaudos. Sale del inventario de carpetas, no de
        # las fichas: en el flujo acotado a `--unidad cooperativa` todavia no
        # hay ninguna ficha de socio, y una lista vacia ahi diria «miré y no
        # mandó nadie», que es lo contrario de lo que pasa.
        socios = ((paquete.get("inventario") or {}).get("socios")) or None
        if socios:
            ident["socios_con_documentacion"] = sorted(socios)
    return {
        "schema_version": "1.2",
        "tipo": "cooperativa" if unidad == "cooperativa" else "socio",
        "generado": ahora(),
        "actualizado": ahora(),
        "identificacion": ident,
        "estado": {"resultado": "en_analisis", "ronda": ronda_de(raiz, unidad)},
        "documentos": {},
        "controles": {},
        "bitacora": [{"fecha": ahora(), "evento": "analisis_inicial", "por": "automatico"}],
    }


def fundir(unidad, fragmentos, paquete, raiz):
    """(ficha, choques). Un documento lo escribe un solo fragmento.

    Lo que un fragmento trae y a la ficha NO pasa, dicho para que no se lea como
    un descuido —es la clase de cosa que se pierde en silencio—:

    - `diferidos` y `modelo_usado` son estado de PROCESO, no de la ficha, y una
      unidad tiene dos fragmentos con `modelo_usado` distinto. Los leen de los
      fragmentos quien los necesita: `estado-paquete.py` para saber si falta la
      pasada cara, y `derivar-manifiesto.py` para saber quien leyo cada archivo.
    - `sin_clasificar` y `avisos` van al `db/manifiesto.json` que deriva
      `derivar-manifiesto.py`, que es de donde los lee `informe-paquete.py`.
      Duplicarlos en la ficha seria tener dos verdades sobre lo mismo.

    Si algun dia la ficha tiene que valerse sin los fragmentos, esto es lo que
    hay que mudar — y entonces hay que mudarlo, no agregarlo: el que lo lea tiene
    que seguir encontrandolo en un solo lugar.
    """
    ficha = andamiaje(unidad, paquete, raiz)
    de_quien = {}
    choques = []
    for nombre, frag in fragmentos:
        for tipo, doc in (frag.get("documentos") or {}).items():
            if tipo in de_quien:
                choques.append(f"{tipo}: lo escribieron {de_quien[tipo]} y {nombre}")
                continue
            de_quien[tipo] = nombre
            ficha["documentos"][tipo] = doc
        sueltos = frag.get("archivos_sin_ubicar") or []
        if sueltos:
            ficha.setdefault("archivos_sin_ubicar", []).extend(sueltos)
    return ficha, choques


def escribir(p: pathlib.Path, ficha):
    p.write_bytes((json.dumps(ficha, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--unidad", help="sólo esta: cooperativa, socio-43…")
    ap.add_argument("--forzar", action="store_true",
                    help="pisar una ficha que ya tiene controles evaluados")
    ap.add_argument("--rellenar-hash", action="store_true",
                    help="sólo pone los hash que falten en las fichas que ya existen")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    if not db.is_dir():
        sys.exit(f"No hay db/ en {raiz}")
    print(f"{raiz.name}" + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    if args.rellenar_hash:
        tot = tenian_t = faltan_t = 0
        for f in sorted(db.glob("*.json")):
            if f.name in ("paquete.json", "manifiesto.json"):
                continue
            ficha = json.loads(f.read_text(encoding="utf-8"))
            puestos, tenian, faltan = poner_hash(ficha, raiz)
            tot += puestos; tenian_t += tenian; faltan_t += faltan
            if puestos:
                print(f"    {f.name}: +{puestos} hash"
                      + (f", {faltan} archivo(s) que ya no están" if faltan else ""))
                if args.aplicar:
                    escribir(f, ficha)
        print(f"\n  {tot} hash puestos · {tenian_t} ya lo tenían · "
              f"{faltan_t} sin archivo en disco")
        return 0

    ext = db / "extraido"
    if not ext.is_dir():
        sys.exit(f"No hay {ext.relative_to(raiz).as_posix()}: todavía no extrajo nadie")

    val = cargar_validador()
    paquete = json.loads((db / "paquete.json").read_text(encoding="utf-8")) \
        if (db / "paquete.json").exists() else {}
    unidades = [d for d in sorted(ext.iterdir()) if d.is_dir()]
    if args.unidad:
        unidades = [d for d in unidades if d.name == args.unidad]
        if not unidades:
            sys.exit(f"No hay db/extraido/{args.unidad}/")

    fallos = 0
    for d in unidades:
        frags, malos = [], []
        for p_f in sorted(d.glob("*.json")):
            try:
                cont = json.loads(p_f.read_text(encoding="utf-8"))
            except ValueError as e:
                malos.append(f"{p_f.name}: no es JSON válido ({e})")
                continue
            # Un fragmento mal formado no puede voltear la fusión de los otros
            # nueve. Pasó: un agente escribió la lista de documentos pelada, sin
            # el objeto que la envuelve, y el fusionador se caía con
            # AttributeError en vez de decir qué unidad había que rehacer.
            if not isinstance(cont, dict) or not isinstance(cont.get("documentos"), dict):
                forma = type(cont).__name__ if not isinstance(cont, dict) else "objeto sin `documentos`"
                malos.append(f"{p_f.name}: MAL FORMADO — es un {forma}. "
                             f"Hay que volver a leer esa unidad.")
                continue
            frags.append((p_f.stem, cont))
        if malos:
            print(f"    {d.name}: fragmento(s) que no se pueden fundir")
            for m in malos:
                print(f"        {m}")
            fallos += 1
            continue
        if not frags:
            continue
        ficha, choques = fundir(d.name, frags, paquete, raiz)
        if choques:
            print(f"    {d.name}: DOS GRUPOS escribieron el mismo documento")
            for c in choques:
                print(f"        {c}")
            print("        Se difiere el DOCUMENTO, no la página: si una página de")
            print("        un tipo se difiere, el tipo entero se difiere. Dos")
            print("        fragmentos no pueden escribir el mismo documento.")
            fallos += 1
            continue
        puestos, tenian, faltan = poner_hash(ficha, raiz)
        nver = poner_version_actual(ficha)
        destino = db / f"{d.name}.json"

        # Una ficha ya evaluada tiene horas de trabajo adentro: los controles
        # resueltos, lo que cargo la analista, los veredictos a mano. Fundir
        # encima la borraria sin aviso, y nada de eso es regenerable.
        if destino.exists():
            previo = json.loads(destino.read_text(encoding="utf-8"))
            if (previo.get("controles") or {}) and not args.forzar:
                print(f"    {d.name}: YA ESTÁ EVALUADA "
                      f"({len(previo['controles'])} controles resueltos). No se pisa.")
                print(f"        Si de verdad querés rehacerla, pasá --forzar.")
                fallos += 1
                continue
        # Lo que carga un SCRIPT y no un lector —hoy `gapev`, que declara `lee:
        # script`— no viene en ningún fragmento, así que fundir desde los
        # fragmentos lo borraba: cada relectura de una unidad dejaba la ficha sin
        # padrón, en silencio, y los ocho controles que se resuelven contra él sin
        # dato. Pasó al releer el socio 5 de P11. Se conserva lo que estaba.
        if destino.exists():
            try:
                previos = (json.loads(destino.read_text(encoding="utf-8"))
                           .get("documentos") or {})
            except (OSError, ValueError):
                previos = {}
            for tipo, doc in previos.items():
                if ((val.DOCUMENTOS.get(tipo) or {}).get("lee") == "script"
                        and tipo not in ficha["documentos"]):
                    ficha["documentos"][tipo] = doc
        print(f"    {d.name}: {len(frags)} fragmento(s) "
              f"({', '.join(n for n, _ in frags)}) · "
              f"{len(ficha['documentos'])} documento(s) · +{puestos} hash"
              + (f" · {faltan} archivo(s) que no existen" if faltan else ""))
        if not args.aplicar:
            continue
        escribir(destino, ficha)
        problemas, avisos, _ = val.validar(str(destino), solo_extraccion=True)
        if problemas + avisos:
            fallos += 1
            print(f"        ✗ no valida:")
            for x in (problemas + avisos)[:4]:
                print(f"          {x}")
        else:
            print(f"        ✓ {destino.name} pasa --extraccion")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
