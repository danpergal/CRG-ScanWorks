# Cambios — CRG ScanWorks 1.1.0-beta.8

- **Mover con el ratón la página unida:** botón «Mover con el ratón» (tecla M) en «Doble en dos escaneos». La página derecha se arrastra hasta su sitio y se ve moverse al momento. Las flechas siguen disponibles para el ajuste fino y ahora responden al instante mientras el botón está activado.
- **Unir con la página anterior:** nuevo botón en el editor (Mayús + U).
- **Mejor encaje automático:** ya se encajan las páginas casi negras cuyo dibujo solo coincide en una parte pequeña, como un título. Si las dos hojas están a distinta altura en el propio cómic, se corrige el escalón en el pliegue y se quita la raya de luz que queda en medio.
- Cuando no hay dibujo en común, las páginas ya no se amplían de forma distinta si el recorte de una se ha quedado corto.

---

# Cambios — CRG ScanWorks 1.1.0-beta.7

- **Unir dos escaneos en una página doble:** «Unir con la siguiente» en la revisión y «Unir con la página siguiente» en el editor (tecla U). Encaja los dos escaneos por el dibujo que se repite junto al pliegue y corrige giro, altura y tamaño. Si no comparten dibujo, los junta por el borde y avisa.
- La unión se puede mover a mano, cambiar de lado, deshacer y separar. Se guarda en el borrador.

---

# Cambios — CRG ScanWorks 1.1.0-beta.6

- **Misma altura, sin añadir blanco:** nueva opción de «Igualar tamaños», activada de fábrica. Alinea las dos mitades de cada página doble igual que el botón del editor y escala todas las páginas de un cómic a la misma altura, sin márgenes añadidos. Las más anchas o estrechas conservan su proporción.
- «Mismo ancho y alto» sigue disponible para quien prefiera medidas idénticas. Los perfiles guardados conservan la opción que tuvieran.

---

# Cambios — CRG ScanWorks 1.1.0-beta.5

Las páginas salen idénticas a las de la beta.4.

- **Más rápida:** el recorte se calcula antes, y lo que ya se ha medido en el editor o en la revisión no se vuelve a medir al procesar.
- El número de escaneos que se procesan a la vez depende de la memoria libre, del tamaño de los escaneos y de los núcleos del equipo.
- **Windows:** `iniciar_windows.bat` ya no reinstala todo en cada arranque, funciona en carpetas con signos como `!` y avisa si se ejecuta sin extraer el ZIP.
- **Windows:** la aplicación espera y reintenta si el antivirus o la copia en la nube tienen ocupado un archivo recién escrito. Hacer clic en la ventana negra ya no puede detener el procesado de una página.

---

# Cambios — CRG ScanWorks 1.1.0-beta.4

- **Revisar todas las páginas:** cuadrícula con las páginas ya giradas, divididas, recortadas y con su contraste. Señala las dudosas de giro, división y recorte, y permite ver solo esas.
- En el editor: «Ver todas» (tecla G) y «Siguiente dudosa» (tecla D). Las páginas revisadas se recuerdan en el borrador.
- **Perfiles** con nombre para los ajustes de la pantalla principal. Al abrir la aplicación se recuperan los últimos usados.

---

# Cambios — CRG ScanWorks 1.1.0-beta.3

- **Contraste automático**, opcional: aclara el papel y oscurece la tinta según los tonos que mide en el tomo. Tres intensidades, vista previa en el editor y ajuste por página. En color se aplica la mitad.
- No añade dependencias.

---

# Cambios — CRG ScanWorks 1.1.0-beta.2

- **Rotación automática:** «Rotación inicial» tiene una opción nueva, «Automática», activada de fábrica. Pone derechas las páginas tumbadas o boca abajo según su texto. Las que no tienen texto suficiente siguen a sus vecinas o se quedan como están, con un aviso en el editor.
- El editor tiene los botones «Auto» y «0°», y muestra el motivo del giro.
- El mensaje final de la exportación dice qué páginas se han girado.
- Se añade la carpeta `modelos/` (0,6 MB), con su licencia. No hace falta instalar nada más.

