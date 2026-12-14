# Cobertura arbórea en 3D – provincias de RD

[![Abrir en Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Eliu0731/3dCobertura/blob/main/3dcobertura_colab.ipynb)

Mapas por provincia de la **probabilidad de cobertura arbórea** de la República Dominicana: la mediana (o la media) de la banda `trees` de **Google Dynamic World V1** en el periodo elegido, sobre el relieve (Copernicus GLO-30 por defecto), con los límites oficiales del IGN. Mismo diseño de trabajo que [zonasdevida](https://github.com/Eliu0731/zonasdevida) y [uso_cobertura](https://github.com/Eliu0731/uso_cobertura): cuaderno de Colab con un panel, Blender en GPU y créditos con el autor.

Inspirado en el tutorial de Milos Popovic ([3d-tree-cover-probability](https://github.com/milos-agathon/3d-tree-cover-probability)), llevado a Python.

Dos tipos de mapa, con la misma composición (título arriba a la izquierda, leyenda vertical de 0 al máximo redondeado, flecha norte, barra de escala y créditos abajo a la derecha):
- **3D con Blender** (`mapa_arboles.mapa_3d`): malla renderizada con Cycles y cámara cenital. La **altura** puede ser el relieve (DEM), la propia **probabilidad** (estilo Milos: donde hay más árboles sube más) o **DEM + probabilidad**, con una exageración ajustable; la **luz** puede ser el sol del noroeste con sombra sobre el suelo o un **HDRI** («Snow Field» de Poly Haven, CC0) sin sol, como en el tutorial.
- **2D rápido** (`mapa_arboles.mapa_2d`): el mismo color sobre relieve sombreado calculado en Python, en segundos y sin GPU.

**Capas opcionales**, en el 2D y en el 3D (casillas del panel, o argumentos de `generar`): **pueblos** (los más poblados, cuántos), **picos** (las cimas más altas con su altura, cuántos), **montañas** (nombres de sierras y cordilleras), **ríos** y **huella construida** (edificios). Vienen de GeoNames, OpenStreetMap y Overture Maps (`capas_geo.py`, el mismo módulo de zonasdevida), se descargan una vez por provincia y se guardan en `datos_capas/`; las fuentes de las capas activas se añaden a los créditos. Si una capa no se puede descargar, el mapa sale sin ella. En el 3D la cámara mira desde arriba, así que los rótulos caen en su sitio sobre el render.

Junto a cada mapa se escriben un **GeoTIFF** con la probabilidad (0–1) recortada a la provincia y un **CSV** con km² y % por rango de probabilidad (0–0.2, …, 0.8–1), el área con probabilidad ≥ 0.5 y la probabilidad media. Con «comparar», el 3D sale además con su 2D y una imagen con los dos lado a lado.

## Uso
**Colab:** abre `3dcobertura_colab.ipynb` (botón de arriba) y ejecuta las celdas **1 a 4** en orden:
1. Instalar.
2. Cargar el paquete (clona este repositorio).
3. Conectar Earth Engine: `ee.Authenticate()` abre la ventana de Google para dar acceso con tu cuenta (una vez por sesión).
4. **Panel para generar mapas** (`panel_arboles.mostrar()`), con su barra de progreso. Allí se escribe el **ID del proyecto de Google Cloud** con Earth Engine activado (se recuerda para la próxima vez) y se elige la provincia (las 32), el tipo (3D o 2D), el **año** y los **meses** de Dynamic World, la **composición** (mediana, por defecto, o media), la resolución de descarga (10, 20 o 30 m), el relieve, la calidad; en el 3D, la **altura** (DEM, probabilidad o los dos), la **exageración**, la **luz** (sol o HDRI) y la casilla para la comparación 2D/3D; la escala de la leyenda (automática, de 0 al máximo redondeado a 0.1 como Milos, o fija 0–0.8 / 0–1), título, subtítulo, elaboración y las **capas** que quieras encima del mapa (ver abajo).

El 3D usa **siempre la GPU** cuando la sesión la tiene (no hay casilla que activar); por eso el cuaderno se abre con **GPU T4**. Si la sesión no tiene GPU, el 3D se detiene antes de instalar Blender y explica cómo cambiar a T4 (Entorno de ejecución → Cambiar tipo de entorno → GPU T4); para seguir por CPU a propósito, marca «Permitir CPU». Al renderizar, la salida muestra «Render de Blender con: GPU OPTIX (…)» o avisa si fue por CPU. El 2D no necesita GPU.

Necesitas un proyecto de Google Cloud con la API de Earth Engine activada y registrado para Earth Engine (gratis para uso no comercial: https://code.earthengine.google.com/register).

**Python:**
```python
import mapa_arboles as ma
ma.generar("La Vega", tipo="2d", anio=2025, proyecto="mi-proyecto")                       # devuelve [imagen, _arboles.tif, _arboles.csv]
ma.generar("La Vega", tipo="3d", anio=2025, meses=(1, 4), proyecto="mi-proyecto",
           blender=ma.instalar_blender(), gpu=True, ancho=3000, muestras=32,
           pueblos=6, picos=4, montanas=3, rios=True, construida=False)                    # capas opcionales
ma.generar("La Vega", tipo="3d", anio=2024, proyecto="mi-proyecto", blender=ma.instalar_blender(),
           altura="prob", factor=1.0, luz="hdri", comparar=True)                     # estilo Milos: altura = probabilidad, HDRI, 2D/3D lado a lado
ma.generar("La Vega", tipo="2d", archivo_prob="mi_probabilidad.tif")                       # sin Earth Engine, con un GeoTIFF propio (0–1 o 0–100)
```
**Terminal:** `python mapa_arboles.py "La Vega" --tipo 2d --anio 2025 --proyecto mi-proyecto --pueblos 6 --picos 4 --rios` (otras opciones: `--media`, `--altura prob|ambos`, `--factor 1.5`, `--luz hdri`, `--comparar`)

Instalar dependencias: `pip install -r requirements.txt`. Blender se descarga con `mapa_arboles.instalar_blender()` (~350 MB, una vez) o se usa el módulo `bpy`.

## Cómo se obtienen los datos
- **Dynamic World** (`arboles.dynamic_world`): `ImageCollection("GOOGLE/DYNAMICWORLD/V1")` filtrada al rectángulo de la provincia y al periodo; mediana (por defecto, como Milos) o media de la banda `trees`; a 20 o 30 m se promedian los píxeles de 10 m (`reduceResolution`). Se descarga en UTM 19N (EPSG:32619) por teselas de 1024 px con `getDownloadURL` (GeoTIFF de 8 bits, valor × 250); si Earth Engine rechaza una tesela por memoria, tiempo o tamaño, se pide en cuatro partes, y cualquier otro error muestra el mensaje exacto de Earth Engine y se guarda en caché (`trabajo_3dcobertura/`), así que repetir la misma provincia y periodo no vuelve a pedir nada a Earth Engine.
- Los píxeles de la provincia que no tuvieron ninguna observación sin nubes en el periodo toman el valor del vecino más cercano; la salida dice cuántos fueron. Con pocos meses en zonas muy nubosas conviene ampliar el periodo.
- **Relieve** (`arboles.relieve`): Copernicus GLO-30 (AWS, por defecto), GEM-15 de Google (15 m) o AWS Terrain Tiles (SRTM), remuestreados a la misma rejilla.
- **Límites**: `provincias.gpkg` del IGN (campo `TOPONIMIA`).
- **Paleta**: la de Milos (#F3EFDE, #D0C78D, #D4A373, #97A664, #606C38, #405f35, #003724), llevada a 8 colores e interpolada como en ggplot (`arboles.PALETA`). La leyenda va de 0 al máximo de la provincia redondeado a 0.1, con marcas cada 0.1; también se puede fijar en 0–0.8 o 0–1.
- **HDRI**: `snow_field_2k.hdr` de Poly Haven (CC0), se descarga una vez a `trabajo_3dcobertura/hdri/`; si no se puede descargar, el 3D usa el sol.

## Créditos
Los mapas llevan «Fuente: Google Dynamic World V1 (periodo) y <DEM> | Límite: IGN | @elisaurysuárez | Inspirado en Milos Popovic» (igual en 2D y 3D); con capas activas se añaden, tras el DEM, «poblados y cimas: GeoNames», «ríos: OpenStreetMap» o «edificios: Overture Maps/OpenStreetMap». El autor por defecto es **@elisaurysuárez** (`arboles.AUTOR`); para otro nombre en un mapa, escríbelo en «Elaboración» del panel o pasa `autor=`; para cambiarlo siempre, `arboles.AUTOR = "…"`.

## Archivos
- `3dcobertura_colab.ipynb`: cuaderno (instalar, cargar, conectar Earth Engine, panel).
- `panel_arboles.py`: panel de ipywidgets.
- `mapa_arboles.py`: preparación de datos, mapas 2D y 3D, composición final y ayuda de Blender.
- `capas.py`: dibujo de pueblos, picos, montañas, ríos y huella construida; `capas_geo.py`: descarga y caché de esos datos.
- `arboles.py`: límite, rejilla, Earth Engine/Dynamic World, relieve, paleta y exportación.
- `render_bl.py`: escena de Blender (se ejecuta dentro de Blender); `gem15.py`: lectura del DTM GEM-15.
- `provincias.gpkg`: límites provinciales del IGN; `fuentes/`: Fira Sans y Liberation Serif (OFL).

## Datos y licencias
- Google Dynamic World V1 (CC BY 4.0): Brown, C. F. et al. (2022). *Dynamic World, Near real-time global 10 m land use land cover mapping*. Scientific Data 9, 251.
- Relieve: Copernicus GLO-30 (© DLR/Airbus, distribuido por la ESA); opcionalmente GEM-15 © Google (CC BY 4.0) o AWS Terrain Tiles.
- Límites: IGN (`provincias.gpkg`).
- Capas: GeoNames (CC BY 4.0), © colaboradores de OpenStreetMap (ODbL), Overture Maps Foundation (ODbL/CDLA).
- Iluminación HDRI: «Snow Field» de Poly Haven (CC0, https://polyhaven.com/a/snow_field).
- Idea y paleta: tutorial de Milos Popovic, https://github.com/milos-agathon/3d-tree-cover-probability.
- Tipografía: Fira Sans y Liberation Serif (carpeta `fuentes/`, licencia OFL).
