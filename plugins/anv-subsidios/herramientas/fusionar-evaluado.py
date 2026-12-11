#!/usr/bin/env python3
"""Junta los veredictos mecánicos y los del agente, y arma `controles`.

Uso:  python fusionar-evaluado.py "<paquete>"
      python fusionar-evaluado.py "<paquete>" --unidad socio-43 --aplicar

Lee `db/evaluado/<unidad>/mecanico.json` (lo escribe `preevaluar.py`) y
`db/evaluado/<unidad>/juicio.json` (lo escribe el agente evaluador), y los funde
en `controles` de la ficha.

**El agente escribe cuatro campos por control**: `estado`, `hallazgo`,
`entradas_resueltas` y, cuando observa, `observacion`. Todo lo demás lo deriva
este script, por el mismo motivo que `fusionar-extraido.py` pone el andamiaje de
la ficha:

  efecto, decide   salen del catálogo, verbatim. Pedírselos al agente es invitar
                   a que discrepen de él, y `validar.py` ya marca cuando pasa.
  confianza        **el mínimo de las confianzas que hay en las rutas de
                   `entradas_resueltas`**, que es lo que el esquema define: «la
                   peor de las confianzas de sus entradas». Medido sobre el
                   socio-49, los agentes viejos la calcularon a mano y la
                   **erraron en 10 de 17 controles**.
  evaluado_en      el documento y la versión que nombran esas mismas rutas.

Y antes de escribir corre un **verificador aritmético**: vuelve a hacer por su
cuenta las cuentas puras —C06, C17, S08— y canta si el agente concluyó otra
cosa. No lo reemplaza; lo contradice en voz alta, que es lo que hace falta para
después promover controles a determinista de a uno y con evidencia.

**Lo que decidió la analista no se pisa.** Un control con su veredicto, con la
observación aceptada, editada, descartada o ya enviada, o con el dato de
GAPEV/SIGB cargado y juzgado, queda como estaba —y si esta vuelta decía otra
cosa, se canta—, salvo `efecto` y `decide`, que son del catálogo y se toman
siempre de ahí. Los `campos_analista` que ya existen en la ficha se conservan:
de `mecanico.json` sólo se toman la etiqueta y el sistema, que son del catálogo.

**Sólo funde un juicio sobre la lectura en que se hizo.** `preevaluar.py` anota
en `mecanico.json` la huella de la lectura que tiene la ficha; si la ficha se
volvió a fundir después, o si el juicio choca con `mecanico.json`, la unidad no
se escribe y hay que evaluarla de nuevo (ver `ronda`, que es lo mismo que mira
`estado-paquete.py`). Lo que funde lo anota en `db/evaluado/<unidad>/fundido.json`.

**Lo que sobra.** El `juicio.json` puede traer `documentos_que_sobran`: papeles
válidos del catálogo que a esa persona no se le piden. Este script los valida
contra la ficha y deja `documentos.<tipo>.apartado` (ver `marcar_sobrantes`);
mover los archivos es de `apartar-sobrantes.py --solo no-pedidos`, después.

Simula por defecto.
"""
import argparse
import datetime
import json
import pathlib
import re
import sys

from comun import (
    TOLERANCIA_COPIA,
    anotar_fundido,
    archivos_de_documento,
    campo_con_trabajo,
    cargar_herramienta,
    con_lo_del_catalogo,
    huella,
    huella_lectura,
    leer_fundido,
    lo_decidio_la_analista,
    ruta_original,
)

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def cargar_validador():
    return cargar_herramienta("validar")