---

# Cambios — CRG ScanWorks 1.1.0-beta.1

## Recorte
- Ya no toma por página las otras hojas del tomo que asoman debajo.
- Quita los bordes negros del cristal y la tapa gris del escáner aunque la página esté algo torcida o curvada, y rellena las esquinas redondeadas con el color del papel.
- Quita la tira de la página de al lado también en las páginas apaisadas.

## Tamaño
- «Mismo ancho y alto» sustituye a «Igualar alturas»: todas las verticales miden lo mismo entre sí y todas las horizontales también, sin cortar dibujo.

## Exportación
- Procesa varias imágenes a la vez.
- Conserva el perfil de color y los puntos por pulgada.
- «Aproximar el peso» viene desactivado y no baja la calidad de 80.
- El CBZ se escribe aparte y se renombra al terminar: un corte a mitad no estropea el anterior.
- Avisa de los TIFF con varias páginas. «Procesadas» se ignora en todos los niveles. Un nombre como «1²3.jpg» ya no da error.
- Las páginas ya divididas por la aplicación («Tomo 012_1», «Tomo 012_2») se agrupan en un solo cómic.
- Las páginas en blanco se pueden girar, dividir y recortar.

## Editor
- Desaparece el recorte falso del 5 %: si no hay recorte se ve «SIN RECORTE» y se guarda la página entera.
- Un clic suelto ya no borra el recorte manual, y la rueda del ratón ya no gira la página.
- Los ajustes se guardan en el navegador y se pueden recuperar. Al recargar durante una exportación se recupera el progreso.
- La línea de corte se puede arrastrar aunque los recortes lleguen hasta ella.

## Seguridad e instalación
- Toda la API exige la cabecera propia de la interfaz, la página no se puede incrustar en otra web y se retira la documentación automática.
- Versiones exactas en `versiones.txt`. Los lanzadores eligen un Python con Tkinter si hay varios.

## Limpieza
- Se eliminan los detectores antiguos (`CRG_DETECTOR` ya no existe), `image_processing.py`, `probar_text_skew.py` y los documentos de experimentos ya superados. Lo que seguía vigente está en `LEEME.txt`.
- La interfaz se reparte en varios archivos dentro de `static/js/`.

Los trabajos interrumpidos con una versión anterior no se pueden reanudar.

---

# Cambios — CRG ScanWorks 1.0.1 · revisión de los detectores

## Páginas dobles y línea de corte
- Detector nuevo: busca el lomo físico del libro y corta por él. Antes buscaba una franja blanca vacía y casi nunca la había.
- Si el dibujo cruza el lomo, la página se conserva entera y se marca para revisar.
- Si no se ve el lomo (páginas digitales), corta por una franja blanca central y pide revisión.

## Enderezado
- Geométrico: se retira la medida que tiraba siempre hacia 0° y ya no gira si las medidas no coinciden.
- Por texto: mide la base y la parte alta de las letras, descarta texturas del dibujo y exige 4 líneas que coincidan.
- La vista previa rápida usa el ángulo de la exportación en todos los modos, y los tres explican su decisión.

## Recorte automático
- **Ilustraciones a doble página y sobrecubiertas:** al exportar ya no se les quita media página como si fuera la página vecina.
- El fondo del escáner se quita aunque asome una mano o el canto del libro.
- Un margen de papel mayor del 15 % se conserva, para no cambiar las proporciones de la página.
- A las hojas vacías solo se les quita el fondo del escáner.

Los trabajos interrumpidos con una versión anterior no se pueden reanudar.

---

# Cambios — CRG ScanWorks 1.0.1 · nuevo enderezado combinado

- El modo combinado compara rectas, proyección, borde del papel y texto, y solo gira si se confirman entre sí. Antes el borde decidía solo.
- El editor muestra por qué ha corregido o no cada página.
- En modo combinado, la vista previa rápida usa el mismo ángulo que la exportación.
- Los modos geométrico y por texto no cambian.

---

# Cambios — CRG ScanWorks 1.0.1 · correcciones tras la auditoría

