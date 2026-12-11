# Cómo leer la ficha de subsidio (visor anterior)

> Este es el instructivo del visor que se usó hasta la versión 0.7. Desde la 0.8.0
> el visor es otro —ver `leer-el-visor.md`— y éste se genera sólo a pedido, como
> `index-anterior.html`, con `generar-ficha.py --visor ambos`.

Esto es para imprimir y dejarlo al lado del monitor. Explica la pantalla que se
abre con `index-anterior.html` dentro de la carpeta de un paquete.

**Lo primero, porque gobierna todo lo demás:** la herramienta lee los
documentos, resuelve lo que puede resolver sola y deja todo señalado. **Decidís
vos.** Nada se le manda a la cooperativa sin que lo hayas leído, y donde el
criterio admite juicio la pantalla lo dice en lugar de resolverlo.

**Abrila siempre así**, desde una terminal:

```
python abrir-paquete.py "<la carpeta del paquete>"
```

Si la abrís con doble clic, el navegador no la deja escribir en disco: cada
cambio termina en la carpeta de Descargas y te pregunta el destino cada vez. Si
eso pasa, la propia pantalla te lo avisa con un cartel rojo arriba.

---

## 1 · La columna de la izquierda: por dónde empezar

Están todas las unidades del paquete: **Cabezal** (la cooperativa) y después cada
**Socio**. Al lado del nombre, hasta tres números:

| | |
|---|---|
| ámbar | observaciones para enviar |
| rojo | controles para revisar — los tiene que mirar una persona |
| azul | datos que faltan para poder concluir |

Un socio sin números todavía no fue evaluado: están leídos sus documentos pero
nadie resolvió sus controles.

**Arrancá por el Cabezal.** Fija la fecha de solicitud y el régimen, que son la
referencia de muchos controles de los socios. Si el cabezal queda **Detenido**,
no tiene sentido seguir con los socios hasta resolverlo.

Y abajo del nombre de la unidad abierta aparece su índice: una línea por
documento, con los mismos números, para saltar directo.

### El encabezado de la unidad

Arriba a la derecha, la chapa con el estado:

**En análisis** · **Sin observaciones** · **Observado** · **Detenido** ·
**Anulado**

Al lado del nombre: departamento, régimen, mes de carga, **fecha de solicitud**,
ronda y vencimiento. La fecha de solicitud es la referencia de todos los
controles de ventana —certificados vigentes, antigüedad del Acta, meses de
recibos—, así que si está vacía muchos controles van a quedar en «Revisar».

Y debajo, cinco contadores:

| | |
|---|---|
| **Observaciones** | las que están para enviar |
| **A revisar** | controles que necesitan tu criterio |
| **Datos a cargar** | lo que falta para poder concluir |
| **Lecturas dudosas** | datos leídos con poca seguridad |
| **Confianza mínima** | la peor lectura de toda la unidad, de 0 a 1 |

Los cuatro primeros son **trabajo pendiente**: cuando están los cuatro en cero,
la unidad está terminada.

## 2 · «GAPEV» y «SIGB»: lo que no está en ningún papel

Acá está lo único que la herramienta **no puede averiguar sola**: los datos que
no están en ningún documento del paquete y hay que mirarlos en GAPEV o en SIGB.

Cada tarjeta tiene el campo para escribir el valor y dice de qué sistema sale.
Cargás el dato, decís si coincide o no, y el control se resuelve. **Cuando lo
cargás, la tarjeta se va a la sección de su documento**, que es donde queda el
resultado: esta sección es una lista de pendientes, no un archivo.

Hay **una sección por sistema, con el nombre del sistema**: «GAPEV», «SIGB», y
«Otros sistemas» para lo que no sale de ninguno de los dos —si los adjuntos del
correo vinieron como archivo o como enlace a una nube, por ejemplo—. Antes era
una sola, titulada por el mecanismo —cargar de otro sistema— en vez de por la
cosa: con GAPEV abierto en otra ventana, lo que querés es la lista de GAPEV.

Son pocos y siempre los mismos: en el cabezal, el correo oficial, las autoridades
vigentes y el tipo de trámite; en cada socio, el trámite en SIGB, el titular y el
padrón social en GAPEV, y la morosidad.

## 3 · Las secciones de cada documento

Una por documento recibido, en el orden en que se analizan. Cada una trae:

- **los archivos**, con enlace: un clic abre la página escaneada;
- **pestañas de versión** si el socio reenvió documentación. La que dice
  «vigente» es la última. Si estás mirando una anterior, la pantalla te lo
  advierte;
- **los datos leídos** del documento;
- **los controles**, cada uno con su resultado:

**Cumple** · **Observado** · **Revisar** · **Falta dato** · **No aplica** ·
**No exigible**

El encabezado de la sección resume lo que falta —*2 obs*, *3 revisar*, *1 dato*—
o dice **«sin pendientes»** si está limpia. Una sección con borde rojo tiene un
control que detiene el trámite.

Tres marcas que conviene conocer:

| | |
|---|---|
| **Detiene** | detiene el análisis de los socios: hay que resolverlo antes de seguir |
| **Criterio del analista** | la herramienta propone, no concluye. La decisión es tuya |
| **Derivada del reenvío** | el control se volvió a evaluar porque llegó documentación nueva |