def en_ruta(ficha, ruta, db=None):
    """El valor en una ruta del estilo `documentos.f21.versiones[0].datos.x`.

    Una ruta puede apuntar a OTRA ficha del paquete, con la forma
    `cooperativa.json#documentos.f20.versiones[0].datos.socios`: varios controles
    de socio se resuelven contra el cabezal —S01 cruza contra los socios del Acta
    y del F20— y eso no está dentro de la ficha del socio.

    La notación con `#` está declarada en el protocolo porque antes no lo estaba
    y los agentes la improvisaron de tres formas distintas en la misma corrida:
    `cooperativa.json <ruta>`, `cooperativa.json → <ruta>` y `cooperativa.json` a
    secas. Ninguna de las tres se puede seguir con un script.
    """
    ruta = str(ruta)
    if "#" in ruta:
        otra, _, ruta = ruta.partition("#")
        if db is None:
            return None
        p = pathlib.Path(db) / otra
        if not p.exists():
            return None
        ficha = json.loads(p.read_text(encoding="utf-8"))
    cur = ficha
    for parte in re.findall(r"[^.\[\]]+", str(ruta)):
        if isinstance(cur, list):
            if not parte.isdigit() or int(parte) >= len(cur):
                return None
            cur = cur[int(parte)]
        elif isinstance(cur, dict):
            cur = cur.get(parte)
        else:
            return None
        if cur is None:
            return None
    return cur


def derivar(ctrl, ficha, cat, db=None):
    """efecto, decide, confianza y evaluado_en. Ninguno de los cuatro es un juicio."""
    ctrl["efecto"] = cat.get("efecto")
    ctrl["decide"] = cat.get("decide")

    confs, docs = [], []
    for r in (ctrl.get("entradas_resueltas") or {}).values():
        v = en_ruta(ficha, r, db)
        if isinstance(v, dict) and isinstance(v.get("confianza"), (int, float)):
            confs.append(v["confianza"])
        m = re.match(r"documentos\.([^.\[]+)\.versiones\[(\d+)\]", str(r))
        if m:
            docs.append((m.group(1), int(m.group(2))))

    if confs:
        ctrl["confianza"] = round(min(confs), 4)
    else:
        ctrl.pop("confianza", None)

    if docs:
        # El documento que el catálogo le asigna al control, si resolvió alguna
        # entrada suya; si no, el primero. La versión es el índice + 1, porque
        # `v` arranca en 1 y el índice del array en 0.
        preferido = cat.get("documento")
        elegido = next((d for d in docs if d[0] == preferido), docs[0])
        ctrl["evaluado_en"] = {"documento": elegido[0], "version": elegido[1] + 1}
    else:
        ctrl.pop("evaluado_en", None)
    return ctrl


# --- el verificador aritmético ------------------------------------------------

def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _dato(ficha, doc, campo):
    """El `valor` de un campo, de la primera versión que lo traiga."""
    for v in ((ficha.get("documentos") or {}).get(doc) or {}).get("versiones", []):
        d = (v.get("datos") or {}).get(campo)
        if isinstance(d, dict):
            return d.get("valor")
    return None


def verificar(cid, ficha):
    """(veredicto, por_qué) para los controles que son cuenta pura, o None.

    Sólo tres por ahora, y a propósito: los que no tienen ninguna excepción en
    prosa. S07 tiene la de gastos comunes y S21 la de «$150 a criterio del
    analista», así que no entran hasta que alguien decida cómo se codifican.
    """
    if cid == "C06":                       # el Acta, a lo sumo 60 días
        enc = _dato(ficha, "acta_asamblea", "encabezado")
        fecha = enc.get("fecha") if isinstance(enc, dict) else None
        sol = (ficha.get("identificacion") or {}).get("fecha_solicitud")
        if not (fecha and sol):
            return None
        try:
            d = (datetime.date.fromisoformat(sol) - datetime.date.fromisoformat(fecha)).days
        except ValueError:
            return None
        return ("cumple" if d <= 60 else "observado",
                f"del acta a la solicitud hay {d} día(s) corridos")

    if cid == "C17":                       # los porcentajes suman 100 ± 0,5
        enc = _dato(ficha, "cuadro_division", "encabezado")
        s = _num(enc.get("suma_porcentajes")) if isinstance(enc, dict) else None
        if s is None:
            return None
        return ("cumple" if abs(s - 100) <= 0.5 else "observado",
                f"la suma declarada es {s}: se desvía {round(abs(s - 100), 4)} punto(s)")

    if cid == "S08":                       # egresos <= suma de nominales
        eg = _dato(ficha, "f21", "egresos")
        tot = _num(eg.get("total")) if isinstance(eg, dict) else None
        ing = _dato(ficha, "f21", "ingresos") or []
        noms = [_num(f.get("nominal")) for f in ing if isinstance(f, dict)]
        noms = [x for x in noms if x is not None]
        if tot is None or not noms:
            return None                    # sin nominales, S08 no se resuelve
        return ("cumple" if tot <= sum(noms) else "observado",
                f"egresos {tot} contra nominales {round(sum(noms), 2)}")
    return None


