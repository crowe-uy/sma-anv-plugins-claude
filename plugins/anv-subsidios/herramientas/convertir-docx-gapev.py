#!/usr/bin/env python3
"""El padrón de GAPEV que llegó como Word con capturas: lo parte y lo rotula.

Uso:  python analisis/convertir-docx-gapev.py "<paquete>"
      python analisis/convertir-docx-gapev.py "<paquete>" --aplicar

`parsear-gapev.py` lee el PDF que GAPEV imprime, que trae capa de texto. Pero un
paquete del corpus trajo el padrón de otra forma: un `.docx` que tipeó la analista con
**33 capturas de pantalla pegadas**. Ahí no hay tabla que transcribir — el padrón está
en los píxeles — y en esta máquina no hay OCR. Así que esto hace la mitad que SÍ es
determinista, y deja la otra para una lectura con visión:

- **el cabezal sale del texto**, sin gastar nada: fin de actuación de las autoridades,
  vigencia del certificado de regularidad y régimen están tipeados en el Word;
- **las capturas se rotulan por posición**, y el rótulo es lo que después permite leer
  cada tira sabiendo de qué socio es.

Por qué el rótulo posicional es confiable, y cómo se verifica solo: el `.docx` trae las
etiquetas `Socio NN:` en el texto, en orden, y las imágenes intercaladas. En el caso del
corpus son **31 etiquetas, 31 socios en el inventario del paquete, los mismos números y
en el mismo orden**, y 33 imágenes = 1 cabezal + 1 consejo directivo + 31 socios. Este
script **exige** que esas tres cosas cuadren; si no, no escribe nada y dice qué no cerró.

Verificado a mano antes de escribirlo, que es lo único que lo sostiene de verdad: la
primera tira declara tres cédulas y un titular, y el F21 del primer socio del inventario
declara **las mismas tres cédulas y el mismo titular**. La captura por sí sola no sirve
para verificar: **no trae el número de socio**, sólo la tabla de integrantes.

Simula por defecto.
"""
import argparse
import json
import pathlib
import re
import sys
import zipfile

DESTINO = "db/gapev-fuente"

# Lo que el Word tipeó a mano y que no necesita visión. Son los tres datos de
# cabezal que `cargar-gapev.py` consume: C03 (fin de actuación de las autoridades)
# y C04 (vigencia del certificado de regularidad), más el régimen.
CABEZAL = [
    ("fin_autoridades", re.compile(r"Fin de Actuaci[oó]n de las Autoridades\s*:?\s*"
                                   r"(\d{1,2}/\d{1,2}/\d{2,4})", re.I)),
    ("regularidad_valido_hasta", re.compile(r"\bCR\s*:?\s*(\d{1,2}/\d{1,2}/\d{2,4})", re.I)),
    ("regimen", re.compile(r"R[eé]gimen\s*:?\s*(\w+)", re.I)),
]


def leer_docx(docx: pathlib.Path):
    """(texto plano, [nombre de imagen en orden de aparición])."""
    z = zipfile.ZipFile(docx)
    rels = dict(re.findall(r'Id="(rId\d+)"[^>]*Target="media/([^"]+)"',
                           z.read("word/_rels/document.xml.rels").decode("utf-8")))
    doc = z.read("word/document.xml").decode("utf-8")
    texto = " ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", doc))
    imagenes, vistas = [], set()
    for m in re.finditer(r'r:embed="(rId\d+)"', doc):
        nombre = rels.get(m.group(1))
        # Word puede referenciar la misma imagen dos veces; la posición que vale
        # es la primera.
        if nombre and nombre not in vistas:
            vistas.add(nombre)
            imagenes.append(nombre)
    return texto, imagenes, z


def socios_del_texto(texto):
    """Los `Socio NN:` en orden de aparición, sin repetir."""
    out = []
    for n in re.findall(r"Socio\s*(\d{1,3})\s*:", texto):
        n = int(n)
        if n not in out:
            out.append(n)
    return out


def cabezal_del_texto(texto):
    out = {}
    for clave, rx in CABEZAL:
        m = rx.search(texto)
        if m:
            out[clave] = m.group(1)
    return out


