# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Está escrito en castellano porque todo lo demás lo está: el código, los
comentarios, los prompts de los agentes y las observaciones que lee una persona.

## Qué es este repositorio

El marketplace **`anv`**, con un plugin: **`anv-subsidios`** — las herramientas
con que los analistas de la ANV revisan los recaudos que mandan las cooperativas
de vivienda para el **subsidio a la cuota**. La versión vigente la dice
`plugins/anv-subsidios/.claude-plugin/plugin.json`, no este archivo.

Entra la carpeta que llegó por correo; sale el papel de trabajo:

```
la carpeta del paquete  →  leer cada página  →  resolver los controles  →  index.html
                           qué documento es      contra el catálogo        lo abre y lo
                           y qué dice                                      edita la analista
```

> **El plugin propone; el analista decide.** Nada se le manda a una cooperativa
> sin que una persona lo haya leído. Donde el criterio admite juicio, la
> herramienta lo señala en vez de resolverlo.

Para instalar y para el detalle de cada carpeta están `README.md` (raíz) y
`plugins/anv-subsidios/README.md`. Acá va lo que no se deduce leyéndolos.

## Dónde se edita

**El plugin se edita acá, en `plugins/anv-subsidios/`.** Ya no hay una copia
aparte en `~/.claude/skills/`: el repo es la única fuente, y cada cambio va en
su rama.

| ruta | qué es | ¿git? |
|---|---|---|
| `plugins/anv-subsidios/` | el plugin: **donde se edita** | sí |
| `tests/` | los tests, con datos sintéticos o anonimizados | sí |
| `anv-subsidios/casos/`, `anv-subsidios/relevamiento/` | los datos de trabajo: paquetes reales y el procedimiento de la ANV | **no, a propósito** |

El ciclo completo:

```bash
# 1 · editar en plugins/anv-subsidios/, en una rama

# 2 · probar el plugin sin instalarlo
claude --plugin-dir ./plugins/anv-subsidios

# 3 · los tres chequeos, antes de cada commit
python -m pytest
python -m ruff check .
python publicar.py            # la guarda: que no salga un dato de nadie

# 4 · al cerrar una versión: fijarla, validar, commitear, taguear
python publicar.py --version 0.7.0
claude plugin validate --strict ./plugins/anv-subsidios
git add -A && git commit && claude plugin tag --push
```

`publicar.py` no copia ni borra nada: revisa el plugin y los tests archivo por
archivo y se planta si encuentra una cédula, un correo, una ruta de caso o un
nombre del corpus.

**Python**: cada cambio de comportamiento lleva su test. Los scripts de
`herramientas/` tienen guión en el nombre, así que se cargan entre sí con
`comun.cargar_herramienta("estado-paquete")`. Lo que `ruff` encontró en los
scripts viejos está listado en `pyproject.toml`: quien toca un script lo limpia
y lo saca de esa lista.

El catálogo **viaja con el plugin**: ajustar un criterio es publicar una versión
nueva, y los analistas la reciben con `claude plugin update`. Así nadie trabaja
con criterios distintos sin enterarse.

## Comandos

Dos convenciones valen para casi todas las herramientas: **el primer argumento
es la carpeta del paquete**, y **simulan por defecto — escriben sólo con
`--aplicar`**. Se invocan con `python` pelado (no `py`), que es como las llaman
las skills.