def fundir_campos(previos: dict, nuevos: dict) -> dict:
    """Los `campos_analista` de la ficha, con los que arma `preevaluar.py` sumados.

    Un campo que ya está en la ficha es de la analista: puede tener el valor que
    trajo de GAPEV, si cumple, su comentario, cuándo lo cargó. `mecanico.json`
    copia sólo una parte —y la copia de cuando corrió `preevaluar.py`, que puede
    ser anterior a que ella cargara nada—, así que de ahí se toman la etiqueta y
    el sistema, que salen del catálogo, y nada más.
    """
    campos = {cid: dict(c) for cid, c in (previos or {}).items()}
    for cid, nuevo in (nuevos or {}).items():
        if cid not in campos:
            campos[cid] = dict(nuevo)
            continue
        for clave in ("etiqueta", "sistema"):
            if nuevo.get(clave):
                campos[cid][clave] = nuevo[clave]
    return campos


def _conservado(cid: str, previo: dict, motivo: str, propuesto: str | None) -> str:
    """El renglón que canta un control que no se pisó."""
    linea = f"{cid}: {motivo} — queda «{previo.get('estado')}»"
    if propuesto and propuesto != previo.get("estado"):
        linea += f"; esta vuelta decía «{propuesto}»"
    return linea


def choques_de(mecanico: dict | None, juicio: dict | None, catalogo: dict) -> list[str]:
    """Lo que impide fundir una ronda: un control que resolvieron el script y el
    agente a la vez, o uno que el catálogo no tiene."""
    mec = (mecanico or {}).get("controles") or {}
    jui = (juicio or {}).get("controles") or {}
    solo = set((mecanico or {}).get("solo") or [])
    out = []
    for cid in sorted(set(mec) | set(jui)):
        if solo and cid not in solo:
            continue
        if cid in mec and cid in jui:
            out.append(f"{cid}: lo resolvieron el script y el agente "
                       f"({mec[cid].get('estado')} / {jui[cid].get('estado')}). "
                       f"El agente sólo tiene que tocar los de `para_el_agente`.")
        elif cid not in catalogo:
            out.append(f"{cid}: no existe en el catálogo")
    return out


def _dato_cargado(campo: dict) -> dict:
    """El control que corresponde a un dato que la analista cargó y todavía no juzgó.

    Es lo mismo que deja el visor cuando ella lo carga: revisión humana. No se
    inventa un veredicto; para que lo juzgue el evaluador hay que abrir otra
    ronda.
    """
    valor = campo.get("valor")
    valor = valor if isinstance(valor, str) else json.dumps(valor, ensure_ascii=False)
    return {"estado": "revision_humana",
            "hallazgo": (f"La analista cargó el dato de {campo.get('sistema') or 'otro sistema'}: "
                         f"{valor}. Falta decir si cumple.")}