## Corregido
- **Originales protegidos.** Se rechaza la exportación si una subcarpeta de resultados coincide con la carpeta de entrada, también al reanudar. Antes podía sobrescribir o borrar los escaneos.
- **Ángulo manual.** Se suma al enderezado automático en la vista previa y en la exportación. Antes lo sustituía.
- **«Enderezar esta página».** La casilla conserva su valor al cambiar de página y volver.
- **Agrupación por cómic.** La portada, los créditos y otras páginas sueltas se unen a la serie de su carpeta. Las carpetas con el mismo nombre en rutas distintas generan un CBZ cada una.

## Cambios de comportamiento
- Dentro del CBZ, la portada puede llevar el prefijo `000_` y los créditos `zzz_` para que el lector los ordene bien. Los JPG sueltos conservan su nombre.
- Los trabajos interrumpidos con una versión anterior no se pueden reanudar: hay que iniciar la exportación de nuevo.
- Si hay varias series en una carpeta, una página suelta solo se une a la serie cuyo nombre comparte. Si no comparte ninguno, sigue en un CBZ aparte.

## Pruebas
- Se añade `tests/`. Para ejecutarlas: `pip install -r requirements.txt -r requirements-dev.txt` y `python -m pytest tests`.
- Los algoritmos de detección de ángulo, división y recorte no cambian.

---

# Cambios — CRG ScanWorks 1.0.1 · experimento por página

## Selector de enderezado por página y caché
- Se sustituyen los nombres «Legacy» y «Text Skew» por «Enderezado geométrico» y «Enderezado por texto (experimental)».
- El selector del editor guarda el método en los ajustes de la página activa. Cambiarlo no altera el método de las demás páginas ni sobrescribe sus ajustes manuales.
- La elección por página se conserva en `page_settings` y se respeta durante la exportación, no solo en la vista previa.
- Al cambiar de método se actualiza directamente la previsualización, sin reiniciar la navegación ni solicitar un reanálisis manual de la página.
- Se añade una caché limitada de resultados de previsualización por página, método y parámetros geométricos. La primera ejecución de un método que aún no se haya calculado puede necesitar análisis; las siguientes recuperan el resultado almacenado.
- El reanálisis de una página deja de borrar las cajas de recorte manual, incluidas las copiadas desde otra página. Se conservan sus coordenadas relativas y se rematerializan sobre la geometría resultante.
- No se modifican los algoritmos internos de enderezado geométrico ni de enderezado por texto.

La distribución de referencia 1.0.1 permanece intacta. Esta carpeta y el ZIP son una copia experimental.

---

# Cambios — CRG ScanWorks 1.0.1

- Limpieza de la distribución: se excluyen `.venv/`, `__pycache__/`, `*.pyc` y `*.pyo`.
- Actualización de la identificación de versión en los archivos de distribución.
- Sin cambios deliberados en el código funcional ni en los algoritmos respecto a 1.0.0.

---

# Cambios — 0.14.0-beta.4.21

- Corregida la copia del recorte manual en páginas «No dividir»: ahora toma como referencia la caja manual realmente visible en la página actual, no una plantilla interna que podría estar desactualizada.
- Se sincronizan la plantilla del modo completo y las coordenadas relativas antes de propagar el recorte a las páginas «No dividir» desde la actual hasta el final.
- Se evita copiar un recorte automático cuando la página no tiene una caja manual registrada.
- No se modifican la copia del modo dividido, los algoritmos de detección, el recorte automático, el enderezado ni el procesamiento de imágenes.

# Cambios — 0.14.0-beta.4.20

- Corrección de la restauración de cajas manuales al cambiar entre página completa y doble página dividida.
- Antes de abandonar un modo, se sincroniza su última caja relativa con la plantilla independiente de ese modo.
- Se mantiene la plantilla del modo de destino y se reconstruye después de cargar la nueva geometría.
- La corrección parte de beta 4.18; no modifica los algoritmos de detección, recorte automático ni procesamiento de imágenes.

# CRG ScanWorks 0.14.0-beta.4.15

