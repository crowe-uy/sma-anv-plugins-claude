#!/usr/bin/env python3
"""Sirve los paquetes en localhost y abre el visor en el navegador.

Uso:  python abrir-paquete.py "<carpeta de un paquete>"
      python abrir-paquete.py casos              varios paquetes, un solo servidor
      python abrir-paquete.py casos --no-abrir --puerto 8010
      python abrir-paquete.py --detener          corta el que esté corriendo

**El que escribe las fichas es este servidor**, no el navegador. El visor le
manda la ficha por `POST /__guardar` y el archivo aparece en `db/`. Por eso no
pide carpeta, no pide permisos y no descarga nada: da igual cómo esté
configurada la carpeta de descargas de Chrome.

Hacía falta porque la API de archivos del navegador —el otro camino— obliga a
señalar la carpeta a mano, el permiso caduca al recargar, y la llamada tiene que
ser parte del clic. Queda de respaldo para cuando no hay servidor.

Sirve los visores del paquete: `db/index.html` (el vigente) e `index-anterior.html`
(el nuevo). Escriben la misma ficha por el mismo camino, y al abrir se imprimen
las dos direcciones.

Abrir el `index.html` con doble clic lo deja en `file://`: ahí no hay servidor a
quien mandarle nada y el visor sólo puede descargar.

**Se apaga solo cuando no queda nadie mirándolo.** Cada pestaña del visor late
cada pocos segundos; si pasa la gracia sin un solo latido, termina. Un servidor
olvidado seguiría publicando cédulas, sueldos y domicilios en localhost, así que
no se deja a la suerte de que alguien se acuerde de cortarlo.

Y si ya hay uno sirviendo la misma carpeta, **no levanta otro**: abre una
pestaña contra el que está. Si no, cada corrida iría apilando servidores hasta
agotar los puertos.

Escucha sólo en 127.0.0.1: los paquetes no salen de la máquina.
"""
import argparse
import functools
import html
import http.server
import json
import pathlib
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

PUERTO_BASE = 8800
RANGO = 20
# Cada pestaña abierta late cada LATIDO_SEG. Si pasa GRACIA_SEG sin que late
# ninguna, no queda nadie mirando. La gracia tiene que aguantar varios latidos
# perdidos y una recarga, que calla la pestaña un momento.
LATIDO_SEG = 8
GRACIA_SEG = 30
# Lo único que el visor tiene derecho a escribir.
# Los dos visores que genera generar-ficha.py, con cómo se nombran al imprimirlos.
# Rutas relativas a la carpeta del paquete. El vigente vive en `db/` desde 0.8.6.
VISORES = {"db/index.html": "visor", "index-anterior.html": "visor anterior"}


def paquete_de(visor: pathlib.Path) -> pathlib.Path | None:
    """La carpeta del paquete al que pertenece este archivo de visor, o None si no es uno."""
    if visor.name == "index.html" and visor.parent.name == "db":
        return visor.parent.parent
    if visor.name == "index-anterior.html":
        return visor.parent
    return None
NOMBRE_FICHA = re.compile(r"^(cooperativa|socio-\d{1,4})\.json$")


def hay_que_regenerar(visor: pathlib.Path) -> bool:
    """¿El visor quedó más viejo que alguna ficha de su paquete?

    Los dos visores llevan las fichas adentro, copiadas al generarlos. Cuando
    la analista guarda, la ficha del disco cambia y esa copia no: recargar, o
    pasar al otro visor, mostraba lo de antes, y guardar desde ahí pisaba lo
    que acababa de decidir.
    """
    paquete = paquete_de(visor)
    if paquete is None:
        return False
    fichas = list((paquete / "db").glob("*.json"))
    if not fichas:
        return False
    if not visor.exists():
        return True
    return max(f.stat().st_mtime for f in fichas) > visor.stat().st_mtime


