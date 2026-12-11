# Marketplace ANV — herramientas de Claude Code

Herramientas para los **analistas de la ANV** que revisan la documentación que
mandan las cooperativas de vivienda para el **subsidio a la cuota**. Lee los
documentos del paquete, resuelve los controles del catálogo y deja armado el
papel de trabajo.

> **El plugin propone; el analista decide.** Nada se le manda a una cooperativa
> sin que una persona lo haya leído. Donde el criterio admite juicio, la
> herramienta lo señala en vez de resolverlo.

Hoy el marketplace trae un plugin: **`anv-subsidios`**.

---

## Cómo se instala

El plugin corre dentro de **Claude Code**, así que eso va primero. El
repositorio es **privado**: hace falta acceso de GitHub a `crowe-uy`.

```bash
claude plugin marketplace add crowe-uy/sma-anv-plugins-claude
claude plugin install anv-subsidios@anv
```

Dentro de una sesión de Claude Code es lo mismo con `/plugin marketplace add …`
y `/plugin install …`. Para actualizar más adelante:

```bash
claude plugin marketplace update anv
claude plugin update anv-subsidios
```

(`anv` es el nombre del marketplace; `anv-subsidios`, el del plugin.)

## Qué necesita la máquina

Python 3 y tres paquetes que Python no trae. El plugin incluye un instalador que
lo deja listo y lo verifica, en la carpeta donde quedó instalado:

```powershell
powershell -ExecutionPolicy Bypass -File instalar.ps1
powershell -ExecutionPolicy Bypass -File instalar.ps1 -Verificar   # sólo diagnostica
```

Instala Python si falta, comprueba lo que de verdad importa —que el comando
`python` pelado resuelva, porque así lo invocan las skills— y pone las tres
dependencias. `-Verificar` no toca nada: sirve para revisar la máquina de un
analista y decir qué falta. Si la oficina sale por proxy,
`-Proxy http://host:puerto`.

A mano es lo mismo:

```bash
python -m pip install -r requirements.txt
```

| | para qué |
|---|---|
| `PyYAML` | leer el catálogo de documentos y controles |
| `jsonschema` | validar las fichas contra el esquema |
| `PyMuPDF` | convertir a imagen los paquetes que llegan sólo en PDF, y leer las anotaciones |
| Chrome o Edge | abrir el visor |

El piso es **Python 3.9** —lo fijan las dependencias, no el código— y está
probado sobre 3.14. `requirements.txt` dice qué versión se usó de cada una.

Dos cosas opcionales:

- **`pdftotext`** (de poppler) lo usa una sola herramienta, la que lee el padrón
  de GAPEV, y les sirve a los lectores cuando un PDF trae capa de texto. Sin él
  todo lo demás funciona.
- **Node** no hace falta: se usa sólo para la batería de pruebas del visor, que
  no está en este repositorio (ver *Si querés modificarlo*).

## Qué hay en cada carpeta

En la raíz:

| | |
|---|---|
| `.claude-plugin/marketplace.json` | la lista de plugins que publica este marketplace |
| `plugins/anv-subsidios/` | el plugin |
| `publicar.py` | la guarda de datos personales: revisa el plugin y los tests archivo por archivo antes de cada commit |
| `tests/`, `pyproject.toml` | los tests (`python -m pytest`) y la configuración del linter (`python -m ruff check .`) |

Y dentro del plugin:

| | |
|---|---|
| `catalogo/` | **la fuente de verdad.** `documentos.yml` dice qué documentos existen, qué campos tiene cada uno y qué se le exige a cada integrante según su situación; `controles.yml`, los 56 controles (C01–C25 de cooperativa, S01–S31 de socio) con su criterio, el texto de la observación, qué documentos requiere cada uno y a quién le cede una falta que ven dos |
| `esquema/` | la forma de la ficha, y las migraciones para llevar una ficha vieja a la versión vigente |
| `herramientas/` | los scripts: preparar el paquete, decir qué falta, armar y abrir el visor, validar |
| `skills/` | las tres formas de pedir el trabajo: `analizar-paquete`, `revisar-cooperativa`, `revisar-socio` |
| `agents/` | los lectores especializados en que se reparte el trabajo |
| `protocolo.md` | las reglas que lee cada agente antes de abrir un documento |
| `referencia/` | **`leer-el-visor.md`** (el instructivo de la analista), la forma de la ficha, el criterio de confianza y un ejemplo anonimizado |
| `hooks/` | los frenos: cosas que el plugin no deja hacer, como esperar en vacío |
| `instalar.ps1`, `requirements.txt` | dejar la máquina lista, y la lista de dependencias con el por qué de cada una |

El catálogo **viaja con el plugin**: ajustar un criterio es publicar una versión
nueva, y los analistas la reciben con `claude plugin update`. Así nadie trabaja
con criterios distintos sin enterarse.

## Cómo funciona

Entra la carpeta que llegó por correo. Sale el papel de trabajo.