def fundir(ficha, mecanico, juicio, val, db=None):
    """(controles, campos_analista, choques, discrepancias, conservados).

    `conservados` son los controles que la analista ya decidió y quedaron como
    estaban, con lo que la refundición proponía si era otra cosa.
    """
    controles, discrepancias, conservados = {}, [], []
    choques = choques_de(mecanico, juicio, val.CATALOGO)
    previos = ficha.get("controles") or {}
    campos_previos = ficha.get("campos_analista") or {}
    mec = (mecanico or {}).get("controles") or {}
    jui = (juicio or {}).get("controles") or {}
    # Una ronda `preevaluar.py --solo` abarca sólo esos controles: lo demás de
    # la ficha lo resolvió una ronda anterior y sigue valiendo.
    solo = set((mecanico or {}).get("solo") or [])
    for cid in sorted(set(mec) | set(jui)):
        if (solo and cid not in solo) or (cid in mec and cid in jui) or cid not in val.CATALOGO:
            continue                                    # fuera de la ronda, o un choque
        cat = val.CATALOGO[cid]
        ctrl = dict(mec.get(cid) or jui.get(cid))
        motivo = lo_decidio_la_analista(previos.get(cid), campos_previos.get(cid))
        # Un `pendiente_dato` de `mecanico.json` sobre un dato que la analista
        # ya cargó es de un `preevaluar.py` que corrió antes que ella.
        campo = campos_previos.get(cid)
        mecanico_viejo = (motivo is None and cid in mec and ctrl.get("estado") == "pendiente_dato"
                          and campo_con_trabajo(campo))
        if mecanico_viejo and (previos.get(cid) or {}).get("estado") not in (None, "pendiente_dato"):
            motivo = "la analista ya cargó el dato y `mecanico.json` es de antes"
        elif mecanico_viejo and campo.get("cargado"):
            # Sin control previo que conservar —una refundición con `--forzar`
            # lo descartó—: «falta el dato» al lado de `cargado: true` es falso.
            ctrl = _dato_cargado(campo)
            conservados.append(f"{cid}: `mecanico.json` es de antes de que la analista cargara "
                               f"el dato — queda «revision_humana»; para que lo juzgue el "
                               f"evaluador, otra ronda (preevaluar.py y el agente)")
        if motivo:
            # Pendiente, y necesita un campo nuevo en la ficha: una observación
            # descartada, editada o enviada queda congelada aunque esta vuelta
            # concluya que ahora cumple, y eso hoy sólo se canta por consola.
            # Para que la analista lo vea en el visor hace falta dejar dicho en
            # la ficha qué proponía esta vuelta; se resuelve junto con el visor.
            controles[cid] = con_lo_del_catalogo(previos[cid], cat)
            conservados.append(_conservado(cid, previos[cid], motivo, ctrl.get("estado")))
            continue
        derivar(ctrl, ficha, cat, db)
        v = verificar(cid, ficha)
        if v and ctrl.get("estado") in ("cumple", "observado") and v[0] != ctrl["estado"]:
            discrepancias.append(f"{cid}: el agente dice «{ctrl['estado']}» y la cuenta "
                                 f"da «{v[0]}» — {v[1]}")
        controles[cid] = ctrl
    # Lo que decidió la analista sobre un control que esta vuelta ni trae.
    for cid, c in sorted(previos.items()):
        if cid in controles:
            continue
        motivo = lo_decidio_la_analista(c, campos_previos.get(cid))
        if motivo:
            controles[cid] = con_lo_del_catalogo(c, val.CATALOGO.get(cid))
            conservados.append(_conservado(cid, c, motivo, None))
        elif solo and cid not in solo and cid in val.CATALOGO:
            controles[cid] = con_lo_del_catalogo(c, val.CATALOGO[cid])
    campos = fundir_campos(campos_previos, (mecanico or {}).get("campos_analista") or {})
    return controles, campos, choques, discrepancias, conservados


