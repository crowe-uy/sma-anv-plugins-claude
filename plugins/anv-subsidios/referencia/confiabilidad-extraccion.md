# Índice de confiabilidad de extracción

Cada dato que se extrae de un documento lleva un número de 0 a 1 que indica cuánto
se puede confiar en esa lectura. 0 es muy baja, 1 es muy confiable.

## Por qué va en el dato y no en el control

Un control puede consumir varios datos de documentos distintos. Si la confiabilidad
viviera en el control, no se sabría *cuál* de las lecturas fue dudosa. Poniéndola en
el dato, el control puede propagar la peor de sus entradas y la analista sabe qué
mirar.

```
S08 "egresos no superan ingresos nominales"
    ├── f21.egresos   0.95   ← tabla impresa, clara
    └── f21.ingresos  0.42   ← manuscrito sobre casillero
    ⇒ confianza del control = 0.42  → revisión humana, no observación
```

## Forma en el JSON

Todo dato extraído pasa de ser un valor suelto a ser un objeto:

```json
"datos": {
  "integrantes": {
    "valor": ["4187634-9", "5012887-2", "6233101-4"],
    "confianza": 0.91,
    "evidencia": { "archivo": "95_Nombre_Apellido_680-0003.jpg", "pagina": 3 },
    "origen": "extraido"
  },
  "egresos_alimentacion": {
    "valor": 15500,
    "confianza": 0.38,
    "evidencia": { "archivo": "95_Nombre_Apellido_680-0007.jpg", "pagina": 7 },
    "origen": "extraido",
    "motivo_baja": "Cifra manuscrita, el último dígito admite 0 u 8"
  }
}
```

`origen` distingue tres casos y es tan importante como la confianza:

| origen | qué es | confianza |
|---|---|---|
| `extraido` | lo leyó el modelo del documento | 0 a 1 |
| `analista` | lo corrigió o lo cargó la analista en la ficha | siempre 1 |
| `externo` | dato de GAPEV o SIGB que cargó la analista | siempre 1 |

Cuando la analista corrige un valor en la ficha, el campo pasa a `origen: analista`
y `confianza: 1`. Esa corrección es definitiva y no se vuelve a pisar en rondas
posteriores.

## Qué hace el sistema con el número

La regla de fondo es que **una confianza baja no genera observación**. Observar por
una lectura dudosa es el peor error posible: le hace perder tiempo a la cooperativa
por algo que el documento sí decía. Baja confianza deriva a la analista.

| confianza | qué pasa |
|---|---|
| ≥ 0,85 | se usa normalmente; el control concluye |
| 0,60 – 0,85 | se usa, pero el campo queda marcado en la ficha para mirar |
| < 0,60 | el control no concluye: se deriva a revisión de la analista |

Los umbrales son el punto de partida y hay que calibrarlos contra los 46 socios de
ejemplo: se mide cuántas observaciones reales se habrían perdido por derivar de más,
y cuántas lecturas erróneas se habrían colado por derivar de menos.

Esto es exactamente lo que el análisis de factibilidad preveía: *"el agente informa
su confianza y deriva a revisión humana"*, y la mitigación de los riesgos de fotos de
celular y actas manuscritas.

## De dónde sale el número

El modelo lo estima al extraer, y se ajusta con señales que no dependen del modelo:

- **Naturaleza del documento** — un PDF digital con capa de texto parte de confianza
  alta; una foto de celular de un acta manuscrita parte baja. El lector marca
  `digital | escaneado | manuscrito` mirando la página que ya tiene abierta, y ese
  tag sirve para tres cosas: esto, disparar la regla de corroboración de
  manuscritos, y decidir si el documento lo lee él o lo difiere al modelo caro.
- **Legibilidad del recorte** — resolución, contraste, si el campo quedó cortado.
- **Ambigüedad del campo** — un importe con dígitos dudosos, una firma que puede o no
  estar, una fecha parcialmente tapada.
- **Coherencia cruzada** — si un dato coincide con el mismo dato leído en otro
  documento, sube; si no coincide, baja y además dispara el control de cruce.

El modelo debe devolver `motivo_baja` cuando la confianza es menor a 0,85. Sin el
motivo, la analista no sabe qué verificar y el número no le sirve de nada.

## En la ficha

Los campos de confianza media y baja se marcan visualmente y se ordenan primero, de
modo que la analista revise lo dudoso antes que lo seguro. Corregir el valor lo pasa
a `origen: analista` y lo saca de la lista de pendientes.

La ficha muestra además la confianza agregada del socio — la peor de sus campos, y
cuántos quedan por debajo de 0,85 — para que se vea de entrada si el paquete se puede
despachar rápido o necesita lectura atenta.

## Relación con S02

El control S02 ("legibilidad e integridad de los archivos") es el único que mira la
confianza directamente, y por eso quedó marcado `decide: analista`. El criterio
validado dice *"la calidad de extracción del documento debe ser legible y confiable"*:
cuando la confianza media de un documento cae por debajo del umbral, no se observa
automáticamente — se le muestra a la analista para que decida si pide el reenvío.