def convertir(raiz: pathlib.Path, aplicar: bool):
    """(plan, problemas). `plan` es [(imagen, nombre de salida, socio|None)]."""
    raiz = pathlib.Path(raiz)
    docxs = [p for p in sorted(raiz.glob("*.docx")) if "gapev" in p.name.lower()]
    if not docxs:
        return [], [], {}
    docx = docxs[0]

    texto, imagenes, z = leer_docx(docx)
    etiquetas = socios_del_texto(texto)

    inv = {}
    pq = raiz / "db" / "paquete.json"
    if pq.exists():
        try:
            inv = (json.loads(pq.read_text(encoding="utf-8")).get("inventario") or {})
        except (OSError, ValueError):
            inv = {}
    socios = inv.get("socios") or []

    problemas = []
    if not socios:
        problemas.append("no hay `inventario.socios` en db/paquete.json: corré primero "
                         "preparar-paquete.py --aplicar, que es contra lo que se verifica "
                         "el rótulo")
    elif etiquetas != socios:
        faltan = sorted(set(socios) - set(etiquetas))
        sobran = sorted(set(etiquetas) - set(socios))
        problemas.append(
            f"las etiquetas `Socio NN:` del Word no son las del inventario del paquete. "
            f"Word: {len(etiquetas)}, inventario: {len(socios)}."
            + (f" En el inventario y no en el Word: {faltan}." if faltan else "")
            + (f" En el Word y no en el inventario: {sobran}." if sobran else "")
            + (" Mismos números pero en otro orden." if not faltan and not sobran else ""))
    if socios and len(imagenes) != 2 + len(socios):
        problemas.append(
            f"hay {len(imagenes)} imágenes y se esperaban {2 + len(socios)} "
            f"(1 cabezal + 1 consejo directivo + {len(socios)} socios). El rótulo es "
            f"POSICIONAL: si la cuenta no cierra, no se puede saber qué tira es de quién.")
    if problemas:
        return [], problemas, {}

    plan = [(imagenes[0], "padron-cabezal.png", None),
            (imagenes[1], "padron-consejo.png", None)]
    for i, s in enumerate(socios):
        plan.append((imagenes[i + 2], f"padron-socio-{s}.png", s))

    indice = {
        "fuente": docx.name,
        "cabezal_del_texto": cabezal_del_texto(texto),
        "imagenes": [{"archivo": nombre, "socio": s} for _, nombre, s in plan],
        "nota": "El rótulo es POSICIONAL: las etiquetas `Socio NN:` del Word y los "
                "socios del inventario coinciden en número y orden, y las imágenes son "
                "2 + la cantidad de socios. Las capturas NO traen el número de socio: "
                "si alguien duda, se verifica cruzando las cédulas de una tira contra "
                "el F21 de ese socio.",
    }

    if aplicar:
        destino = raiz / DESTINO
        destino.mkdir(parents=True, exist_ok=True)
        for origen, nombre, _ in plan:
            (destino / nombre).write_bytes(z.read("word/media/" + origen))
        (destino / "padron-indice.json").write_text(
            json.dumps(indice, ensure_ascii=False, indent=2), encoding="utf-8")
    z.close()
    return plan, [], indice


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    if not raiz.is_dir():
        sys.exit(f"No existe {raiz}")
    print(f"{raiz.name}" + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    plan, problemas, indice = convertir(raiz, args.aplicar)
    if problemas:
        for x in problemas:
            print(f"  ✗ {x}")
        print("\n  No se escribe nada: un rótulo que no se puede verificar es peor que "
              "ninguno.")
        return 1
    if not plan:
        print("  no hay un .docx de GAPEV en este paquete")
        return 0

    verbo = "escritas" if args.aplicar else "se escribirían"
    print(f"  {len(plan)} captura(s) {verbo} en {DESTINO}/")
    cab = indice.get("cabezal_del_texto") or {}
    if cab:
        print("  del texto del Word, sin gastar una lectura: "
              + " · ".join(f"{k}={v}" for k, v in cab.items()))
    print(f"  {sum(1 for _, _, s in plan if s is not None)} tira(s) de socio, rotuladas "
          f"por posición y verificadas contra el inventario")
    if not args.aplicar:
        return 0
    print(f"\n  Lo que falta es la lectura: las tiras son capturas, así que el padrón "
          f"sale\n  con visión. Escribirlo con la forma que espera `cargar-gapev.py` "
          f"—`padron`\n  por socio, con sus integrantes— y validar cada cédula con su "
          f"dígito\n  verificador, que es un juez independiente de la lectura.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