```bash
P="plugins/anv-subsidios/herramientas"
C="anv-subsidios/casos/<AÑO-MES>/<COOPERATIVA (DEPTO)>"   # un paquete del corpus

# Qué falta hacer. El ÚNICO lugar que lo decide: el estado se deriva del disco,
# así que un corte de sesión no pierde el progreso. Imprime un renglón `siguiente:`.
python "$P/estado-paquete.py" "$C"
python "$P/estado-paquete.py" "$C" --json       # para que lo lea una skill
python "$P/estado-paquete.py" "$C" --liberar    # soltar el candado db/.sesion

# Dejar un paquete listo ANTES de gastar un token: renderiza los PDF sin .jpg,
# busca duplicados por MD5, detecta anotaciones, escribe db/paquete.json. La
# fecha, el mes y el régimen los toma de la planilla de SIGB si está; la línea
# de comandos manda sobre ella.
python "$P/preparar-paquete.py" "$C" --aplicar
python "$P/preparar-paquete.py" "$C" --fecha-solicitud 2026-11-20 --mes-carga 2026-12 --aplicar
python "$P/preparar-paquete.py" "$C" --rehacer --aplicar   # archiva en db/anterior-<sello>/

# Sacar del paquete lo que no es parte del análisis: duplicados exactos (antes de
# leer), hojas en blanco (después de derivar-manifiesto) y lo que el evaluador
# marcó como «no se le pide a esa persona» (después de fusionar-evaluado, antes
# del visor). Mueve a `Fuera del
# análisis/` sin borrar ni pisar, y deja el registro ahí mismo. Imprime el resumen
# que la skill le pasa a la analista.
python "$P/apartar-sobrantes.py" "$C" --aplicar --solo duplicados
python "$P/apartar-sobrantes.py" "$C" --aplicar --solo en-blanco
python "$P/apartar-sobrantes.py" "$C" --aplicar --solo no-pedidos
python "$P/apartar-sobrantes.py" "$C" --aplicar --devolver "95/archivo-0003.jpg"   # o --devolver-todo

# La compuerta entre extraer y evaluar: ¿alcanzan los datos? Distingue el hueco
# real —el documento está y le falta el campo— de la ausencia, que es respuesta.
python "$P/cobertura-datos.py" "$C" --detalle

# Validar. Sin argumentos valida el ejemplo. --estricto exige el vocabulario del
# diccionario; --extraccion es para una ficha o fragmento a mitad de camino, con
# los controles todavía vacíos; --avisos (alias -v) imprime las notas.
# Conoce los cuatro esquemas, así que el glob entero del `db/` sale limpio.
python "$P/validar.py" --estricto "$C/db/"*.json
python "$P/validar.py" --extraccion "$C/db/extraido/socio-NN/lectura.json"

# Armar y abrir el visor. El servidor es QUIEN ESCRIBE las fichas (POST
# /__guardar): con doble clic (file://) no hay servidor y sólo puede descargar.
python "$P/generar-ficha.py" "$C"
python "$P/generar-ficha.py" "$C" --anonimizar --salida /tmp/ejemplo.html
python "$P/abrir-paquete.py" "$C"          # también acepta la carpeta madre
python "$P/abrir-paquete.py" --detener

# Medir una regresión: compara dos fichas POR JUICIO, no por texto, porque la
# extracción no es determinista.
python "$P/comparar-fichas.py" referencia.json nueva.json

