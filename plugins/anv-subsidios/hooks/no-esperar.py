#!/usr/bin/env python3
"""Bloquea el `sleep` largo en Bash y en PowerShell: esperar no debe consumir turnos.

Lo instala el plugin como hook `PreToolUse` sobre Bash y PowerShell —en Windows
el mismo reloj se escribe `Start-Sleep 590`—. Existe porque la regla
escrita en la skill no alcanzó: una corrida gasto **840,9 M de tokens en 1.723
turnos** y 320 de esos turnos eran `sleep 590` usado como reloj para preguntar
si los subagentes habian terminado. Las notificaciones despiertan la sesion
solas; no hay nada que esperar a mano.

Lo que mide la autopsia de ese transcript, y es la razon de que esto sea un hook
y no un consejo:

    tokens de la sesion        840,9 M     en 1h30
    leidos de cache            838,1 M
    salida                       1,0 M     el 0,12% del costo
    mediana por turno          491,8 k
    turnos de mas de 400k        1.112     el 82% del total
    `sleep 590`                    320
    «Esperando.»                   317

Un turno no cuesta lo que responde: cuesta el contexto entero que arrastra.

**No bloquea todo `sleep`.** Un `sleep 1` despues de levantar un servidor es
plomeria legitima y las pruebas del visor la usan. Lo que se bloquea es el sleep
LARGO, que solo sirve como reloj.
"""
import json
import re
import sys

# Por encima de esto, un sleep no es plomeria: es un reloj.
TOPE_SEGUNDOS = 15

# `sleep 590`, `sleep 0.5`, `sleep 2m`, y las formas compuestas:
#   `sleep 590; cd ...`      `cd x && sleep 300`
SLEEP = re.compile(r"(?:^|[;&|]|\s)sleep\s+(\d+(?:\.\d+)?)\s*([smhd]?)\b",
                   re.IGNORECASE)
FACTOR = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}

# El mismo reloj por la ventana de atras: `python -c "import time;
# time.sleep(600)"`. No se bloquea `time.sleep` dentro de un .py —las pruebas
# del visor lo usan y es plomeria legitima— sino en una linea de comando.
# `::Sleep(` queda afuera: es el de .NET, que va en milisegundos (más abajo).
SLEEP_PY = re.compile(r"-c\b[^\n]*?(?<![:\w])sleep\s*\(\s*(\d+(?:\.\d+)?)",
                      re.IGNORECASE)

# PowerShell: `Start-Sleep 590`, `Start-Sleep -Seconds 590`, `sleep -s 590`,
# `Start-Sleep -Milliseconds 600000` (o `-m`, `-ms`), y el de .NET,
# `[Threading.Thread]::Sleep(600000)`, que cuenta en milisegundos.
START_SLEEP = re.compile(r"(?:^|[;&|({\s])(?:start-sleep|sleep)(?:\s+-(\w+):?)?\s+(\d+(?:\.\d+)?)",
                         re.IGNORECASE)
THREAD_SLEEP = re.compile(r"thread\]::sleep\s*\(\s*(\d+)", re.IGNORECASE)

RAZON = (
    "Un `sleep` de {seg:.0f}s bloqueado por el plugin anv-subsidios.\n"
    "\n"
    "Esperar NO debe consumir turnos. Entre lanzar una tanda de subagentes y "
    "recibir su ultima notificacion: cero llamadas de herramienta y cero "
    "mensajes de texto. Las notificaciones despiertan la sesion solas.\n"
    "\n"
    "Medido sobre la corrida que agoto el limite de la cuenta: 840,9 M de "
    "tokens en 1.723 turnos, mediana de 491,8 k por turno, y 320 de esos "
    "turnos eran exactamente este `sleep` usado como reloj. La salida de toda "
    "la sesion fue el 0,12% del costo: un turno cuesta el contexto que "
    "arrastra, no lo que responde.\n"
    "\n"
    "Si estabas esperando subagentes: no hagas nada, te van a notificar. Si "
    "necesitas esperar a un proceso externo, usa Monitor con una condicion. Si "
    "es plomeria —un servidor que tarda en levantar— un sleep de hasta "
    "{tope}s pasa."
)


def segundos(cmd: str) -> float:
    """El sleep más largo del comando, en segundos; 0 si no hay ninguno."""
    peor = 0.0
    for n, unidad in SLEEP.findall(cmd):
        peor = max(peor, float(n) * FACTOR.get(unidad.lower(), 1))
    for n in SLEEP_PY.findall(cmd):
        peor = max(peor, float(n))
    for parametro, n in START_SLEEP.findall(cmd):
        if parametro.lower().startswith("m"):      # -Milliseconds, -m, -ms
            peor = max(peor, float(n) / 1000)
        elif not parametro or parametro.lower().startswith("s"):
            peor = max(peor, float(n))
    for n in THREAD_SLEEP.findall(cmd):
        peor = max(peor, float(n) / 1000)
    return peor


def main():
    try:
        datos = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0                      # sin entrada legible, no opinamos
    cmd = str(((datos.get("tool_input") or {}).get("command")) or "")
    peor = segundos(cmd)
    if peor <= TOPE_SEGUNDOS:
        return 0                      # que siga el flujo normal de permisos
    json.dump({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": RAZON.format(seg=peor, tope=TOPE_SEGUNDOS),
        }
    }, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