def regenerar(carpeta: pathlib.Path) -> None:
    """Vuelve a armar los visores del paquete. Si falla, se sirve el que había."""
    generador = pathlib.Path(__file__).resolve().parent / "generar-ficha.py"
    try:
        r = subprocess.run([sys.executable, str(generador), str(carpeta)], capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"  no pude regenerar el visor de {carpeta.name}: {e}", file=sys.stderr)
        return
    if r.returncode:
        print(f"  no pude regenerar el visor de {carpeta.name}:", file=sys.stderr)
        print(r.stderr.decode("utf-8", "replace")[-600:], file=sys.stderr)


def paquetes_en(raiz: pathlib.Path):
    """Las carpetas servibles, ordenadas. Un paquete tiene db/index.html, index-anterior.html o db/."""
    if any((raiz / v).exists() for v in VISORES) or (raiz / "db").is_dir():
        return [raiz]
    encontrados = []
    for p in sorted(q for v in VISORES for q in raiz.rglob(v)):
        paquete = paquete_de(p)
        if paquete is not None and paquete not in encontrados:
            encontrados.append(paquete)
    return sorted(encontrados)


def direcciones(base: str, carpeta: pathlib.Path) -> list[tuple[str, str]]:
    """Las direcciones de los visores que existen en `carpeta`: [(rótulo, url)]."""
    base = base.rstrip("/") + "/"
    return [(rotulo, base + nombre) for nombre, rotulo in VISORES.items() if (carpeta / nombre).exists()]