```
la carpeta que llegó  →  leer cada página  →  resolver los controles  →  index.html
                         qué documento es      contra el catálogo        lo abre la
                         y qué dice                                      analista
```

Se pide en castellano, sobre la carpeta de un paquete: *«analizá este paquete»*,
*«revisá el cabezal de la cooperativa»*, *«revisá el socio 43»*.

Va en etapas por una razón práctica: un paquete puede tener cientos de páginas
escaneadas y leerlas todas de una no entra en una sola pasada. Así que el
trabajo se reparte por socio, y lo que se leyó queda guardado.

De eso salen dos propiedades que conviene conocer:

- **Si se corta, se retoma.** Lo que falta hacer se deduce de los archivos que
  hay en el disco, no de lo que la sesión recuerde. Volver a pedirlo continúa
  donde estaba, no empieza de nuevo.
- **Nada que pueda decidir un script llega a un agente.** Qué sigue, qué
  documento es cada página, qué datos alcanzan para concluir: todo eso lo
  calculan los scripts. El criterio queda para donde hace falta criterio.

**La parte que resuelve los controles no vuelve a abrir los documentos**: lee lo
que ya se extrajo. Por eso, cuando un control sale mal, casi siempre es porque
faltó guardar un dato — no porque alguien razonara mal.

## Qué sale

En la carpeta del paquete, después de analizarlo:

| | |
|---|---|
| `Abrir visor.cmd` | **lo que abre la analista**, con doble clic. Levanta el visor de modo que guarde |
| `db/index.html` | el visor. Está adentro de `db/` a propósito: abierto con doble clic no guarda. El de antes de 0.8.0 se genera a pedido como `index-anterior.html` |
| `db/cooperativa.json`, `db/socio-NN.json` | **las fichas:** los datos de cada documento y el resultado de cada control, con su evidencia (archivo y página) |
| `db/paquete.json` | lo que vale para todo el paquete: régimen, fecha de solicitud, inventario de archivos |
| `db/manifiesto.json` | qué documento es cada página |
| `db/extraido/`, `db/evaluado/` | lo que escribió cada lector, antes de fundirse en las fichas |
| `db/gapev/padron.json` | el padrón social de GAPEV, cuando se importó, para cruzarlo contra el núcleo declarado |
| `informe.md` | el resumen del paquete, cuando se pide |

Lo que va al Gestor y a la cooperativa son **las observaciones**, que la analista
copia desde el visor. El resto es papel de trabajo: está para que pueda verificar
antes de copiar nada.

## Para la analista

**[`plugins/anv-subsidios/referencia/leer-el-visor.md`](plugins/anv-subsidios/referencia/leer-el-visor.md)**
— cómo trabajar en el visor, sección por sección: dónde está el texto para
copiar, qué significan las barras de confianza, quién decide cuándo el criterio
admite juicio, y cómo saber que un cambio quedó guardado. Está pensado para
imprimir y dejarlo al lado del monitor.

## Si querés modificarlo

El plugin es **autónomo**: nada de lo que hay acá adentro depende de otra
carpeta. Se clona, se edita y funciona. Un criterio se cambia en
`catalogo/controles.yml`; la pantalla de la analista, en
`herramientas/plantilla.html`.

Lo que **no** está en este repositorio, y hay que pedirlo a quien lo mantiene:

| | |
|---|---|
| la batería de pruebas del visor | 10 pruebas que corren sobre un paquete y en un navegador de verdad. Quien toque `plantilla.html` sin ellas lo rompe a ciegas |
| el corpus de evaluación | los paquetes reales contra los que se validó cada control. **No puede salir de la máquina del analista** — es el motivo por el que no está acá |
| los scripts de medición y el registro de decisiones | de dónde salen los números de la documentación, y por qué cada criterio quedó como quedó |

Antes de cada commit corren tres chequeos, y los tres tienen que pasar:

```bash
python -m pytest          # los tests
python -m ruff check .    # el estilo
python publicar.py        # que no salga un dato de nadie
```

Para probar un cambio sin instalar nada: `claude --plugin-dir ./plugins/anv-subsidios`.

## Datos personales

Los paquetes traen **cédulas, recibos de sueldo, historias laborales de BPS,
domicilios y composición del núcleo familiar de gente identificable.** No salen
del disco del analista.

Este repositorio se publica, así que entre los dos hay dos barreras:

1. el `.gitignore`, que bloquea `casos/` y cualquier imagen, PDF o planilla;
2. `publicar.py`, que revisa archivo por archivo buscando cédulas, correos,
   rutas de casos reales y nombres de personas del corpus, y sale con error si
   encuentra algo.

Para mostrar un caso afuera —un ejemplo, una consulta— está
`generar-ficha.py --anonimizar`, que enmascara cédulas, RUC, correos, nombres,
empleadores y domicilios, también dentro del texto libre. El ejemplo que viaja
en `referencia/ejemplo-socio.json` pasó por ahí.

---

Licencia: UNLICENSED — uso interno de la ANV.