Y al pie de la pantalla, dos líneas:

- **«No se recibieron»** — documentos que no llegaron, con los controles que
  quedaron sin resolver por eso. Los chips te muestran el motivo al pasar el
  mouse.
- **«No aplican a este paquete»** — controles que el régimen o el tipo de trámite
  excluyen. No son trabajo pendiente.

## 4 · Las barras de confianza

Al lado de cada dato leído hay una barra con un número de 0 a 1: **qué tan segura
quedó la lectura.**

| | |
|---|---|
| **0,85 o más** | se da por buena |
| **menos de 0,85** | se marca para que la revises, en la sección de su documento |
| **menos de 0,60** | el control no concluye y pasa a vos |

Un dato cargado por vos queda en 1 y dice **«Verificado por el analista»**. No se
vuelve a pisar en rondas posteriores.

Debajo del dato pueden aparecer dos líneas:

- **«Corroborado»** — contra qué se verificó la lectura. Es lo que te ahorra abrir
  el escaneo cuando el documento estaba manuscrito.
- **«Salvedad»** — una aclaración o una lectura alternativa que se descartó.

Los textos largos vienen **recortados a dos o tres líneas**, con **«ver todo»**
para desplegarlos. Al imprimir se despliegan solos: en papel no se pierde nada.

## 5 · Cumple / No cumple: cómo se decide

Cuando un control no se resuelve con una regla, la tarjeta trae una barra que
dice **«La regla no concluye — decidís vos»**, con dos botones:

- **«Cumple»**
- **«No cumple — observar»**

Antes de apretar podés escribir en el campo *«Qué viste»*: lo que pongas **se suma
al hallazgo** y queda registrado como tu fundamento.

Si marcás «No cumple», el control pasa a **Observado** y su texto aparece abajo,
en «Observaciones para copiar», listo para enviar. La barra pasa a decir
«Verificado por la analista» y aparece **«Deshacer»**, que vuelve todo como
estaba — también borra la nota.

En esos controles **el criterio está impreso en la tarjeta**, no escondido en un
globito: es lo que necesitás para decidir, y es lo que se lee cuando imprimís la
ficha.

En un dato suelto, **«Marcar como verificado»** hace lo mismo a menor escala: lo
pasa a confianza 1 y queda a tu nombre. También tiene «Deshacer», que vuelve al
valor que se leyó del documento.

## 6 · «Observaciones para copiar»: el producto

Es la **última** sección de la pantalla, y es a lo que vino todo el resto: **el
texto que se pega en el Gestor.** Va al final porque se escribe al final: primero
mirás el papel, después redactás lo que se le pide a la cooperativa.

Qué hacés acá:

1. **Leé cada observación.** El texto es editable: si no te gusta cómo quedó
   redactado, cambialo ahí mismo antes de copiar.
2. **Verificá la evidencia.** Cada tarjeta tiene «ver el dato ↑», que te lleva al
   documento donde se detectó.
3. **Copiá.** El botón dice **Copiar las 3 pendientes** —con el número que
   corresponda, o **«Copiar la pendiente»** si hay una sola— y se las lleva juntas
   al portapapeles, listas para pegar. También podés copiar una sola.
4. Al copiar quedan marcadas como **enviadas**, y se agrupan abajo bajo «Ya
   enviadas a la cooperativa». Es para que en la ronda siguiente sepas qué se
   pidió.

Dos cosas más:

- **«+ Observación propia»** — para lo que ningún control previó. Escribís el
  texto y el motivo, y sale junto con las demás.
- **«Descartar»** — cuando el control marcó algo que mirándolo no corresponde
  observar. El control queda registrado con tu decisión, pero la observación
  **no sale**. Aparece como «Descartada: no se envía».

## 7 · Guardar: cómo sabés que quedó

Abajo, fija en la pantalla, está la barra con **«Guardar ficha»**.

- Mientras tengas cambios sin guardar dice **«Cambios sin guardar»**.
- Al guardar aparece un **aviso verde** abajo a la derecha que nombra el archivo:
  *«Guardado · socio-65.json»*. Es la confirmación de que quedó en disco.
- Después la barra pasa a **«Sin cambios»**.

**Se guarda una ficha por vez**: la de la unidad que estás mirando. Si cambiás de
socio con cambios pendientes, la barra te lo dice.

Si algo falla aparece un **cartel rojo** explicando qué pasó — nunca falla en
silencio. Los dos casos más comunes:

- la página se abrió con doble clic en vez de con `abrir-paquete.py`;
- al guardar se señaló la carpeta `db` de **otro** paquete. Ahí no escribe nada y
  te dice cuál es cuál.

**«Descargar JSON»** es la salida de emergencia: baja la ficha a Descargas y
después hay que moverla a mano a la carpeta `db` del paquete. El aviso en ese
caso es ámbar, no verde, justamente porque el archivo todavía no está en su
lugar.

---

## Imprimir la ficha

`Ctrl+P` imprime la unidad que estás mirando. Al imprimir se oculta lo que no
sirve en papel —la columna de la izquierda, la barra de guardar, los globitos— y
se despliega todo el texto recortado. El criterio de los controles que decidís
vos queda impreso.
