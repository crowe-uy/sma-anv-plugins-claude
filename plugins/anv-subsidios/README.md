# ANV — Subsidio a la cuota

Análisis documental de los recaudos que mandan las cooperativas de vivienda para el
subsidio a la cuota: extrae los datos de cada documento, resuelve los controles del
catálogo y deja armado el papel de trabajo que revisa el analista.

**El plugin propone; el analista decide.** Nada se manda a la cooperativa sin que una
persona lo haya mirado.

## Qué trae

| | |
|---|---|
| `catalogo/` | `documentos.yml` (qué documentos hay, qué campos y de qué tipo, y qué se le exige a cada integrante según su situación) y `controles.yml` (los 56 controles, C01–C25 y S01–S31, con criterio, texto de observación, qué documentos requiere cada uno y quién es el dueño de cada falta) |
| `esquema/` | el esquema de la ficha y sus migraciones |
| `herramientas/` | preparar y mirar el paquete (`preparar-paquete.py`, `estado-paquete.py`, `render-pdfs.py`), fundir lo que escriben los agentes (`fusionar-extraido.py`, `derivar-manifiesto.py`), chequear (`validar.py`, `cobertura-datos.py`, `normalizar-vocabulario.py`, `migrar.py`) y el visor (`generar-ficha.py` + `plantilla.html`, `abrir-paquete.py`) |
| `plantillas/` | `Planilla Sigb.xlsx`: la planilla donde la analista anota lo que consultó en SIGB —régimen, cuota del préstamo, calculador, fecha de solicitud, mes de carga y un renglón por socio—. Se copia vacía a la raíz de cada paquete |
| `plantillas/calculadores/` | los cuatro calculadores de subsidio de la ANV (`2222.xlsx` a `2225.xlsx`), vacíos y sin datos de nadie, con la huella (`huellas.json`) que permite detectar si una plantilla cambió. Se regeneran con `herramientas/limpiar-plantilla.py` cuando la ANV manda una nueva |
| `catalogo/indices.yml` | la Unidad Reajustable y la Canasta Básica Alimentaria (línea de indigencia) y Total (línea de pobreza) por mes, de los dos `.xls` de la ANV. Se actualiza una vez por mes con `herramientas/actualizar-indices.py` —lo corre quien publica el plugin, no la analista— y llega con `claude plugin update`. Se consulta con `herramientas/indices.py` |
| `protocolo.md` | las reglas que lee cada agente antes de abrir un documento |
| `referencia/` | la forma de la ficha, el criterio de confianza, y un ejemplo real anonimizado |
| `skills/`, `agents/` | las tres skills, y un agente por etapa: `lector` —que nombra y extrae en el mismo acto— y `evaluador` |

El catálogo **viaja con el plugin**: ajustar un criterio es publicar una versión nueva,
y los analistas la reciben con `claude plugin update`. Así nadie trabaja con criterios
distintos sin enterarse.

## Cómo se usa

Sobre la carpeta de un paquete:

```
casos/<AÑO-MES>/<COOPERATIVA (DEPARTAMENTO)>/
├── db/                  las fichas: cooperativa.json, socio-NN.json
├── index.html           el visor que abre el analista
├── Planilla Sigb.xlsx   lo que la analista consultó en SIGB (copia de plantillas/)
├── DOCS/                recaudos de la cooperativa
└── <NN>/                las páginas de cada socio
```

**La planilla de SIGB va antes de empezar.** De ahí salen la fecha de solicitud, el mes
de carga y el régimen —`preparar-paquete.py` los toma antes de leer nada—, y con ella
cuatro controles (C11, C19, S03 y S30) dejan de pedirle el dato a mano. Si no está, el
análisis sigue igual y esos datos se cargan como antes.

Pedile a Claude *"revisá el socio 43 de este paquete"* y la skill `revisar-socio`
delega en el subagente, que lee los documentos y escribe `db/socio-43.json`.

### El paquete entero, en dos etapas

Un socio suelto lo hace un agente. Un paquete de 285 páginas, no: leer una página con
visión cuesta del orden de 3,4k tokens, así que el trabajo se reparte y va en dos etapas,
**leer → evaluar**. Nada que pueda decidir un script llega a un agente: el estado sale del
disco, el ruteo de modelos sale de la tabla `modelos` del diccionario, y el andamiaje de
las fichas lo ponen los fusionadores.