## Correcciones
- Corregida la transición manual de modo dividido a no dividido: se actualizan las coordenadas relativas desde las cajas materializadas antes del cambio y se reconstruye el recorte de página completa desde su propia geometría.
- Se conserva por separado el recorte de página completa y los recortes de ambas mitades; cambiar de modo no debe sobrescribir el conjunto del modo anterior.

## Retiradas por petición del usuario
- Eliminado el panel/pantalla de revisión del volumen y su bloqueo previo a la exportación. La exportación vuelve a su flujo anterior.
- Eliminados los controles y la lógica de restablecimiento selectivo y copia selectiva de recorte, enderezado y rotación. Se conserva la función previa «Copiar recorte manual desde esta página».

## Conservación
- Se mantienen la navegación, comparación antes/después, atajos, copia de posición de división, edición manual y las mejoras validadas de beta 4.11.
- No se modifican los algoritmos de detección automática, enderezado ni recorte automático.

# Cambios — 0.14.0-beta.4.14

### Panel de revisión previo a exportar
- Se sustituye la lista lateral limitada por un panel de revisión a pantalla completa con todas las páginas del volumen, búsqueda por nombre/número y filtros por categoría.
- Resumen con contadores de páginas totales, pendientes de revisar, dobles detectadas, páginas divididas manualmente, páginas sin analizar o con error y posibles problemas de recorte.
- Cada fila permite abrir directamente la página y marcarla como revisada o volver a dejarla pendiente.
- Las páginas aún no visitadas se identifican como «Sin analizar»; se incorpora un análisis secuencial opcional para recorrer las páginas pendientes y recopilar la información del detector y del recorte antes de exportar.
- El botón «Exportar todo» abre primero el panel de revisión. Desde el panel se confirma la continuación a exportación; no se obliga a marcar todas las páginas como revisadas.
- Las alertas de recorte son heurísticas de revisión (ausencia de caja, caja manual inválida o recorte extremadamente reducido), no una afirmación de que el recorte sea necesariamente incorrecto.
- El panel no modifica automáticamente el modo, la división ni los ajustes de imagen.

### Protección
- Se mantienen los ajustes, algoritmos y funciones de beta.4.13; no se modifica la lógica de detección, enderezado, recorte ni exportación.
- La versión estable 0.13.0 permanece intacta.

### Validación
- Pruebas sintácticas y estructurales realizadas para esta iteración; la validación visual y con escaneos reales queda pendiente.

---

# Cambios — 0.14.0-beta.4.13

### Recortes vinculados al modo manual actual
- Al cambiar de No dividir a Dividir en 2, o al contrario, se conservan por separado la caja de página completa y las cajas de ambas mitades.
- El modo seleccionado determina qué conjunto de cajas se utiliza; cambiar de modo ya no borra los ajustes del modo anterior.
- La copia de recorte se limita a páginas cuyo modo actual coincide exactamente con el de la página de referencia; las páginas automáticas sin clasificar no se modifican.
- Se registra el historial de las páginas destino al copiar recortes.

### Panel de revisión
- Se incorpora una lista navegable de páginas pendientes o todavía no revisadas, con acceso directo a cada página.
- Permite marcar/desmarcar la página actual como revisada y muestra el número de pendientes y el total del volumen.

### Ajustes individuales más flexibles
- Restablecer el recorte, el enderezado o la rotación de forma independiente.
- Copiar solo recorte, enderezado o rotación a páginas siguientes del mismo modo actual, sin sobrescribir los otros ajustes.
- Las operaciones de copia registran el estado anterior de cada página destino para deshacer/rehacer.
- Al copiar rotación o enderezado, las cajas manuales se mantienen mediante sus coordenadas relativas y se rematerializan con la nueva geometría.

### Protección
- Se conserva la comparación antes/después y los atajos incorporados en beta.4.12.
- No se modifican los algoritmos de detección automática, enderezado automático, recorte automático ni exportación.
- La versión estable 0.13.0 permanece intacta.

### Validación
- Pendiente de pruebas sintácticas, de interfaz y de regresión; esta beta no debe considerarse validada hasta probarla con escaneos reales.

---

# Cambios — 0.14.0-beta.4.12