def derivar_sin_respaldo(db, aplicar, solo=None):
    """Manda a `revision_humana` lo que concluye sobre un dato flojo.

    La regla es del propio proyecto —«una confianza baja no observa»— y hasta
    ahora dependia de que cada agente se acordara. Va en una sola direccion: un
    control concluido pasa a derivar, nunca al reves. Eso le da mas trabajo a la
    analista y le ahorra a la cooperativa una ronda perdida por una observacion
    apoyada en una lectura que nadie pudo sostener.
    """
    UMBRAL = 0.85
    fichas = [f for f in sorted(db.glob("*.json"))
              if f.name not in ("paquete.json", "manifiesto.json")]
    if solo:
        fichas = [f for f in fichas if f.stem == solo]
    n = retiradas = 0
    avisadas = []
    for f in fichas:
        ficha = json.loads(f.read_text(encoding="utf-8"))
        tocado = False
        campos = ficha.get("campos_analista") or {}
        for cid, c in sorted((ficha.get("controles") or {}).items()):
            conf = c.get("confianza")
            if conf is None or conf >= UMBRAL or c.get("estado") not in ("cumple", "observado"):
                continue
            # **Lo enviado no se retira.** Si la observacion ya salio, la
            # cooperativa ya la recibio y esta trabajando en ella: des-hacerla
            # en la ficha no la des-hace en el mundo, y deja el registro
            # diciendo algo que no paso. Queda `observado` con la advertencia.
            enviada = (c.get("observacion") or {}).get("enviada")
            if enviada:
                avisadas.append(f"{f.stem} {cid}: enviada el {enviada} sobre un dato "
                                f"de confianza {conf}. Queda observada.")
                if aplicar:
                    c["hallazgo"] = (
                        (c.get("hallazgo") or "").rstrip() + " "
                        f"[El dato que sostiene esta observacion tiene confianza "
                        f"{conf}, por debajo de {UMBRAL}. La observacion ya se envio "
                        f"el {enviada}, asi que no se retira: hay que mirar la pagina "
                        f"antes de insistir.]").strip()
                    tocado = True
                continue
            # Lo que la analista ya decidió —miró la página, o el sistema— no
            # se manda de vuelta a revisión: la regla existe para que alguien
            # mire, y ya miró.
            motivo = lo_decidio_la_analista(c, campos.get(cid))
            if motivo:
                avisadas.append(f"{f.stem} {cid}: {motivo}, sobre un dato de "
                                f"confianza {conf}. No se toca.")
                continue
            era = c["estado"]
            n += 1
            retiradas += era == "observado"
            print(f"    {f.stem:<14}{cid}: {era} -> revision_humana  (confianza {conf})"
                  + ("   ← se retira una observacion" if era == "observado" else ""))
            if aplicar:
                c["estado"] = "revision_humana"
                c["hallazgo"] = (
                    (c.get("hallazgo") or "").rstrip() + " "
                    f"[Derivado automaticamente: el control concluia «{era}» sobre un "
                    f"dato de confianza {conf}, por debajo del umbral de {UMBRAL}. "
                    f"Hay que mirar la pagina antes de concluir.]").strip()
                if era == "observado":
                    c["observacion"] = None
                tocado = True
        if tocado and aplicar:
            f.write_bytes((json.dumps(ficha, ensure_ascii=False, indent=2) + "\n")
                          .encode("utf-8"))
    print()
    print(f"  {n} control(es) derivados · {retiradas} observacion(es) que no se envian")
    if avisadas:
        print()
        print(f"  {len(avisadas)} control(es) sobre datos flojos que ya decidió la "
              f"analista o cuya observación ya salió. No se retiran:")
        for x in avisadas:
            print(f"      {x}")
    if n and not aplicar:
        print("  Revisá la lista antes de --aplicar: una observación retirada es trabajo "
              "que la cooperativa ya no tiene que hacer, y una que sí debía hacer.")
    return 0


