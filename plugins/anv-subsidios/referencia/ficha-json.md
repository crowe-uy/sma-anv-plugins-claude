# Esquema de la ficha — JSON

La ficha es la memoria del trámite. Como los archivos originales pueden ser
reemplazados o borrados por el analista, **lo que no esté en el JSON se pierde**:
el JSON tiene que bastar por sí solo para revalidar un reenvío sin volver a abrir
ningún documento.

## Archivos

Un archivo por unidad de análisis, dentro de la carpeta del paquete:

```
casos/<AÑO-MES>/COOPERATIVA EJEMPLO (DEPARTAMENTO)/
├── index.html               visor, uno solo, regenerado desde visor/
├── db/                      la memoria del trámite, separada de los documentos
│   ├── cooperativa.json     controles C01–C25
│   ├── socio-95.json        controles S01–S31
│   └── socio-97.json
├── DOCS/                    recaudos de la cooperativa
├── 95/  *.jpg               páginas del socio 95
└── 97/  *.jpg
```

Las fichas van **planas dentro de `db/`**, no dentro de la carpeta de cada socio.
El nombre ya las distingue, y así la analista le señala al navegador una sola
carpeta y todas las fichas se guardan solas: con una por subcarpeta había que
pedir permiso paquete por paquete, o resolver a mano dónde va cada una, que es
donde se cuelan los errores de escritura.

**Toda ruta de archivo dentro de una ficha es relativa a la raíz del paquete**
(`95/NOMBRE_APELLIDO_680-0003.jpg`), no a la carpeta del socio. El `index.html`
vive en la raíz: una ruta relativa al socio produce un enlace roto. Vale para
`archivos[].ruta`, `evidencia.archivo` y `archivos_sin_ubicar[].ruta`.

**`documentos.<tipo>.apartado`** (1.4, opcional): `{motivo, control, archivos?}`. Lo deja
`fusionar-evaluado.py` cuando el evaluador dice que ese documento a esa persona no se le
pide; `archivos` son rutas originales y faltan si sobra el documento entero. Después
`apartar-sobrantes.py --solo no-pedidos` mueve los archivos a `Fuera del análisis/` y
**reescribe las rutas de la ficha** a su lugar nuevo (`--devolver` las vuelve y saca la marca).
El visor no muestra ese documento; los controles que lo mencionan sí.

Un archivo por socio y no uno por paquete: en un reenvío cambia un socio, no los
38. Evita reescribir todo, evita que dos analistas se pisen, y mantiene los diffs
chicos.

## Las cinco decisiones de fondo

**1. El historial es por versión de documento, no por ronda.** En un reenvío vuelven
dos documentos de ocho. Versionar la ronda obligaría a arrastrar los seis que no
cambiaron. Cada documento lleva su propia línea de versiones.

**2. Los datos viven dentro de la versión del documento.** No hay bloque consolidado:
duplicar el núcleo familiar en dos lugares garantiza que algún día difieran. Para
leer el dato vigente se resuelve `version_actual`. Lo único que se guarda derivado
es `derivados`, explícitamente marcado como regenerable.

**3. Todo dato extraído lleva confianza y origen.** Ver
[confiabilidad-extraccion.md](confiabilidad-extraccion.md). Un dato corregido por la
analista pasa a `origen: "analista"`, `confianza: 1`, y no se vuelve a pisar.

**4. El control guarda cómo resolvió sus entradas.** Cada control declara `entradas`
en el catálogo; la ficha guarda contra qué versión concreta las resolvió. Eso es lo
que permite derivar qué re-ejecutar cuando llega un documento nuevo, y explicar a la
analista por qué el control dio lo que dio.

**5. La decisión de la analista se registra siempre.** Aceptó, editó o descartó la
observación propuesta. Es el único modo de medir si el agente acierta, que es lo que
la Fase 1 tiene que comparar contra las 84 observaciones reales.

Y **no se pisa**: volver a fundir una ficha —`fusionar-extraido.py`,
`fusionar-evaluado.py`— conserva todo control con `veredicto_analista`,
`decision_analista` u `observacion.enviada`, todo `campos_analista` con algo suyo y
todo dato con `origen: "analista"`. Las marcas las lee `herramientas/comun.py`.

