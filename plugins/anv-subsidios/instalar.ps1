#Requires -Version 5.1
<#
.SYNOPSIS
    Deja la máquina lista para correr el plugin anv-subsidios: Python y las tres
    dependencias que importan las herramientas.

.DESCRIPTION
    El plugin no trae Python. Sus herramientas sí importan tres paquetes que
    Python no incluye -PyYAML, jsonschema y PyMuPDF-, y la primera que falte
    corta el análisis en la primera corrida, con un ModuleNotFoundError que no
    dice qué hacer. Esto lo resuelve de una vez y lo verifica.

    Lo que garantiza, y es el detalle que importa: que funcione el comando
    `python` pelado. Las skills del plugin invocan `python "<plugin>/..."`, no
    el lanzador `py`, así que un Python instalado pero fuera del PATH deja todo
    roto igual.

    No toca ningún paquete de ningún socio: instala y verifica, nada más.

.PARAMETER Verificar
    Sólo diagnostica: dice qué hay y qué falta, sin instalar. Es el modo para
    revisar la máquina de un analista sin cambiarle nada.

.PARAMETER Proxy
    http://host:puerto - si la red de la oficina sale por proxy y pip no llega
    a PyPI sin él.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File instalar.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File instalar.ps1 -Verificar
#>
[CmdletBinding()]
param(
    [switch] $Verificar,
    [string] $Proxy
)

$ErrorActionPreference = 'Stop'

# El piso lo fijan las dependencias, no el código: las herramientas no usan
# nada posterior a 3.8. PyMuPDF y jsonschema piden 3.9.
$PISO       = [Version] '3.9'
$WINGET_ID  = 'Python.Python.3.13'
$REQUISITOS = Join-Path $PSScriptRoot 'requirements.txt'

# Los acentos: Windows PowerShell lee un .ps1 en UTF-8 sólo si tiene BOM (este
# lo tiene), y la consola los muestra bien sólo si su codepage es UTF-8.
#
# Y NO se usa el guión largo en este archivo, ni acá ni en un string. En UTF-8
# son los bytes E2 80 94; leídos como CP1252 -que es lo que hace PS 5.1 si el
# BOM se pierde- el 94 queda convertido en comilla tipográfica derecha, y
# PowerShell acepta esas comillas como delimitador de string. Un solo guión
# largo dentro de un string abre un string fantasma y el parseo se desarma:
# pasó, y el error salía 70 renglones más abajo del carácter culpable.
# Las vocales acentuadas no tienen ese problema: mal decodificadas quedan feas,
# pero no rompen nada. El BOM se pierde con sólo abrir el archivo en un editor
# que guarde en UTF-8 pelado, así que el script no puede depender de él.
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }

function Titulo($t) { Write-Host ""; Write-Host $t -ForegroundColor Cyan }
function Bien($t)   { Write-Host "  ok     $t" -ForegroundColor Green }
function Mal($t)    { Write-Host "  falla  $t" -ForegroundColor Red }
function Aviso($t)  { Write-Host "  aviso  $t" -ForegroundColor Yellow }
function Dato($t)   { Write-Host "         $t" -ForegroundColor DarkGray }

function Refrescar-Path {
    # winget escribe el PATH en el registro, pero esta sesión ya arrancó con el
    # PATH viejo: sin esto, el Python que acabamos de instalar no se ve hasta
    # abrir otra terminal.
    $maquina = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $usuario = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = ($maquina, $usuario | Where-Object { $_ }) -join ';'
}

function Version-De($exe) {
    # $null si no arranca, si no es Python, o si es el stub de la Microsoft
    # Store: ese existe, está en el PATH, y lo único que hace es abrir la
    # tienda. Correrlo es la única forma de distinguirlo.
    try { $salida = & $exe -V } catch { return $null }
    if ($LASTEXITCODE -ne 0) { return $null }
    $m = [regex]::Match([string]$salida, 'Python (\d+)\.(\d+)\.(\d+)')
    if (-not $m.Success) { return $null }
    return [Version] ("{0}.{1}.{2}" -f $m.Groups[1].Value, $m.Groups[2].Value, $m.Groups[3].Value)
}

function Candidatos {
    # En el orden en que los encontraría quien escribe `python` en una terminal,
    # y después el que sólo conoce el lanzador `py`.
    $rutas = New-Object System.Collections.ArrayList
    foreach ($nombre in @('python', 'python3')) {
        try { $cmds = @(Get-Command $nombre -All -ErrorAction Stop) } catch { $cmds = @() }
        foreach ($c in $cmds) { if ($c.Source) { [void] $rutas.Add($c.Source) } }
    }
    try {
        $py = Get-Command 'py' -ErrorAction Stop
        $ruta = & $py.Source -3 -c "import sys; print(sys.executable)"
        if ($LASTEXITCODE -eq 0 -and $ruta) { [void] $rutas.Add(([string]$ruta).Trim()) }
    } catch { }
    return ($rutas | Select-Object -Unique)
}

function Elegir-Python {
    foreach ($exe in Candidatos) {
        $v = Version-De $exe
        if ($v -and $v -ge $PISO) {
            return [pscustomobject] @{ Exe = $exe; Version = $v }
        }
        if ($v) {
            Aviso "$exe es Python $v y el piso es $PISO"
        } elseif ($exe -like '*\WindowsApps\*') {
            Aviso "$exe es el stub de la Microsoft Store, no un Python"
        }
    }
    return $null
}