def consultar(puerto, ruta="/__quien", metodo="GET", timeout=0.4):
    """Le pregunta a un posible servidor nuestro. None si no es o no está."""
    req = urllib.request.Request(f"http://127.0.0.1:{puerto}{ruta}", method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        return None


def buscar_nuestro(base=None):
    """(puerto, info) del servidor nuestro que ya esté corriendo, si lo hay."""
    for p in range(PUERTO_BASE, PUERTO_BASE + RANGO):
        info = consultar(p)
        if info and info.get("app") == "anv-abrir-paquete":
            if base is None or info.get("base") == str(base):
                return p, info
    return None, None


def puerto_libre(preferido):
    for p in range(preferido, preferido + RANGO):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    return None


def indice(raiz, paqs):
    filas = []
    for p in paqs:
        rel = p.relative_to(raiz).as_posix()
        fichas = len(list((p / "db").glob("*.json"))) if (p / "db").is_dir() else 0
        enlaces = " · ".join(
            f'<a href="{urllib.parse.quote(rel)}/{nombre}">{html.escape(rotulo)}</a>'
            for nombre, rotulo in VISORES.items() if (p / nombre).exists())
        filas.append(
            f'<li><strong>{html.escape(p.name)}</strong>'
            f'<span>{enlaces} · {html.escape(rel)} · {fichas} ficha(s)</span></li>')
    return f"""<!doctype html><meta charset="utf-8">
<title>Paquetes</title>
<style>
 body{{font:15px/1.5 system-ui,sans-serif;max-width:760px;margin:48px auto;padding:0 20px;
   color:#1a1a1a;background:#faf9f7}}
 h1{{font-size:19px;margin:0 0 4px}}
 p.sub{{color:#6b6b6b;font-size:13px;margin:0 0 26px}}
 ul{{list-style:none;padding:0}}
 li{{padding:11px 0;border-bottom:1px solid #e6e3df;display:flex;
   justify-content:space-between;align-items:baseline;gap:16px}}
 a{{color:#1a1a1a;font-weight:600;text-decoration:none}}
 a:hover{{text-decoration:underline}}
 span{{color:#6b6b6b;font-size:12.5px;text-align:right}}
 .nota{{margin-top:28px;padding:11px 13px;border-left:3px solid #b45309;
   background:#fdf4e7;font-size:13px}}
</style>
<h1>Paquetes de subsidio</h1>
<p class="sub">Servidos desde esta máquina para que el visor pueda guardar en disco.</p>
<ul>{''.join(filas)}</ul>
<p class="nota">«Guardar ficha» escribe directo en la <strong>db</strong> del paquete:
no pide carpeta ni descarga nada, porque el archivo lo escribe este servidor.
Cuando no quede ninguna pestaña abierta, se apaga solo.</p>
"""


class Vida:
    """Si queda alguien mirando, y qué hacer cuando no.

    **Por latido, no por contar aperturas y cierres.** Llevar la cuenta de
    pestañas abiertas parecía lo natural y resultó frágil: `pagehide` dispara
    también al navegar y al entrar al bfcache, de modo que una pestaña que
    seguía viva mandaba su cierre y el servidor se apagaba con la analista
    delante. Un latido no tiene ese problema: cada pestaña avisa que sigue ahí
    cada `LATIDO_SEG`, y si durante `gracia` no late ninguna, no hay nadie.
    Se autocorrige —un aviso perdido se recupera al siguiente— y no depende de
    que los eventos lleguen en orden ni de que lleguen todos.
    """

    def __init__(self, apagar, gracia=GRACIA_SEG):
        self.gracia = gracia
        self.ultimo = None          # None = nadie latió nunca todavía
        self.apagar = apagar
        self.lock = threading.Lock()
        self.hilo = threading.Thread(target=self._vigilar, daemon=True)
        self.hilo.start()

    def latio(self):
        with self.lock:
            self.ultimo = time.monotonic()

    @property
    def silencio(self):
        """Segundos desde el último latido; None si nunca hubo ninguno."""
        with self.lock:
            return None if self.ultimo is None else time.monotonic() - self.ultimo

    def _vigilar(self):
        while True:
            time.sleep(min(2.0, max(0.2, self.gracia / 4)))
            s = self.silencio
            # Nunca latió nadie: puede ser --no-abrir, y apagarlo sería
            # cortarle el servidor a quien todavía no abrió el navegador.
            if s is not None and s > self.gracia:
                print("\n  no quedan pestañas abiertas — apagando")
                self.apagar()
                return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ruta", nargs="?", help="un paquete, o una carpeta que contenga varios")
    ap.add_argument("--puerto", type=int, default=PUERTO_BASE)
    ap.add_argument("--no-abrir", action="store_true")
    ap.add_argument("--gracia", type=float, default=GRACIA_SEG,
                    help="segundos sin un solo latido para concluir que no mira nadie")
    ap.add_argument("--detener", action="store_true",
                    help="corta el servidor que esté corriendo y sale")
    args = ap.parse_args()

    if args.detener:
        puerto, info = buscar_nuestro()
        if not puerto:
            print("  no hay ningún servidor nuestro corriendo")
            return 0
        consultar(puerto, "/__apagar", "POST")
        print(f"  cortado el de :{puerto}  ({info.get('base')})")
        return 0

    if not args.ruta:
        ap.error("falta la carpeta (o usá --detener)")

    raiz = pathlib.Path(args.ruta).resolve()
    if not raiz.is_dir():
        sys.exit(f"No existe la carpeta: {raiz}")

    paqs = paquetes_en(raiz)
    if not paqs:
        sys.exit(f"No encontré ningún visor bajo {raiz}.\n"
                 f"Generalo primero:  python generar-ficha.py \"<paquete>\"")

    unico = len(paqs) == 1 and paqs[0] == raiz
    html_indice = None if unico else indice(raiz, paqs)

    # Si ya hay uno sirviendo esta misma carpeta, se reusa. Levantar otro sólo
    # agrega un puerto más que alguien va a olvidar.
    ya, info = buscar_nuestro(raiz)
    if ya:
        url = f"http://localhost:{ya}/" + ("db/index.html" if unico else "")
        print(f"  ya hay un servidor para esta carpeta en :{ya}")
        for rotulo, dir_ in (direcciones(f"http://localhost:{ya}", raiz) if unico else [("paquetes", url)]):
            print(f"  {rotulo}: {dir_}")
        if not args.no_abrir:
            webbrowser.open(url)
        return 0

    puerto = puerto_libre(args.puerto)
    if puerto is None:
        otros, _ = buscar_nuestro()
        extra = (f"\n  Hay uno nuestro en :{otros} — cortalo con --detener"
                 if otros else "")
        sys.exit(f"No encontré un puerto libre entre {args.puerto} y "
                 f"{args.puerto + RANGO - 1}.{extra}")

    servidor = None
    vida = None
    # Identidad de ESTA corrida. Una pestaña de un servidor anterior apunta al
    # mismo puerto: sin esto, al cerrarse apagaba al que estuviera en su lugar.
    sesion = secrets.token_hex(8)

    def destino_ficha(ruta_rel):
        """La ruta absoluta donde va una ficha, o None si no es aceptable.

        El visor manda una ruta relativa a la raíz servida. Acá se la trata como
        lo que es —texto que llega por la red— y se la acota a lo único que el
        visor tiene por qué escribir: `<paquete>/db/cooperativa.json` o
        `<paquete>/db/socio-NN.json`, dentro de la raíz, en una `db` que ya
        exista. Nada de `..`, nada de rutas absolutas, nada de crear carpetas.
        """
        if not ruta_rel or not isinstance(ruta_rel, str):
            return None
        if "\\" in ruta_rel or ruta_rel.startswith("/"):
            return None
        partes = ruta_rel.split("/")
        if len(partes) < 2 or any(p in ("", ".", "..") for p in partes):
            return None
        if partes[-2] != "db" or not NOMBRE_FICHA.match(partes[-1]):
            return None
        try:
            d = (raiz / ruta_rel).resolve()
            d.relative_to(raiz)
        except (ValueError, OSError):
            return None
        return d if d.parent.is_dir() else None

    class Handler(http.server.SimpleHTTPRequestHandler):
        def _json(self, obj, estado=200):
            cuerpo = json.dumps(obj).encode("utf-8")
            self.send_response(estado)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def guess_type(self, path):
            # SimpleHTTPRequestHandler manda text/html sin charset, y ahi el
            # navegador cae al encoding del sistema (windows-1252 aca) y
            # rompe cada acento del visor. La plantilla ya declara el meta,
            # pero la cabecera tiene prioridad sobre el meta: hay que mandarla.
            tipo = super().guess_type(path)
            if tipo in ("text/html", "text/plain", "application/json"):
                return tipo + "; charset=utf-8"
            return tipo

        def end_headers(self):
            # El visor se regenera seguido y las fichas cambian al guardar. Sin
            # esto Chrome servía de caché un index.html viejo y uno quedaba
            # depurando una versión que ya no existe en disco. Los .jpg sí se
            # cachean: son los que pesan y no cambian nunca.
            if not self.path.lower().endswith((".jpg", ".jpeg", ".png", ".pdf")):
                self.send_header("Cache-Control", "no-store, must-revalidate")
            super().end_headers()

        def do_GET(self):
            if self.path == "/__quien":
                return self._json({"app": "anv-abrir-paquete", "base": str(raiz),
                                   "paquetes": len(paqs), "sesion": sesion,
                                   "latido": LATIDO_SEG,
                                   "silencio": vida.silencio})
            if html_indice and self.path in ("/", "/index.html"):
                cuerpo = html_indice.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)
                return
            pedido = pathlib.Path(self.translate_path(self.path.split("?")[0]))
            if paquete_de(pedido) is not None and hay_que_regenerar(pedido):
                regenerar(paquete_de(pedido))
            super().do_GET()

        def _mia(self):
            """¿El aviso viene de una página que sirvió esta corrida?"""
            q = urllib.parse.urlparse(self.path).query
            return urllib.parse.parse_qs(q).get("s", [None])[0] == sesion

        def _guardar(self):
            """Escribe una ficha que manda el visor.

            Esto es lo que saca de la ecuación al selector de carpeta: el
            servidor ya sabe dónde vive el paquete, así que la analista no
            tiene que señalárselo ni darle permiso a nadie.

            El identificador de sesión hace de llave: otra página del navegador
            puede mandar un POST a localhost, pero no puede leer `/__quien`
            —CORS le bloquea la respuesta— así que no tiene de dónde sacarlo.
            """
            if not self._mia():
                return self._json({"ok": False,
                                   "motivo": "sin el identificador de esta sesión"}, 403)
            try:
                largo = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                largo = 0
            if not 0 < largo <= 16_000_000:
                return self._json({"ok": False, "motivo": "cuerpo vacío o enorme"}, 413)
            try:
                pedido = json.loads(self.rfile.read(largo).decode("utf-8"))
                contenido = pedido["contenido"]
                json.loads(contenido)      # que lo que se escribe sea JSON válido
            except (ValueError, KeyError, TypeError, UnicodeDecodeError) as e:
                return self._json({"ok": False, "motivo": f"no es JSON: {e}"}, 400)

            d = destino_ficha(pedido.get("ruta"))
            if d is None:
                return self._json(
                    {"ok": False,
                     "motivo": f"ruta no aceptable: {pedido.get('ruta')!r}. "
                               f"Tiene que ser <paquete>/db/socio-NN.json"}, 400)
            try:
                # Por un archivo temporal y reemplazo: si algo falla a mitad de
                # la escritura, la ficha anterior queda intacta en vez de
                # truncada. Son horas de análisis.
                tmp = d.with_suffix(".json.tmp")
                # write_bytes y no write_text: en Windows el modo texto traduce
                # \n a \r\n, y el servidor terminaba reescribiendo todas las
                # líneas de la ficha aunque no hubiera cambiado nada.
                tmp.write_bytes(contenido.encode("utf-8"))
                tmp.replace(d)
            except OSError as e:
                return self._json({"ok": False, "motivo": f"no se pudo escribir: {e}"}, 500)
            print(f"  guardado {d.relative_to(raiz).as_posix()}")
            return self._json({"ok": True, "escrito": d.relative_to(raiz).as_posix()})

        def do_POST(self):
            ruta = urllib.parse.urlparse(self.path).path
            if ruta == "/__vivo":
                # Una pestaña de un servidor anterior apunta a este mismo
                # puerto: su latido no cuenta como que alguien mira ESTE.
                if not self._mia():
                    return self._json({"ok": False, "motivo": "otra sesion"})
                vida.latio()
                return self._json({"ok": True})
            if ruta == "/__guardar":
                return self._guardar()
            if self.path == "/__apagar":
                self._json({"ok": True})
                threading.Thread(target=servidor.shutdown, daemon=True).start()
                return
            self.send_error(404)

        def log_message(self, *a):
            pass          # el log de cada .jpg no aporta nada

    handler = functools.partial(Handler, directory=str(raiz))
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", puerto), handler)
    vida = Vida(lambda: threading.Thread(target=servidor.shutdown, daemon=True).start(),
                gracia=args.gracia)
    url = f"http://localhost:{puerto}/" + ("db/index.html" if unico else "")

    print(f"{len(paqs)} paquete(s) desde {raiz}")
    for p in paqs:
        print(f"    {p.relative_to(raiz).as_posix() or p.name}")
    print()
    for rotulo, dir_ in (direcciones(f"http://localhost:{puerto}", raiz) if unico else [("paquetes", url)]):
        print(f"  {rotulo}: {dir_}")
    print()
    print("  Los dos escriben la misma ficha en la `db` del paquete: lo que decidas en")
    print("  uno lo ves en el otro al recargar. Guardan solos, sin pedir carpeta.")
    print()
    print("  Se apaga solo al cerrar la última pestaña. Ctrl+C también.")

    if not args.no_abrir:
        threading.Timer(0.4, webbrowser.open, [url]).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\n  cortado")
        servidor.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