## Estructura

```json
{
  "schema_version": "1.0",
  "tipo": "socio",
  "generado": "2026-11-18T14:02:11Z",
  "actualizado": "2026-11-26T09:41:00Z",

  "identificacion": {
    "cooperativa": "COOPERATIVA EJEMPLO (DEPARTAMENTO)",
    "departamento": "SAN JOSE",
    "regimen": "usuarios",
    "mes_carga": "2026-12",
    "socio": 95,
    "vivienda": null,
    "fecha_solicitud": "2026-11-20"
  },

  "estado": {
    "resultado": "observado",
    "ronda": 2,
    "observaciones_abiertas": 2,
    "revision_humana": 1,
    "campos_sin_cargar": 1,
    "confianza_minima": 0.38,
    "campos_bajo_umbral": 3,
    "vence": "2026-11-17"
  },

  "documentos": {
    "f21": {
      "estado": "observado",
      "version_actual": 2,
      "versiones": [
        {
          "v": 1,
          "recibido": "2026-11-18",
          "archivos": [
            { "ruta": "95_Nombre_Apellido_680-0003.jpg",
              "paginas": [3], "naturaleza": "escaneado" }
          ],
          "datos": {
            "nucleo": {
              "valor": [
                { "ci": "1.234.567-0", "nombre": "—", "parentesco": "titular", "menor": false },
                { "ci": "2.234.567-1", "nombre": "—", "parentesco": "conyuge", "menor": false },
                { "ci": "3.234.567-2", "nombre": "—", "parentesco": "hijo", "menor": true }
              ],
              "confianza": 0.91,
              "origen": "extraido",
              "evidencia": { "archivo": "95_Nombre_Apellido_680-0003.jpg", "pagina": 3 }
            },
            "egresos": {
              "valor": { "alimentacion": 15500, "ute": 1718, "ose": 1276 },
              "confianza": 0.38,
              "origen": "extraido",
              "motivo_baja": "Cifra manuscrita; el último dígito de alimentación admite 0 u 8",
              "evidencia": { "archivo": "95_Nombre_Apellido_680-0003.jpg", "pagina": 3 }
            }
          },
          "observado": true
        },
        {
          "v": 2,
          "recibido": "2026-11-26",
          "archivos": [{ "ruta": "Obs/f21_corregido_412.jpg", "paginas": [1], "naturaleza": "escaneado" }],
          "datos": { "nucleo": { "valor": [], "confianza": 0.94, "origen": "extraido" } },
          "compara_con": 1,
          "responde_a": ["S10"],
          "cambios": [
            { "campo": "nucleo", "antes": 3, "ahora": 2, "detalle": "retira 3.234.567-2",
              "era_lo_observado": false, "control": "S11" }
          ],
          "observado": true
        }
      ]
    },

    "recibos": { "estado": "cumple", "version_actual": 1, "versiones": [] },
    "cedulas": { "estado": "cumple", "version_actual": 1, "versiones": [] }
  },

  "controles": {
    "S10": {
      "estado": "observado",
      "efecto": "detiene",
      "decide": "regla",
      "confianza": 0.91,
      "evaluado_en": { "documento": "f21", "version": 2 },
      "entradas_resueltas": {
        "f21.nucleo": "documentos.f21.versiones[1].datos.nucleo",
        "gapev.padron": "campos_analista.S10"
      },
      "hallazgo": "El F21 declara 2 integrantes; el padrón social registra 3.",
      "observacion": {
        "texto": "Diferencia de padrón social, deben agregar a […] del núcleo familiar…",
        "enviada": "2026-11-20",
        "vence": "2026-11-17"
      },
      "decision_analista": {
        "accion": "editada",
        "texto_final": "Diferencia de padrón social…",
        "por": "u_…", "fecha": "2026-11-20T11:14:00Z"
      }
    },

    "S11": {
      "estado": "observado",
      "efecto": "observa",
      "decide": "regla",
      "hallazgo": "El F21 v2 retira a 3.234.567-2, declarado en v1.",
      "observacion": { "texto": "El Formulario F21 reenviado retira a […]…" }
    },

    "S21": {
      "estado": "revision_humana",
      "efecto": "observa",
      "decide": "analista",
      "hallazgo": "La HLN de marzo registra $127 más que el recibo. Está dentro del orden de $150 que queda a criterio.",
      "observacion": null
    },

    "S30": { "estado": "pendiente_dato", "efecto": "observa", "decide": "regla" }
  },

  "campos_analista": {
    "S03": {
      "etiqueta": "Tipo de trámite verificado en SIGB",
      "sistema": "SIGB",
      "valor": "renovacion",
      "cargado": true, "por": "u_…", "fecha": "2026-11-19T10:02:00Z"
    },
    "S10": {
      "etiqueta": "¿El padrón social de GAPEV coincide con el núcleo declarado?",
      "sistema": "GAPEV",
      "valor": { "coincide": false, "integrantes_padron": 3 },
      "cargado": true, "por": "u_…", "fecha": "2026-11-19T10:05:00Z"
    },
    "S30": {
      "etiqueta": "Cuotas vencidas impagas consecutivas (SIGB 7.26) y si mantiene convenio de pago vigente",
      "sistema": "SIGB",
      "valor": null,
      "cargado": false
    }
  },

  "archivos_ajenos": [
    { "ruta": "95_Nombre_Apellido_680-0019.jpg", "socio_detectado": 97,
      "confianza": 0.88, "control": "S01" }
  ],

  "derivados": {
    "regenerable": true,
    "generado_de": ["recibos:v1", "f21:v2"],
    "ingresos": [
      { "ci": "1.234.567-0", "actividad": "—", "ruc": "—", "concepto": "dependiente",
        "meses": [
          { "mes": "2026-08", "nominal": 25000,
            "descuentos": { "jubilatorios": -3875, "irpf": 0, "salud": -1125, "frl": -25 } }
        ],
        "confianza": 0.86 }
    ]
  },

  "bitacora": [
    { "fecha": "2026-11-18T14:02:11Z", "evento": "analisis_inicial", "por": "skill" },
    { "fecha": "2026-11-20T11:14:00Z", "evento": "observacion_enviada", "controles": ["S10"], "por": "u_…" },
    { "fecha": "2026-11-26T09:41:00Z", "evento": "revalidacion", "documentos": ["f21"], "por": "skill" }
  ]
}
```