function Instalar-Python {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Mal "no hay Python y tampoco winget para instalarlo"
        Dato "Instalalo a mano desde https://www.python.org/downloads/windows/"
        Dato "y en el instalador marcá «Add python.exe to PATH»."
        return $null
    }
    Write-Host "  instalando $WINGET_ID con winget (puede tardar unos minutos)..."
    # Primero por usuario, que no pide administrador. Si el paquete no lo
    # soporta, se reintenta sin --scope.
    & winget install --id $WINGET_ID --source winget --scope user --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        Aviso "la instalación por usuario falló; reintento sin --scope"
        & winget install --id $WINGET_ID --source winget --accept-package-agreements --accept-source-agreements
    }
    if ($LASTEXITCODE -ne 0) {
        Mal "winget terminó con código $LASTEXITCODE"
        return $null
    }
    Refrescar-Path
    return (Elegir-Python)
}

# ---------------------------------------------------------------------------

Write-Host ""
Write-Host "ANV - subsidio a la cuota - dependencias del plugin" -ForegroundColor White
if ($Verificar) { Dato "modo verificación: no se instala nada" }

if (-not (Test-Path $REQUISITOS)) {
    Mal "no encuentro requirements.txt junto a este script"
    Dato "Esperaba: $REQUISITOS"
    Dato "Corré el script desde la carpeta del plugin, sin moverlo de ahí."
    exit 1
}

Titulo "1 · Python"
$python = Elegir-Python
if (-not $python) {
    if ($Verificar) {
        Mal "no hay un Python $PISO o mayor en esta máquina"
        exit 1
    }
    $python = Instalar-Python
    if (-not $python) { exit 1 }
}
Bien "Python $($python.Version)"
Dato $python.Exe

# Lo que de verdad necesitan las skills: `python` pelado, no `py`.
$enPath = $false
try {
    $cmd = Get-Command python -ErrorAction Stop
    $v = Version-De $cmd.Source
    if ($v -and $v -ge $PISO) { $enPath = $true }
} catch { }
if ($enPath) {
    Bien "el comando «python» resuelve a un Python usable"
} else {
    Mal "«python» no resuelve en el PATH, y las skills lo invocan así"
    Dato "Reinstalá Python marcando «Add python.exe to PATH», o agregá a mano"
    Dato (Split-Path $python.Exe)
    Dato "y su carpeta Scripts al PATH del usuario. Después abrí otra terminal."
    exit 1
}

Titulo "2 · pip"
& $python.Exe -m pip --version
if ($LASTEXITCODE -ne 0) {
    if ($Verificar) { Mal "este Python no tiene pip"; exit 1 }
    Aviso "no hay pip: lo instalo con ensurepip"
    & $python.Exe -m ensurepip --upgrade
    if ($LASTEXITCODE -ne 0) { Mal "ensurepip falló con código $LASTEXITCODE"; exit 1 }
}
Bien "pip disponible"

Titulo "3 · PyYAML, jsonschema, PyMuPDF"
if ($Verificar) {
    Dato "no se instala (modo verificación); sólo se comprueba lo que ya hay"
} else {
    $argumentos = @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', $REQUISITOS)
    if ($Proxy) { $argumentos += @('--proxy', $Proxy) }
    & $python.Exe $argumentos
    if ($LASTEXITCODE -ne 0) {
        Mal "pip terminó con código $LASTEXITCODE"
        Dato "Si fue por la red: pedí a sistemas el proxy de la oficina y pasalo"
        Dato "con -Proxy http://host:puerto. No desactives la verificación TLS."
        exit 1
    }
}

# Una sola importación de las tres: si falla, el traceback nombra la que falta,
# que es justo el dato que uno quiere ver. Por eso no se silencia.
& $python.Exe -c "import yaml, jsonschema, pymupdf"
if ($LASTEXITCODE -ne 0) {
    Mal "alguna de las tres no se puede importar (ver el traceback de arriba)"
    exit 1
}
$versiones = & $python.Exe -c "import importlib.metadata as md; print(' · '.join(p + ' ' + md.version(p) for p in ('PyYAML','jsonschema','pymupdf')))"
Bien "las tres importan"
Dato (([string] $versiones).Trim())

Titulo "4 · Claude Code"
if (Get-Command claude -ErrorAction SilentlyContinue) {
    Bien "el comando «claude» está en el PATH"
    Write-Host ""
    Write-Host "  Si todavía no está instalado el plugin, son dos comandos:" -ForegroundColor White
    # El atajo `owner/repo` lo clona por SSH y en una máquina sin clave ni
    # known_hosts falla con «Host key verification failed». Probado: con la
    # URL HTTPS clona sin credenciales, porque el repo es público.
    Dato "claude plugin marketplace add https://github.com/crowe-uy/sma-anv-plugins-claude.git"
    Dato "claude plugin install anv-subsidios@anv"
    Write-Host ""
    Dato "y después, cada vez que haya criterios nuevos:"
    Dato "claude plugin update anv-subsidios"
} else {
    Aviso "no encuentro el comando «claude»"
    Dato "El plugin corre dentro de Claude Code: instalalo primero."
}

Write-Host ""
Write-Host "  Listo." -ForegroundColor Green
Write-Host ""
exit 0