def recalcular(db, val, aplicar, solo=None):
    """Recalcula `confianza` en fichas ya evaluadas, y canta lo que cambia.

    Existe porque los agentes de una sola pasada la escribían a mano y la
    erraron en 419 de 818 controles del corpus, **casi siempre hacia arriba**:
    312 más alta contra 107 más baja. Y 49 cruzan el umbral de 0,85, que es el
    que decide si un control concluye o deriva a la analista. Uno de ellos es
    una observación emitida sobre un dato de confianza 0,62, que es justo lo que
    la regla «confianza baja no observa» existe para impedir.

    Bajar la confianza puede cambiar un veredicto, así que no se hace solo: lista
    primero, y sólo escribe con --aplicar.
    """
    UMBRAL = 0.85
    fichas = [f for f in sorted(db.glob("*.json"))
              if f.name not in ("paquete.json", "manifiesto.json")]
    if solo:
        fichas = [f for f in fichas if f.stem == solo]
    cambios = cruces = 0
    for f in fichas:
        ficha = json.loads(f.read_text(encoding="utf-8"))
        n = 0
        for cid, c in (ficha.get("controles") or {}).items():
            cat = val.CATALOGO.get(cid)
            if not cat:
                continue
            copia = {"entradas_resueltas": c.get("entradas_resueltas") or {}}
            derivar(copia, ficha, cat, db)
            nueva = copia.get("confianza")
            vieja = c.get("confianza")
            if nueva is None or vieja is None or abs(nueva - vieja) < 1e-9:
                continue
            n += 1
            if (vieja >= UMBRAL) != (nueva >= UMBRAL):
                cruces += 1
                print(f"    {f.stem:<14}{cid} ({c.get('estado')}): {vieja} -> {nueva}"
                      f"   CRUZA el umbral")
            if aplicar:
                c["confianza"] = nueva
        cambios += n
        if n and aplicar:
            f.write_bytes((json.dumps(ficha, ensure_ascii=False, indent=2) + "\n")
                          .encode("utf-8"))
    print()
    print(f"  {cambios} confianza(s) distintas del mínimo de sus entradas · "
          f"{cruces} cruzan el umbral de {UMBRAL}")
    if cruces and not aplicar:
        print("  Un cruce puede cambiar el veredicto: mirá la lista antes de --aplicar.")
    return 0


def leer_fragmento(carpeta: pathlib.Path, nombre: str) -> dict | None:
    """`<carpeta>/<nombre>.json` leído, o None si no está."""
    p = carpeta / f"{nombre}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def juicio_de_otra_lectura(db: pathlib.Path, unidad: str, mecanico: dict | None,
                           fundido: dict) -> str | None:
    """Por qué el juicio de la unidad no es de la lectura que tiene la ficha, o None si lo es.

    El juicio no dice sobre qué lectura se hizo —lo escribe un agente, y no se
    le pide—: lo dice la ronda. `preevaluar.py` la abre, anota en
    `mecanico.json` la huella de la lectura (`lectura`) y aparta el juicio de
    una ronda sobre otra lectura, así que el `juicio.json` que queda es de esa.
    """
    de_la_ficha = fundido.get("lectura") or huella_lectura(db, unidad)
    de_la_ronda = (mecanico or {}).get("lectura")
    if de_la_ronda and de_la_ficha:
        if de_la_ronda != de_la_ficha:
            return "el juicio se hizo sobre otra lectura: la ficha se volvió a fundir después"
        return None
    # Una ronda sin huella —de antes de esta versión—: por fecha, con margen.
    frags = list((db / "extraido" / unidad).glob("*.json"))
    p = db / "evaluado" / unidad / "juicio.json"
    if (frags and p.exists()
            and max(f.stat().st_mtime for f in frags) > p.stat().st_mtime + TOLERANCIA_COPIA):
        return "la lectura es más nueva que el juicio"
    return None