```bash
python "<plugin>/herramientas/preparar-paquete.py" "<paquete>" --aplicar
python "<plugin>/herramientas/estado-paquete.py"   "<paquete>"   # qué falta, siempre
#   leer: un agente POR UNIDAD -> db/extraido/<unidad>/lectura.json
#   los diferidos: un lector con model=opus, sólo donde quedó algo manuscrito
python "<plugin>/herramientas/fusionar-extraido.py"   "<paquete>" --aplicar
python "<plugin>/herramientas/cargar-gapev.py"        "<paquete>" --aplicar   # el padrón
python "<plugin>/herramientas/cargar-sigb.py"         "<paquete>" --aplicar   # la planilla de SIGB
python "<plugin>/herramientas/derivar-manifiesto.py"  "<paquete>" --aplicar
python "<plugin>/herramientas/cobertura-datos.py"     "<paquete>" --detalle
```

Eran tres: había una pasada de clasificación que sólo reconocía formularios, para decidir
con qué modelo leerlos después. Se fundió con la lectura porque era mirar cada página dos
veces con visión —el clasificador recibía los `.jpg`, no los PDF, así que era visión
siempre— para producir un ruteo casi constante, 91,7% sonnet y 6,6% opus, que la pasada
siguiente contradecía en 15 archivos de 946. Ahora el ruteo es un **diferimiento**: el lector nombra
mientras lee, y lo manuscrito lo pasa con el nombre puesto.

`estado-paquete.py` es el único lugar que decide qué sigue, y lo deriva del disco: si se
corta la sesión, el progreso no se pierde. `cobertura-datos.py` es la compuerta antes de
evaluar — dice si los datos extraídos alcanzan para resolver los controles, y distingue
el hueco real de la ausencia, que es una respuesta.

**La evaluación no vuelve a abrir un documento**: lee la ficha. Eso la hace un orden de
magnitud más barata —unos 20k tokens por socio contra 200k de la extracción— y hace que
un control que sale mal sea casi siempre un dato que no se guardó, no un razonamiento.

Antes de que llegue un agente, `preevaluar.py` resuelve lo que no necesita criterio: lo
que el régimen excluye, lo que compara contra una versión que no existe, y lo que depende
de un dato de GAPEV que la analista todavía no cargó. Son 13 de los 25 controles del
cabezal y 7 de los 30 de cada socio, sin gastar un token. Con la planilla de SIGB suma
C19 y S30, que son una comparación directa.

Y `fusionar-evaluado.py` deriva del catálogo y de la ficha lo que no es juicio —`efecto`,
`decide`, `confianza` y `evaluado_en`—, en vez de pedírselo al agente: medido sobre el
corpus, los agentes de una sola pasada calculaban `confianza` a mano y la erraban en la
mitad de los controles, casi siempre hacia arriba.

Después, el visor:

```bash
python "<plugin>/herramientas/generar-ficha.py" "<paquete>"
python "<plugin>/herramientas/abrir-paquete.py" "<paquete>"
```

**Abrilo con `abrir-paquete.py`, no con doble clic.** Con doble clic la página queda en
`file://` y ahí Chrome no habilita la API de archivos: el visor no puede escribir en
`db/` y termina descargando cada ficha a la carpeta de Descargas, preguntando el
destino cada vez. Servido desde localhost, la analista señala la carpeta `db` una sola
vez y después cada ficha se guarda sola. El servidor escucha sólo en 127.0.0.1.

Si se le pasa una carpeta que contiene **varios paquetes**, los sirve todos desde un
mismo puerto y muestra un índice:

```bash
python "<plugin>/herramientas/abrir-paquete.py" casos
```

Un servidor por paquete obligaría a una terminal y un puerto por cada uno.

Si igual se abre como archivo local, el visor lo dice en un cartel en vez de fallar en
silencio. Y si al guardar se le señala la carpeta `db` de **otro** paquete —un error de
un clic cuando hay varios abiertos—, lo detecta comparando las fichas que ya hay ahí,
no escribe nada y explica cuál es cuál.

## Datos personales

Los paquetes traen cédulas, sueldos, domicilios y composición familiar de gente
identificable. **No salen del disco del analista.** Para mostrar un caso fuera —un
ejemplo, una consulta— está `generar-ficha.py --anonimizar`, que enmascara cédulas,
RUC, mails, nombres, empleadores y domicilios, también dentro del texto libre.

El ejemplo que viaja en `referencia/ejemplo-socio.json` pasó por ahí: es un caso real
con todo lo identificante reemplazado.

## Verificar

```bash
claude plugin validate --strict <ruta del plugin>
claude plugin details anv-subsidios
python "<plugin>/herramientas/validar.py" --estricto "<paquete>/db/"*.json
```

El validador exige el vocabulario del diccionario con `--estricto`: una ficha nueva
tiene que pasarlo. También avisa cuando una ficha quedó en una versión de esquema
anterior a la vigente, o cuando el catálogo tiene controles que esa ficha no evaluó.