# Migrar fichas viejas al esquema vigente. Migra FICHAS: lo que en `db/` tiene
# esquema propio —paquete, manifiesto, gapev— lo saltea y lo dice.
python "$P/migrar.py" --simular "$C/db/"*.json
python "$P/migrar.py" --todas            # las que encuentre bajo el cwd
```

El pipeline completo —`preparar` → `apartar-sobrantes --solo duplicados` → lector → diferidos → `fusionar-extraido` →
`cargar-gapev` → `cargar-sigb` → `normalizar-vocabulario` → `derivar-manifiesto` →
`apartar-sobrantes --solo en-blanco` → `cobertura-datos` → `preevaluar` → evaluador → `fusionar-evaluado` →
`apartar-sobrantes --solo no-pedidos` → `generar-ficha`— **no se corre a mano**: lo orquesta la skill
`analizar-paquete`, que sabe el orden y lanza los agentes en tandas. Correr un
paso suelto sirve para depurar, no para analizar.

**`cargar-gapev.py` va después de fundir, siempre.** En un análisis de cero el
paso de preparar corre antes de que exista ninguna ficha, así que el padrón no
tiene dónde cargarse y se saltea entero: los ocho controles que se resuelven
contra él —C03, C04, C05, C10, C18, S05, S09, S10— quedan sin dato. Es el orden
que fijó 0.6.2 después de que el padrón se perdiera en tres lugares distintos.
**`cargar-sigb.py` va justo después, por lo mismo**: pone la planilla de SIGB
(`documentos.sigb`) en las fichas, y sin eso C11, C19, S03 y S30 le piden a la
analista lo que ella ya escribió ahí. Sin planilla no hace nada, y esos cuatro
siguen con su `campo_analista` como antes.

## Cómo está armado el análisis

- **`leer → evaluar`, y la frontera es el punto del diseño.** El evaluador
  **nunca vuelve a abrir un documento**: resuelve los controles leyendo lo que
  extrajo el lector. Por eso, cuando un control sale mal, casi siempre es porque
  faltó guardar un dato — no porque alguien razonara mal.
- **El estado vive en el disco, no en el contexto de nadie.** `estado-paquete.py`
  es el único que decide qué sigue. De ahí sale que todo sea **reanudable**:
  volver a pedirlo continúa donde estaba, no empieza de nuevo.
- **Nada que pueda decidir un script llega a un agente.** El ruteo de modelos
  sale de la tabla `modelos` de `documentos.yml`; el andamiaje de las fichas y
  los MD5 los ponen los fusionadores; `preevaluar.py` resuelve los controles que
  no necesitan juicio; y `efecto`, `decide`, `confianza` y `evaluado_en` los
  **deriva `fusionar-evaluado.py`** — cuando los calculaban los agentes, la
  `confianza` salía mal en 419 de 818 controles.
- **Un lector mira una unidad, no el paquete.** Una página con visión cuesta del
  orden de 3,4k tokens: un paquete de 285 páginas no entra en una ventana. Por
  eso se reparte por socio, y `derivar-manifiesto.py` chequea al final lo que un
  fragmento no puede ver solo: que ninguna página del **disco** quede sin
  nombrar, que ninguna se lea dos veces, que dos no sean la misma byte a byte.
- **Primero el cabezal de la cooperativa**, siempre. Fija `fecha_solicitud`, que
  es la referencia de todos los controles de ventana, y el `regimen`, que decide
  C16–C20. Medido sobre 34 socios: mientras la fecha fue un supuesto, S28 quedó
  en revisión humana en 23 casos, S23 en 19 y S17 en 18.
- **La fecha, el mes y el régimen salen de la planilla de SIGB**, que la
  analista deja en la raíz del paquete (la plantilla es
  `plugins/anv-subsidios/plantillas/Planilla Sigb.xlsx`). `preparar-paquete.py`
  los toma antes de leer nada, así que el régimen ya está cuando se evalúa: en
  el primer análisis real llegó tarde y el Cuadro de División salió «no aplica».
  Sin planilla, la fecha y el mes se le piden a ella y el régimen lo fija el F20.

Lo que queda en la carpeta del paquete:

| | |
|---|---|
| `Abrir visor.cmd` | lo único que la analista abre: doble clic, y levanta el visor guardando |
| `db/index.html` | el visor: lo que lee y edita la analista. Va adentro de `db/` para que no lo abran con doble clic, que no guarda. Sale de `plantilla-nueva.html`. El de antes de 0.8.0 (`plantilla.html`) se genera a pedido, con `--visor ambos`, como `index-anterior.html` |
| `db/paquete.json` | identificación e inventario del paquete |
| `db/manifiesto.json` | qué documento es cada página — **derivado**, no lo escribe un agente |
| `db/cooperativa.json`, `db/socio-NN.json` | las fichas: datos y controles, con su evidencia |
| `db/extraido/<unidad>/lectura.json`, `diferidos.json` | lo que escribió el lector |
| `db/evaluado/<unidad>/mecanico.json`, `juicio.json` | lo del script y lo del evaluador, antes de fundirse |
| `db/.sesion` | el candado: una sola sesión por paquete |
| `Fuera del análisis/` | lo que no es parte del análisis —duplicados exactos, hojas en blanco, papeles que no son ningún documento del catálogo y documentos válidos que a esa persona no se le piden (los marca el evaluador con `documentos.<tipo>.apartado`; las rutas de la ficha pasan a apuntar acá)—, con su ruta original adentro. Con `LEEME.txt` y `apartados.json`: el registro **no va en `db/`**. No es área de lectura: ningún contador la mira (`comun.en_area_de_lectura`) y el visor no la muestra |

El padrón de GAPEV **no queda en el `db/`**: se parsea a un tempdir y lo que
sobrevive es `documentos.gapev` adentro de cada ficha. El `db/gapev.json` que
tienen cuatro paquetes del corpus es de la convención vieja — `cargar-gapev.py`
lo sigue leyendo si está, pero el pipeline ya no lo escribe.

`<unidad>` es literalmente `cooperativa` o `socio-NN`. Y **toda ruta de archivo
dentro de una ficha es relativa a la raíz del paquete** (`43/Socio_43-0003.jpg`),
porque así las escribe el lector y así las resuelve el visor, que sabe volver
a la raíz desde `db/`: una ruta relativa al socio da un enlace roto.

## El catálogo es la autoridad

`catalogo/controles.yml` (56 controles: C01–C25 de cooperativa, S01–S31 de
socio) y `catalogo/documentos.yml` (29 documentos, con el tipo y el vocabulario
cerrado de cada columna) son **la fuente de verdad**. Todo lo demás deriva de
ahí, incluido este archivo.

Quién debe qué también está ahí, como dato y no como prosa: el bloque
`exigibilidad` de `documentos.yml` dice qué documento se le exige a cada
integrante según su situación —y quién observa que falte—, y cada control
declara qué documentos `requiere` para evaluarse y a quién le `cede_a` una falta
que vería también, para que salga una sola observación. Desde el 11/12/2026 `preevaluar.py`
decide con dos cosas de eso: el `requiere` de cada control (sin el documento, el control
queda `no_exigible` en vez de ir al agente) y quién observa que falte el F21 (un socio
sin F21 no se sigue analizando). El resto de la tabla sólo lo chequean
`validar.py` y `tests/test_catalogo.py`.

La jerarquía, tal como la dice el contrato del evaluador: **la ficha para los
datos, el catálogo para los criterios, el prompt para nada de eso.** Un criterio
se cambia en el YAML, nunca en un prompt ni en un resumen de documentación.

Los comentarios del catálogo son load-bearing, no decoración: el bloque
`RIESGOS CONOCIDOS` del encabezado y los `nota:` por control son el registro de
qué corrigió una analista y por qué. No se borran ni se "limpian".

## Datos personales

`anv-subsidios/casos/` son **paquetes de subsidio reales**: cédulas, recibos de
sueldo, historias laborales de BPS, domicilios y composición del núcleo familiar
de gente identificable. Son el banco de pruebas y **no salen de este disco**.

En la práctica:

- No copiar una cédula, un nombre, un correo ni una ruta de caso a un archivo
  versionado — ni siquiera dentro de un comentario o un ejemplo.
- **Tampoco el nombre de una cooperativa.** Cooperativa más número de socio
  señala un caso. En todo lo versionado los paquetes del corpus se nombran
  `P1`, `P2`…; cuál es cuál lo dice `anv-subsidios/casos/CLAVES-paquetes.md`,
  que no entra a git. Vale también para los mensajes de commit.
- No pegar nada de ahí en un servicio externo ni publicarlo en un artifact.
- **Los resultados también se quedan ahí**: `db/` —con el visor adentro— e `informe.md`
  viven dentro de la carpeta del paquete y no suben al repositorio.
- Para mostrar un caso afuera: `generar-ficha.py --anonimizar`, que enmascara
  cédulas, RUC, correos, nombres, empleadores y domicilios, también dentro del
  texto libre. Así se produjo `referencia/ejemplo-socio.json`, que sí viaja.

Las barreras automáticas son dos: el `.gitignore` (bloquea `casos/` y todo
formato binario) y la guarda de `publicar.py`, que revisa archivo por archivo y
**no publica nada** si encuentra una cédula que no sea sintética, un correo, una
ruta de caso real o un nombre que también esté en el corpus.

## Lo que cuesta un turno

Está medido, y gobierna cómo se trabaja acá. Un turno cuesta el contexto entero
que arrastra, no lo que responde: con un contexto grande son ~500k tokens haga
lo que haga.

1. **Esperar no consume turnos.** Entre lanzar una tanda de subagentes y recibir
   la última notificación no va ninguna llamada: las notificaciones despiertan
   la sesión solas. Una corrida gastó ~640 turnos en `sleep 590` y en escribir
   «Esperando.». Hay un hook `PreToolUse` (`hooks/no-esperar.py`) que **bloquea**
   cualquier `sleep` —o `Start-Sleep` en PowerShell— de más de 15 s, porque la
   regla escrita no alcanzó.
2. **Agrupá las llamadas independientes en un turno.** Medido: 582 llamadas en
   582 turnos, ni una agrupada, con ~514k de costo fijo cada uno.
3. **No arrastres lo que no vas a volver a leer.** Un informe de subagente queda
   en el contexto para siempre. Por eso los agentes de este plugin devuelven
   **una línea** —`listo`, o `no pude — <qué pasó>`— y todo lo que encontraron va
   a la ficha, de donde `informe-paquete.py` lo lee cuando hace falta.

Un subagente se mide distinto, porque arranca limpio: `minutos ≈ tokens de
salida / 5.500`. Y el **`effort` se declara en el contrato de cada agente**, no
se hereda del orquestador: `lector` va en `high` porque medido contra `medium`
la cobertura cayó de 80,6% a 70,6%; `evaluador` va en `high` por decisión,
porque ahí se define si un socio queda observado, y una observación de más le
cuesta a la cooperativa un mes de cuota sin subsidio.

## Convenciones

- **Castellano rioplatense en todo**: código, comentarios, docstrings, docs,
  prompts y observaciones. Las observaciones son el producto y van en el
  registro de las plantillas del Gestor.
- **Commits**: el asunto dice *la decisión*, no el archivo tocado — «El
  evaluador se queda en `high` por decisión, no por pendiente». El cuerpo lleva
  el porqué y el número que lo respalda. Un cambio de versión va adelante:
  «anv-subsidios 0.5.0: …». **No hay CHANGELOG**: el log es el changelog.
- `instalar.ps1` tiene que seguir siendo **UTF-8 con BOM** (ver `a9ecb85`).
## Cambiar el esquema obliga a escribir una migración

No es estilo, es mecánico: **la versión vigente del esquema de ficha ES el
`HASTA` de la última migración** de `esquema/migraciones/`, y `cargar()` se
planta si la cadena tiene un salto o una bifurcación. La versión no está escrita
en ningún otro lado, a propósito, así que **sin migración nueva la versión no se
mueve** — y las fichas que un analista ya tiene en su disco quedan a la deriva
del esquema nuevo sin que nada lo diga. Ese drift silencioso es exactamente lo
que `migrar.py` existe para evitar: un analista que volvió a abrir un paquete de
hace dos meses tiene que poder seguir trabajándolo.

Una migración es `esquema/migraciones/<desde>-a-<hasta>.py` y declara `DESDE`,
`HASTA`, `DESCRIPCION` y `migrar(ficha) -> [cambios]`.

- **Un cambio aditivo también lleva la suya**, con `migrar()` devolviendo `[]`:
  no hay nada que transformar, pero el salto queda registrado. El molde es
  `1.1-a-1.2.py`, que agregó `corroborado` y no toca ningún dato.
- Migraciones de verdad —con cuerpo— hacen falta cuando algo se renombra, se
  mueve, cambia de tipo o cambia de significado.
- Lo que una migración **no** puede hacer es resolver un control nuevo del
  catálogo: eso no es transformar un dato, es evaluarlo. El visor lo muestra sin
  evaluar y lo resuelve la analista. Por eso **un control nuevo no es un cambio
  de esquema** y no lleva migración.
- `migrar.py` migra **fichas**. Lo demás que vive en `db/` —`paquete.json`,
  `manifiesto.json`, `gapev.json`— tiene esquema propio con la versión clavada
  en `1.0`: el script los saltea por nombre, igual que `validar.py`.

## Dónde está cada cosa

Rutas relativas a `plugins/anv-subsidios/`.

| la pregunta | el archivo |
|---|---|
| qué exige un control, y por qué quedó así | `catalogo/controles.yml` |
| qué campos tiene un documento, de qué tipo, y con qué modelo se lee | `catalogo/documentos.yml` |
| qué se le exige a cada integrante según su situación, y quién observa que falte | `exigibilidad` en `catalogo/documentos.yml` |
| qué lee un agente antes de abrir un documento | `protocolo.md` |
| la forma de la ficha, y las cinco decisiones de fondo | `referencia/ficha-json.md`, `esquema/ficha.schema.json` |
| qué significa el aviso que tiró un script | `referencia/senales.md` |
| cómo trabaja la analista en el visor | `referencia/leer-el-visor.md` (el anterior: `leer-el-visor-anterior.md`) |
| por qué la confianza vive en el dato y no en el documento | `referencia/confiabilidad-extraccion.md` |
| una ficha entera, anonimizada | `referencia/ejemplo-socio.json` |
| la planilla de SIGB que completa la analista | `plantillas/Planilla Sigb.xlsx` (la lee `parsear-sigb.py`) |
| los cuatro calculadores de subsidio (2222–2225), vacíos, y su huella | `plantillas/calculadores/<código>.xlsx` y `huellas.json`. Salen de los que manda la ANV pasados por `herramientas/limpiar-plantilla.py`; `huella_plantilla.py` verifica que una plantilla siga siendo la misma (`exigir("2223")` se planta si cambió) |
| la UR y la CBA, línea de indigencia y de pobreza, mes a mes | `catalogo/indices.yml`, que **no se edita a mano**: lo regenera `herramientas/actualizar-indices.py` desde `UR.xls` y `CBA_LP_LI_2017.xls`; se consulta con `herramientas/indices.py` (`ur(mes)`, `cba`, `li`, `lp`), que falla si el mes no está. Las dudas abiertas están en su encabezado |
| el procedimiento original de la ANV | `anv-subsidios/relevamiento/` (fuera de git) |

**Cada mes, quien publica** baja los dos `.xls` de la ANV y corre
`python plugins/anv-subsidios/herramientas/actualizar-indices.py "<UR.xls>" "<CBA_LP_LI_2017.xls>"`
—simula; con `--aplicar` escribe—. Es de mantenimiento: lee `.xls` con `xlrd`,
que no está en `requirements.txt` a propósito. **Cuando la ANV cambie una
plantilla**: `python plugins/anv-subsidios/herramientas/limpiar-plantilla.py "<carpeta>" --aplicar`
(vacía las celdas de entrada, saca quién la editó y la impresora, y recalcula la
huella). Antes de commitear, abrirla en Excel: una plantilla que Excel «repara»
al abrir está rota, y `publicar.py` rechaza cualquiera con metadatos de una
persona o con una cédula sin puntos en una celda.

## Deriva conocida

Cosas que la documentación dice y el catálogo contradice. **Gana el catálogo.**

- **S31 está en el catálogo pero no en ninguna ficha.** Ninguna de las 21 fichas
  de socio del corpus lo evalúa: son anteriores a 0.5.0, que lo agregó. Donde sí
  aparece —los `index.html`— es como catálogo embebido, no como control
  resuelto. Sigue `a_validar`, igual que C21–C25.
- Los docstrings de `herramientas/*.py` muestran rutas del árbol de desarrollo
  viejo (`analisis/`, `diseno/`, `visor/`). Esas rutas ya no existen: todo vive
  en `herramientas/`.
- Hay paquetes en `casos/` con fragmentos anteriores a 0.3.0 —`opus.json` y
  `sonnet.json` en vez de `lectura.json`, y un `db/manifiesto/<unidad>.json` por
  unidad—. Lo que consuma esas rutas tiene que tolerar las dos formas.
- `catalogo/` y `referencia/` citan archivos que no viajan con el plugin
  (`registro-validacion-2026-11-27.md`, `hallazgos-*.md`): quedaron en la
  máquina donde se desarrolla.
- Hay paquetes del corpus con `db/gapev.json` y `db/manifiesto/<unidad>.json`,
  de convenciones que el pipeline ya no escribe. Se leen, no se generan.