def ronda(db: pathlib.Path, unidad: str, val) -> dict:
    """Si el juicio de la unidad se puede fundir sobre la ficha que hay, y si no, por qué.

    `{"juicio": hay juicio.json, "pendiente": no está fundido en la ficha,
    "motivo": por qué no se puede fundir —None si se puede—}`. Es lo que mira
    `estado-paquete.py` para no mandar a fundir algo que este script va a
    rechazar: un rechazo que el estado no conoce es un bucle.
    """
    carpeta = db / "evaluado" / unidad
    out = {"juicio": False, "pendiente": False, "motivo": None}
    try:
        mecanico, juicio = leer_fragmento(carpeta, "mecanico"), leer_fragmento(carpeta, "juicio")
    except ValueError as e:
        return dict(out, juicio=True, pendiente=True, motivo=f"no es JSON válido ({e})")
    if juicio is None:
        return out
    out["juicio"] = True
    fundido = leer_fundido(db, unidad)
    ficha = db / f"{unidad}.json"
    if "juicio" in fundido:
        out["pendiente"] = fundido["juicio"] != huella(juicio)
    else:   # ficha de antes de `fundido.json`: por fecha
        out["pendiente"] = (not ficha.exists()
                            or (carpeta / "juicio.json").stat().st_mtime > ficha.stat().st_mtime)
    choques = choques_de(mecanico, juicio, val.CATALOGO)
    out["motivo"] = (juicio_de_otra_lectura(db, unidad, mecanico, fundido)
                     or (f"el juicio choca con mecanico.json — {choques[0]}"
                         + (f" (y {len(choques) - 1} más)" if len(choques) > 1 else "")
                         if choques else None))
    return out