### Comparación antes/después
- Se añade un control para alternar entre el escaneo original y la previsualización procesada de la página actual.
- La vista original se obtiene sin rotación, enderezado, división, recorte ni guías superpuestas, para facilitar la detección de errores inadvertidos.
- El original se carga bajo demanda y se conserva en memoria mientras se edita esa página; no sustituye ni modifica los ajustes ni el historial.
- La comparación desactiva temporalmente la interacción con el lienzo y permite volver al resultado procesado con un clic o con la tecla O.

### Atajos de teclado
- Flechas izquierda/derecha: página anterior/siguiente; Inicio/Fin: primera/última página.
- Ctrl+Z y Ctrl+Y: deshacer/rehacer; 1/2: seleccionar la mitad 1 o 2.
- R y Mayús+R: rotación 90° horaria/antihoraria; O: alternar original/procesada.
- [ y ]: ajuste angular de 0,1°; Mayús+[ y Mayús+]: ajuste de 0,5°.
- Ctrl++/Ctrl+-: zoom; Ctrl+0: restablecer zoom; Esc: cancelar medición de dos clics.
- Se añade una ayuda visible con la relación de atajos. Se ignoran cuando el foco está en campos de edición.

### Alcance y protección
- No se modifican los algoritmos de detección, enderezado, recorte ni exportación.
- La comparación original es una vista de referencia; no cambia los datos que se exportarán.

### Validación
- Pruebas sintácticas y de endpoint incluidas en esta entrega; pendiente validación visual con escaneos reales en la interfaz.

---

# Cambios — 0.14.0-beta.4.11

### Conservación de las cajas al mover la línea de división
- Corregido el reinicio de las cajas manuales al ajustar la posición de corte.
- En la mitad izquierda, el borde exterior, superior e inferior permanecen fijos y solo se desplaza el borde interior junto a la división.
- En la mitad derecha se conserva el borde exterior y los límites superior e inferior; el borde interior acompaña a la línea de corte.
- Se actualizan las coordenadas relativas de las cajas para conservar los ajustes al volver a cargar la previsualización.
- Los cambios se mantienen independientes por página y quedan dentro del historial de deshacer/rehacer.
- No se modifican los algoritmos de detección, enderezado ni recorte automático.

### Validación
- Pendiente de pruebas con escaneos reales en la interfaz.

---

# Cambios — 0.14.0-beta.4.10

### Copiar posición de división
- Se añade «Copiar posición de división desde esta página» en el panel de división.
- Copia el porcentaje exacto de la línea de corte de la página actual a las páginas siguientes que estén en modo dividido o pendientes de clasificación automática.
- Marca la posición como manual para que el corte adaptativo no la sustituya posteriormente.
- La operación no modifica recortes, alturas, rotaciones, ángulos ni otros ajustes individuales.
- Cada página conserva la posibilidad de corregir su línea de división de forma independiente.
- La copia registra el estado previo de cada página en su propio historial, por lo que Deshacer sigue siendo individual por página.

### Validación
- Pendiente de pruebas con volúmenes reales y comprobación visual en navegador.

---

# Cambios — 0.14.0-beta.4.9

### Optimización adicional del modo manual
- Se separa la previsualización en dos capas: una capa base conserva el escaneo y la sombra; una capa transparente independiente dibuja las cajas, guías, mediciones y la línea de división.
- Durante los arrastres se repinta únicamente la capa de controles. El escaneo completo solo se vuelve a dibujar cuando cambia la imagen, su geometría, el zoom o el tamaño del lienzo.
- Se mantiene el agrupado de repintados de la beta 4.8. No se reduce la resolución ni se cambian las coordenadas del procesamiento o la exportación.

### Selección directa en modo dividido
- Al hacer clic en la mitad izquierda o derecha se selecciona automáticamente la página correspondiente, respetando el orden de lectura configurado.
- La franja central continúa reservada al ajuste de la línea de corte y se mantienen los botones Página 1/Página 2.