## Vocabularios

**`estado.resultado`** — `en_analisis`, `ok`, `observado`, `detenido`, `anulado`.
`detenido` es el efecto de un control con `efecto: detiene`. Desde el 09/12/2026
ningún control del catálogo detiene: S10 pasó a observar. El valor sigue en el
vocabulario para las fichas que ya lo tienen.

**`documentos.<t>.estado`** — `cumple`, `observado`, `falta`, `revision_humana`.
`falta` es un documento exigible que no llegó: lo produce el propio control, no la
ausencia de la clave.

**`controles.<id>.estado`**:

| estado | qué significa |
|---|---|
| `cumple` | el criterio se satisface |
| `observado` | no se satisface; hay texto de observación |
| `revision_humana` | el control no concluye: confianza baja, o `decide: analista` |
| `pendiente_dato` | falta el campo que carga el analista |
| `no_aplica` | el `aplica_a` del catálogo excluye a este paquete |
| `no_exigible` | aplica, pero este socio no tiene que presentarlo: no hay HLN porque nadie registra actividad, no hay versión previa en la ronda 1 |

**`naturaleza`** del archivo — `digital`, `escaneado`, `manuscrito`. La escribe el
lector, mirando la página que ya tiene abierta, y sirve para tres cosas: fijar la
confianza base de todo lo que se extraiga de ahí, disparar la exigencia de corroborar
un manuscrito, y **decidir quién lee el documento** — una página manuscrita no la
extrae el lector, la difiere al modelo caro. Antes el ruteo lo decidía el tipo de
documento, que era sólo un proxy de esto.

## El grafo cruza las dos fichas

