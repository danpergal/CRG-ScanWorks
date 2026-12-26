# CRG ScanWorks

Aplicación para preparar escaneos de cómics y manga: endereza, recorta y divide las páginas, iguala su tamaño y las exporta en JPG o CBZ. Funciona en tu ordenador, desde el navegador, y no envía ninguna imagen a Internet.

> **Versión beta (1.1.0-beta.8).** Se ha probado en Linux. Está preparada para Windows, pero **todavía no se ha probado en un equipo con Windows**. Si la pruebas, cuenta cómo ha ido en [Issues](https://github.com/danpergal/CRG-ScanWorks/issues).

![Revisión de todas las páginas en cuadrícula](docs/revision.png)

*Las páginas de la captura son dibujos de muestra generados para esta presentación.*

## Qué hace

- **Rotación automática** de las páginas tumbadas o boca abajo, según su texto.
- **División de páginas dobles** por el lomo. Si el dibujo lo cruza, la página se deja entera.
- **Unión de dobles escaneadas en dos veces**, encajando el dibujo que se repite junto al pliegue.
- **Enderezado y recorte** del fondo del escáner, los bordes negros y las hojas que asoman.
- **Tamaño igualado** en todo el cómic y **contraste** opcional para aclarar el papel y oscurecer la tinta.
- **Revisión en cuadrícula** que señala las páginas dudosas, y un editor para corregirlas a mano.
- **Perfiles** para guardar tus ajustes.

Los escaneos originales nunca se modifican.

## Descarga e instalación

Descarga el ZIP de la aplicación desde [Releases](https://github.com/danpergal/CRG-ScanWorks/releases) y extráelo completo en una carpeta.

Necesitas [Python](https://www.python.org/downloads/) de 64 bits, versión 3.10 o posterior (mejor 3.11 o posterior), con Tcl/Tk. El primer inicio descarga las dependencias, así que hace falta conexión a Internet; los siguientes no la necesitan.

### Windows

1. Instala Python con la opción «Tcl/Tk and IDLE» marcada.
2. Haz doble clic en `iniciar_windows.bat`.
3. Si Windows avisa de que ha protegido el equipo, pulsa «Más información» y «Ejecutar de todas formas». El aviso sale porque el archivo no lleva firma.

Deja abierta la ventana negra mientras uses la aplicación.

### Linux

```bash
bash iniciar_linux.sh
```

En Debian, Ubuntu y LMDE puede hacer falta instalar antes `python3-tk` y `python3-venv`.

## Primeros pasos

1. Elige la carpeta de los escaneos en **Entrada**. El resultado se guarda en la subcarpeta `Procesadas`, salvo que elijas otra.
2. Elige el sentido de lectura en **Orientación**: oriental para manga, occidental para el resto.
3. Marca **Empaquetar en .cbz** si quieres un archivo para tu lector de cómics.
4. Pulsa **Revisar todas las páginas**, corrige las dudosas y pulsa **Exportar todo**.

![Pantalla principal](docs/pantalla_principal.png)

Todas las opciones se explican en [LEEME.txt](LEEME.txt), y los cambios de cada versión, en [CHANGELOG.md](CHANGELOG.md).

## Pruebas

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests
```

## Licencia

Copyright (C) 2026 Danpergal84

CRG ScanWorks se distribuye bajo la [Licencia Pública General de GNU, versión 3](LICENSE). Puedes usarlo, modificarlo y compartirlo; si distribuyes una versión modificada, debes hacerlo con la misma licencia y ofrecer su código. Se ofrece sin ninguna garantía.

El modelo `modelos/orientacion_texto.onnx` procede de [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR), en el formato que distribuye [RapidOCR](https://github.com/RapidAI/RapidOCR), y conserva su [licencia Apache 2.0](modelos/LICENCIA.txt).