### Igualar alturas de recorte
- La caja de recorte más pequeña pasa a ser la referencia.
- La caja más alta se reduce por arriba y por abajo, centrada respecto a su propio centro, hasta alcanzar la altura de la más pequeña.
- Se evita ampliar la caja pequeña e incorporar márgenes exteriores o zonas negras. La operación sigue siendo reversible con Deshacer.

### Validación
- Compilación Python y análisis sintáctico JavaScript.
- Comprobación de sintaxis compatible con Python 3.10.
- Pendiente de medir la fluidez de las dos capas en el navegador con escaneos de alta resolución y comprobar visualmente la selección de mitades y la igualación con páginas reales.

---

# Cambios — 0.14.0-beta.4.8

### Optimización del modo manual
- Se agrupan los repintados del lienzo durante el movimiento del ratón mediante `requestAnimationFrame`.
- Se limita el repintado interactivo a aproximadamente 30 FPS, descartando eventos intermedios que antes provocaban redibujados completos repetidos del escaneo.
- La limitación se aplica al arrastre de las cajas de recorte, al movimiento de la línea de división y al indicador de medición de dos puntos. Las acciones discretas y las cargas de página conservan el repintado inmediato.
- No se reduce la resolución de la imagen, no se modifica el cálculo de coordenadas ni se altera la exportación.

### Validación
- Compilación de los módulos Python y análisis sintáctico JavaScript.
- Pendiente medir el rendimiento en el navegador del usuario con escaneos de alta resolución; la mejora de fluidez debe confirmarse allí.

---

# Cambios — 0.14.0-beta.4.7

- Se elimina del lienzo el rectángulo naranja de 3 px que rodeaba la mitad activa en el modo Dividir. Era un indicador exclusivamente visual: no intervenía en el cálculo del corte, la selección de mitad ni el procesamiento.
- Se conserva la línea roja de división, sus controles de arrastre y ajuste, las cajas verdes de recorte y toda la lógica de selección de la mitad activa.
- Cambio limitado a la representación del lienzo; no se modifican los algoritmos de detección, división, enderezado ni recorte.

## Validación
- Pendiente de comprobación visual en el navegador con escaneos reales.

---

# Cambios — 0.14.0-beta.4.6

- Separación del núcleo de procesamiento y detección en `image_processing.py`; la aplicación web y sus rutas quedan en `Manga_Splitter_Web.py`. Se mantienen los nombres de funciones y el flujo de procesamiento.
- Navegación directa a una página mediante número, además de los controles anterior/siguiente.
- Historial Deshacer/Rehacer por página para ajustes y operaciones manuales de recorte/división, con límite de 100 estados por página.
- Acción para igualar la altura de los recortes de las dos mitades: amplía el recorte vertical más pequeño, centrado y sin eliminar contenido, dentro de los límites de cada mitad.
- Se incluyen lanzadores Linux y Windows.

## Validación

Se ha comprobado la integridad del ZIP de origen. Las pruebas de sintaxis, importación, JavaScript y arranque se documentan en la entrega; la interfaz gráfica y exportación con escaneos reales requieren validación en el equipo del usuario.

---

# Historial de cambios

## 0.14.0-beta.4.5 (experimental)

### Rotación manual con botones
- Se elimina el menú desplegable de orientación del modo manual y se sustituye por tres botones directos: giro de 90° horario, 90° antihorario y 180°.
- Cada botón conserva los valores de rotación ya utilizados por el procesamiento; no se modifica el algoritmo de giro ni la orientación de lectura.
- El botón correspondiente a la rotación actual queda resaltado y expone su estado mediante `aria-pressed`.
- El selector general de orientación de la pantalla principal no se modifica.

### Validación
- Compilación Python correcta.
- Sintaxis JavaScript comprobada con Node.js.
- Pendiente comprobar la presentación y el uso de los botones en la interfaz real.

## 0.14.0-beta.4.4 (experimental)

### Correcciones de controles manuales
- «Copiar recorte manual desde esta página» aplica la caja de la página seleccionada y de las posteriores; nunca modifica páginas anteriores.
- El comportamiento se aplica tanto a páginas completas como a los recortes de las mitades de páginas divididas, respetando las cajas izquierda/derecha por separado.
- La cruceta central del enderezado queda desactivada por defecto en cada página.
- Ajustar el ángulo de enderezado ya no activa la cruceta automáticamente; solo aparece si el usuario la activa expresamente.
- No se modifican los algoritmos de enderezado, detección ni recorte.

