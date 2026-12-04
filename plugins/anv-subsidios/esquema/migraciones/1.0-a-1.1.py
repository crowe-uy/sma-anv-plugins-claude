"""1.0 -> 1.1

Dos cambios del esquema, de naturaleza distinta:

1. **`veredicto_analista` en el control** (aditivo, opcional). Registra que la
   analista resolvió a mano un control que la regla no pudo cerrar y que no tiene
   `campo_analista` del cual colgar. Las fichas 1.0 siguen siendo válidas sin él:
   no hay nada que transformar, sólo que registrar el salto de versión.

2. **`archivos_ajenos` -> `archivos_sin_ubicar`** (renombre). El nombre viejo
   quedaba de una versión anterior del esquema y pasaba en silencio, porque el
   esquema admite propiedades extra a propósito. Esto sí es una transformación.
"""
DESDE = "1.0"
HASTA = "1.1"
DESCRIPCION = "veredicto_analista (aditivo) y archivos_ajenos -> archivos_sin_ubicar"


def migrar(ficha):
    cambios = []

    viejo = ficha.pop("archivos_ajenos", None)
    if viejo is not None:
        actual = ficha.get("archivos_sin_ubicar")
        if actual:
            # Las dos claves con contenido: se juntan sin perder nada.
            vistos = {json_key(x) for x in actual}
            sumados = [x for x in viejo if json_key(x) not in vistos]
            actual.extend(sumados)
            cambios.append(
                f"archivos_ajenos fusionado en archivos_sin_ubicar "
                f"({len(sumados)} entrada(s) agregada(s))")
        else:
            ficha["archivos_sin_ubicar"] = viejo if isinstance(viejo, list) else []
            cambios.append("archivos_ajenos renombrado a archivos_sin_ubicar")

    return cambios


def json_key(x):
    """Identidad de una entrada de archivo sin ubicar, para no duplicarla."""
    if isinstance(x, dict):
        return x.get("ruta")
    return str(x)