Los datos de la cooperativa son **entrada de controles de socio**: `acta.categorizacion`
alimenta S03, y `acta.socios` alimenta C15. Pero el acta vive en `cooperativa.json` y
S03 en `socio-NN.json`.

La derivación de qué re-ejecutar no puede mirar una sola ficha. Cuando cambia un
documento de la cooperativa:

1. Se re-ejecutan sus propios controles (C01–C21).
2. Se re-ejecutan, **en cada socio del paquete**, los controles de socio que lo tengan
   entre sus entradas.

Con 38 socios, un acta nueva re-ejecuta S03 treinta y ocho veces. Es barato —S03 no
lee documentos, resuelve contra datos ya extraídos— pero el procedimiento tiene que
decirlo, porque la decisión de un archivo por socio lo vuelve invisible.

Al revés no ocurre: ningún control de cooperativa consume datos de un socio en
particular. `paquete.socios_con_documentacion` es un agregado del paquete, no de una
ficha.

## Lo que se pidió, lo que se aportó y lo que cambió sin pedirse

Tres situaciones distintas que el esquema tiene que separar, porque la consecuencia es
distinta en cada una:

| En la versión | Cuándo | Consecuencia |
|---|---|---|
| `responde_a` | El control tenía `observacion.enviada`: se le pidió a la cooperativa | Se verifica si levanta la observación |
| `aporta_a` | El control estaba en `pendiente_dato` o `revision_humana`: nunca se comunicó | Se registra lo que aporta; no dispara nada |
| `cambios[].era_lo_observado: false` | Cambió algo que no se le había pedido | Dispara S12 (socio) o C21 (cooperativa) |

Sin esta distinción, todo documento que llega sobre un pendiente queda como "cambio no
solicitado" por construcción, y el control se dispara donde no corresponde. El
validador rechaza un `responde_a` que nombre un control cuya observación nunca se
envió.

## Cómo se revalida un reenvío

Nada de esto necesita abrir los documentos de la ronda anterior:

1. **Leer** los archivos nuevos: en el mismo acto, el tipo de documento, el nivel
   (cooperativa o socio), el socio al que pertenecen (S01), la naturaleza, los datos,
   y el **hash del contenido** —que lo pone un script—. Un hash que ya está en la
   ficha significa que el archivo es el mismo de una ronda anterior, aunque llegue con
   otro nombre: se registra y no se re-analiza. Nombrar y extraer eran dos pasadas y
   son una: la que nombra es la que tiene la página abierta.
2. Abrir una versión nueva en `documentos.<t>.versiones` con esos datos.
3. Diff contra `version_actual` anterior → `cambios`, y clasificar la versión según
   la tabla de arriba: `responde_a` si se le pidió, `aporta_a` si no. Un cambio con
   `era_lo_observado: false` dispara S12 o C21; un integrante retirado dispara S11.
4. Derivar qué controles re-ejecutar:
   `{ c ∈ catálogo : documento_nuevo ∈ entradas(c) }`. Resolver las otras entradas
   contra el JSON.
5. Marcar como **observación derivada** todo control que pase de `cumple` a
   `observado` sin que su documento haya cambiado — el caso del recibo nuevo que
   rompe el F21 viejo. Se le muestra distinto a la analista para que decida con el
   calendario a la vista.
6. Actualizar `estado` y agregar a `bitacora`.

## Migración de versiones

`schema_version` en la raíz. El visor migra al abrir: campos nuevos con valor por
defecto, campos desconocidos **preservados tal cual** y reescritos al guardar. Nunca
se descarta una clave que el visor no entienda — puede venir de una versión más nueva
que la que tiene abierta ese analista.

Por eso el visor es un archivo único y compartido en vez de una copia por paquete:
con 36 cooperativas por mes, copias congeladas del visor significan 36 versiones
conviviendo sin ruta de migración.

## Lo que todavía no está

`derivados.ingresos` guarda la estructura que necesita el calculador —persona,
actividad, mes, nominal y descuentos legales— aunque el calculador quede fuera de
alcance. Se extrae igual porque S20 y S21 lo necesitan para cruzar HLN contra
recibos. El día que se encare, el calculador es una transformación de este bloque,
no una extracción nueva.