### Validación pendiente
- Deben probarse en la interfaz la copia desde una página intermedia, la conservación de páginas anteriores y el estado inicial de la cruceta.

## 0.14.0-beta.4.3 (experimental)

### Previsualización del lienzo añadido
- La previsualización ahora amplía el lienzo visible cuando el recorte automático simétrico rebasa los límites del escaneo.
- El espacio añadido se representa en blanco, igual que en la exportación.
- Se conservan las coordenadas lógicas de la imagen enderezada; los offsets de visualización se aplican al dibujar las cajas y al convertir las posiciones del ratón.
- En dobles páginas divididas, cada mitad puede ampliar su propio lienzo y la línea divisoria se coloca entre ambos lienzos visibles. El arrastre de la línea compensa el padding añadido para no alterar el porcentaje de corte inicial.
- Los recortes manuales no reciben padding automático y siguen utilizando sus coordenadas anteriores.
- No se modifican los detectores, umbrales, agrupación de tinta ni el cálculo de las cajas automáticas.

### Validación reproducible
- Compilación Python correcta en el intérprete de trabajo (Python 3.13).
- Sintaxis JavaScript comprobada con Node.js.
- En los nueve escaneos del usuario, beta.4.3 con la opción desactivada devuelve la misma imagen, dimensiones y cajas automáticas que beta.4.2.
- En los nueve escaneos, la región del lienzo de previsualización correspondiente a la caja automática coincide píxel a píxel con la imagen preparada para exportar, tanto en páginas completas como en las dos mitades de la doble página dividida.
- Se comprobó que un recorte manual existente no activa la ampliación automática.
- No se ha podido validar la interacción visual completa en Chromium ni una instalación limpia/Windows en este entorno. Sigue siendo una beta experimental.

## 0.14.0-beta.4.2 (experimental)

### Igualación mediante ampliación del lienzo
- Nuevo experimento: cuando no existe espacio físico en un lado para igualar los márgenes, la caja de salida puede rebasar el escaneo y se añade un margen blanco en la exportación.
- La caja nueva siempre contiene íntegramente la caja de recorte anterior; no se eliminan píxeles que el recorte original conservaba.
- La ampliación horizontal y vertical se calcula de forma independiente.
- No se modifican los detectores, umbrales, agrupación de tinta ni el algoritmo de detección del contenido.
- La opción desactivada conserva las coordenadas anteriores.

### Pruebas y limitaciones
- Compilación Python correcta.
- Prueba de nueve escaneos: se han comprobado las cajas con la opción activada/desactivada y la materialización del lienzo blanco.
- En los casos que requieren ampliación, se ha verificado por comparación de píxeles que toda la región del recorte anterior queda preservada exactamente.
- En las dos dobles páginas se han probado también las mitades por separado.
- Esta beta es experimental: la previsualización visual de los márgenes añadidos y la exportación completa desde la interfaz aún requieren validación. No debe considerarse estable.


## 0.14.0-beta.4.1

### Corrección de márgenes simétricos
- Se corrige el ajuste que podía reducir el margen de seguridad original en uno de los lados y acercar el recorte a trazos periféricos.
- La simetría ahora se consigue ampliando únicamente el lado que tenga menos margen; nunca se estrecha la caja de recorte original.
- Si no existe espacio suficiente dentro de los límites detectados de la hoja/escaneo, se conserva el recorte original en ese eje y se renuncia a la simetría.
- No se modifican los detectores, las máscaras de contenido, los umbrales ni el algoritmo base de recorte.
- Con la opción desactivada, los resultados deben ser idénticos a beta 3/beta 4.