def marcar_sobrantes(ficha: dict, juicio: dict | None, val) -> tuple[list[str], list[str]]:
    """(marcas puestas, rechazos): aplica `documentos_que_sobran` del juicio a `ficha`, sin escribir a disco.

    Cada renglón es `{documento, motivo, control, archivos?}`. Se rechaza el que
    nombra un documento que la ficha no tiene o sin archivos, un `control` que no
    es del catálogo, un motivo vacío o una ruta que no es de ese documento; los
    otros siguen. La marca queda en `documentos.<tipo>.apartado` con las rutas
    ORIGINALES, y sin `archivos` si alcanzan a todo el documento.
    """
    puestas: list[str] = []
    rechazos: list[str] = []
    for i, x in enumerate((juicio or {}).get("documentos_que_sobran") or []):
        if not isinstance(x, dict):
            rechazos.append(f"documentos_que_sobran[{i}]: no es un objeto")
            continue
        tipo, motivo, control = x.get("documento"), x.get("motivo"), x.get("control")
        doc = (ficha.get("documentos") or {}).get(tipo)
        propios = archivos_de_documento(doc) if isinstance(doc, dict) else []
        pedidos = [ruta_original(r) for r in x.get("archivos") or []]
        if not isinstance(doc, dict):
            rechazos.append(f"{tipo}: la ficha no tiene ese documento")
        elif not propios:
            rechazos.append(f"{tipo}: no tiene archivos que apartar")
        elif not isinstance(motivo, str) or not motivo.strip():
            rechazos.append(f"{tipo}: falta el motivo")
        elif control not in val.CATALOGO:
            rechazos.append(f"{tipo}: «{control}» no es un control del catálogo")
        elif ajenas := [r for r in pedidos if r not in propios]:
            rechazos.append(f"{tipo}: {', '.join(ajenas)} no es archivo de ese documento")
        else:
            marca = {"motivo": motivo.strip(), "control": control}
            if pedidos and set(pedidos) != set(propios):
                marca["archivos"] = sorted(set(pedidos))
            if doc.get("apartado") != marca:
                doc["apartado"] = marca
                puestas.append(f"{tipo}: {marca['motivo']}")
    return puestas, rechazos


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--unidad", help="sólo ésta: cooperativa, socio-43…")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--derivar-sin-respaldo", action="store_true",
                    help="manda a `revision_humana` los controles que concluyen "
                         "sobre un dato por debajo de 0,85")
    ap.add_argument("--recalcular-confianza", action="store_true",
                    help="recalcula `confianza` en fichas YA evaluadas y dice "
                         "cuáles cruzan el umbral de 0,85")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    ev = db / "evaluado"
    # Los dos modos de retrofit trabajan sobre fichas YA evaluadas, que pueden
    # ser de antes de que existiera `db/evaluado/` — los cuatro paquetes viejos
    # lo son. Exigirles esa carpeta los volvía inaplicables justo donde hacen
    # falta.
    retrofit = args.recalcular_confianza or args.derivar_sin_respaldo
    if not ev.is_dir() and not retrofit:
        sys.exit("No hay db/evaluado/: todavía no corrió preevaluar.py")
    val = cargar_validador()
    print(f"{raiz.name}" + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    if args.derivar_sin_respaldo:
        return derivar_sin_respaldo(db, args.aplicar, args.unidad)
    if args.recalcular_confianza:
        return recalcular(db, val, args.aplicar, args.unidad)

    unidades = [d for d in sorted(ev.iterdir()) if d.is_dir()]
    if args.unidad:
        unidades = [d for d in unidades if d.name == args.unidad]
        if not unidades:
            sys.exit(f"No hay db/evaluado/{args.unidad}/")

    fallos = 0
    for d in unidades:
        destino = db / f"{d.name}.json"
        if not destino.exists():
            print(f"    {d.name}: no existe db/{d.name}.json")
            fallos += 1
            continue
        ficha = json.loads(destino.read_text(encoding="utf-8"))
        r = ronda(db, d.name, val)
        if not r["juicio"]:
            print(f"    {d.name}: falta juicio.json — el agente todavía no evaluó")
            fallos += 1
            continue
        # Lo que no se funde, se manda a evaluar de nuevo: lo mismo que dice
        # `estado-paquete.py`, que mira esta misma función. Antes un choque
        # no escribía, el juicio seguía más nuevo que la ficha, y el estado
        # repetía «falta fundir» para siempre.
        if r["motivo"]:
            print(f"    {d.name}: ✗ no se funde: {r['motivo']}.")
            print(f"        Hay que evaluar de nuevo la unidad: preevaluar.py --unidad {d.name} "
                  f"--aplicar, el agente evaluador, y este script.")
            fallos += 1
            continue
        mecanico, juicio = leer_fragmento(d, "mecanico"), leer_fragmento(d, "juicio")

        controles, campos, choques, disc, conservados = fundir(ficha, mecanico, juicio, val, db)

        n_mec = len((mecanico or {}).get("controles") or {})
        solo = (mecanico or {}).get("solo") or []
        if solo:
            print(f"    {d.name}: ronda sólo de {' '.join(solo)} · {len(controles)} control(es) "
                  f"en la ficha; los que la ronda no abarca quedan como estaban")
        else:
            print(f"    {d.name}: {len(controles)} control(es) "
                  f"({n_mec} del script, {len(controles) - n_mec} del agente)")
        if conservados:
            print(f"        {len(conservados)} control(es) que decidió la analista quedan como estaban:")
            for x in conservados:
                print(f"          {x}")
        if disc:
            fallos += 1
            print("        ATENCIÓN: la cuenta no da lo mismo que el agente:")
            for x in disc:
                print(f"          {x}")
        puestas, rechazos = marcar_sobrantes(ficha, juicio, val)
        for x in puestas:
            print(f"        sobra, se aparta después: {x}")
        for x in rechazos:
            fallos += 1
            print(f"        ✗ documentos_que_sobran: {x}")
        if not args.aplicar:
            continue

        ficha["controles"] = controles
        if campos:
            ficha["campos_analista"] = campos
        ficha["actualizado"] = datetime.datetime.now(
            datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        destino.write_bytes((json.dumps(ficha, ensure_ascii=False, indent=2) + "\n")
                            .encode("utf-8"))
        # Qué juicio quedó en la ficha. Una ficha de antes de `fundido.json`
        # estrena el registro con la lectura sobre la que se hizo la ronda.
        lectura = leer_fundido(db, d.name).get("lectura") or (mecanico or {}).get("lectura")
        anotar_fundido(db, d.name, lectura=lectura, juicio=huella(juicio))
        problemas, avisos, _ = val.validar(str(destino))
        if problemas + avisos:
            fallos += 1
            print("        ✗ no pasa --estricto:")
            for x in (problemas + avisos)[:5]:
                print(f"          {x}")
        else:
            print(f"        ✓ {destino.name} pasa --estricto")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