### Validación
- Comparación reproducible sobre nueve escaneos del usuario: beta 3, beta 4 con opción desactivada y beta 4.1 con opción desactivada/activada.
- En los nueve archivos, beta 4.1 desactivada coincide exactamente con beta 3 y beta 4 desactivada.
- En los cuatro casos en que beta 4 anterior reducía la caja, beta 4.1 ya no la reduce; en ningún caso la nueva caja es menor que la caja original de beta 4 desactivada.
- Compilación Python comprobada en el entorno de trabajo. No equivale a una validación en todas las versiones de Python ni en Windows.

## 0.14.0-beta.4

### Recorte con márgenes simétricos
- Se añade la opción «Igualar márgenes opuestos», desactivada por defecto.
- En el modo «Recortar a las viñetas», iguala el margen izquierdo con el derecho y el superior con el inferior. Las parejas horizontal y vertical se calculan de forma independiente.
- El ajuste se aplica después de detectar el contenido; no modifica el detector de bordes, sus umbrales ni la agrupación de contenido.
- Si el espacio disponible en uno de los lados no permite el margen solicitado, se reduce por igual el margen de ambos lados de esa pareja para no salir de los límites de la hoja/escaneo.
- La opción se aplica tanto a la previsualización como a la exportación automática. Los recortes manuales no se alteran.

### Compatibilidad
- La opción está desactivada por defecto. Con ella desactivada se conserva la ruta de recorte anterior.
- La opción solo afecta al modo «Recortar a las viñetas»; los modos «Esquinas de la página completa» y «Escaneo sobre fondo oscuro» mantienen su comportamiento.


## 0.14.0-beta.3

### Ajustes manuales y exportación
- Se reduce el grosor visual de la línea de corte manual sin reducir deliberadamente su zona de interacción.
- Los botones de ajuste de la división utilizan incrementos de -0,1 % y +0,1 %.
- Se incorpora limpieza de archivos de salida obsoletos para evitar que queden simultáneamente la imagen completa y sus dos mitades (o viceversa) al cambiar el modo de exportación. La limpieza respeta las condiciones de sobrescritura y reanudación implementadas en el código.

### Dependencias y lanzamiento
- Se conserva el conjunto de dependencias Python de la beta 1, que cubre todas las importaciones externas detectadas en el archivo beta 3.
- Los lanzadores comprueban que Tkinter/Tcl-Tk esté disponible antes de iniciar la aplicación y muestran instrucciones específicas si falta.
- Se mantiene CPython de 64 bits desde Python 3.10 y la instalación mediante wheels binarios.

### Validación y límites
- Compilación Python y análisis sintáctico para las gramáticas 3.10, 3.11, 3.12, 3.13 y 3.14.
- Importaciones principales y generación del esquema OpenAPI comprobadas en Python 3.13.
- Prueba HTTP de la página principal, favicon y OpenAPI con el host local permitido.
- Conversión JPEG de ida y vuelta con OpenCV.
- No se ha podido realizar una instalación limpia desde Internet ni validar los lanzadores en un Windows real o en Python 3.10/3.14.
- La detección automática de dobles páginas continúa siendo experimental; esta entrega no declara estable el detector.

## 0.14.0-beta.1
- Primera beta experimental del detector automático. La estable 0.13.0 permanece separada e intacta.


## 0.14.0-beta.4.18
- Recuperada como base la beta 4.15 para preservar el comportamiento normal del marco de recorte.
- Separadas las plantillas manuales A (dos mitades) y B (página completa) de las cajas automáticas de previsualización.
- Las cajas automáticas vuelven a mostrarse como marcos redimensionables, pero no se convierten en plantillas manuales al inicializar o cambiar geometría.
- Copia A→A y B→B basada en plantillas manuales explícitas; no modifica el modo contrario.
- Los cambios de modo conservan las plantillas independientes y reconstruyen únicamente la caja del modo de destino.
- No se modifican los algoritmos de detección, enderezado ni recorte automático.


## Experimento: enderezado combinado

- Añadido el modo experimental «Enderezado combinado» como cuarta opción.
- Combina las estimaciones geométrica y textual mediante confianza y consenso; prioriza un borde físico fiable y se abstiene ante desacuerdos sin ganador claro.
- Los modos geométrico y por texto mantienen sus rutas independientes.
- La selección por página y las cachés distinguen el nuevo método en previsualización y exportación.
