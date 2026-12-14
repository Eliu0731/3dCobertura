"""Panel interactivo (ipywidgets) para Colab: elegir la provincia y generar su mapa de cobertura arbórea (Dynamic World) en 3D o en 2D.

    import panel_arboles as pa
    pa.mostrar()

Antes hay que autenticar Earth Engine una vez por sesión (celda «Conectar Earth Engine» del cuaderno: ee.Authenticate()).
El panel pide el ID del proyecto de Google Cloud con Earth Engine y lo recuerda entre sesiones.
Blender usa siempre la GPU cuando la sesión la tiene; sin GPU, el 3D se detiene antes de instalar Blender salvo que se marque «Permitir CPU»."""
import datetime, os, subprocess, time, traceback

AQUI = os.path.dirname(os.path.abspath(__file__))
DEMS = {"Copernicus GLO-30 (30 m)": "cop30", "GEM-15 de Google (15 m, más detalle)": "gem15", "SRTM / Terrarium (~19 m)": "terrarium"}
RESOLUCION = {"10 m (nativa, más lenta)": 10, "20 m (recomendada)": 20, "30 m (rápida)": 30}
CALIDAD_3D = {"borrador (1800 px, 16 muestras)": (1800, 16), "buena (3000 px, 32 muestras)": (3000, 32), "alta (3600 px, 40 muestras)": (3600, 40)}
CALIDAD_2D = {"pantalla (3000 px)": 3000, "buena (4000 px)": 4000, "impresión (6000 px)": 6000}
ARCHIVO_PROYECTO = os.path.expanduser("~/.3dcobertura_proyecto")


def nombre_gpu():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True, timeout=10)
        return r.stdout.strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else None
    except Exception: return None


COMO_PONER_GPU = "Entorno de ejecución → Cambiar tipo de entorno → Acelerador de hardware: GPU T4 → Guardar"
MSG_SIN_GPU = ("Esta sesión de Colab no tiene GPU y el mapa 3D usa Blender, que por CPU tarda muchísimo más. "
               f"Cambia a GPU: {COMO_PONER_GPU}, y vuelve a ejecutar desde la celda 1. "
               "Si de verdad quieres seguir por CPU, marca «Permitir CPU» en el panel y vuelve a generar. El tipo «2D rápido» no necesita GPU.")


def proyecto_guardado():
    for v in (os.environ.get("EE_PROJECT"), os.environ.get("GOOGLE_CLOUD_PROJECT")):
        if v: return v
    try: return open(ARCHIVO_PROYECTO).read().strip()
    except Exception: return ""


def guardar_proyecto(p):
    try: open(ARCHIVO_PROYECTO, "w").write(p.strip())
    except Exception: pass


def generar_una(provincia, tipo="3d", anio=2025, meses=(1, 12), res=20, dem="cop30", proyecto=None, calidad=None, vmax="auto",
                titulo=None, subtitulo=None, autor=None, progreso=None, blender=None, gpu=None, carpeta="salidas_3dcobertura", trabajo="trabajo_3dcobertura",
                pueblos=0, picos=0, montanas=0, rios=False, construida=False, carpeta_datos="datos_capas",
                reductor="mediana", altura="dem", factor=1.0, luz="sol", comparar=False):
    """Genera UN mapa y devuelve [imagen, GeoTIFF, CSV]. tipo: "3d" (Blender) o "2d" (rápido). gpu=None: Blender usa la GPU si la sesión la tiene.
    Capas opcionales (en 2D y en 3D): pueblos y picos = cuántos (0 = ninguno), montanas = cuántas sierras, rios y construida = sí/no.
    reductor: "mediana" o "media". Solo 3D: altura ("dem", "prob", "ambos"), factor, luz ("sol", "hdri"), comparar (2D y 3D lado a lado)."""
    import mapa_arboles as ma
    if gpu is None: gpu = bool(nombre_gpu())
    if tipo == "3d":
        ancho, muestras = CALIDAD_3D.get(calidad, (1800, 16)); lado = 4000
    else:
        ancho, muestras = 1800, 16; lado = CALIDAD_2D.get(calidad, 4000)
    return ma.generar(provincia, tipo, anio, meses, res, dem, proyecto, vmax, titulo, subtitulo, autor, lado=lado, ancho=ancho, muestras=muestras,
                      gpu=gpu, blender=blender, carpeta=carpeta, trabajo=trabajo, progreso=progreso, mostrar=False,
                      pueblos=pueblos, picos=picos, montanas=montanas, rios=rios, construida=construida, carpeta_datos=carpeta_datos,
                      reductor=reductor, altura=altura, factor=factor, luz=luz, comparar=comparar)


def mostrar(carpeta="salidas_3dcobertura"):
    import ipywidgets as W
    from IPython.display import display, Image as IPImage, clear_output
    import arboles as ar
    ar.AUTENTICAR_SI_FALTA = False                       # la autenticación va en su propia celda (una ventana de Google no se abre bien desde un botón)
    estado = dict(blender=None, gpu=nombre_gpu())
    est = {"description_width": "130px"}; ancho = W.Layout(width="460px")
    hoy = datetime.date.today(); anios = list(range(hoy.year, 2015, -1))
    t_proy = W.Text(value=proyecto_guardado(), description="Proyecto de Cloud", placeholder="ID del proyecto con Earth Engine, p. ej. mi-proyecto-123", layout=ancho, style=est)
    dd_prov = W.Dropdown(options=ar.provincias(), description="Provincia", layout=ancho, style=est)
    tb_tipo = W.ToggleButtons(options=[("3D (Blender)", "3d"), ("2D rápido", "2d")], description="Tipo", style={"description_width": "130px", "button_width": "150px"})
    dd_anio = W.Dropdown(options=anios, value=hoy.year - 1, description="Año", layout=W.Layout(width="260px"), style=est)
    sl_mes = W.IntRangeSlider(value=(1, 12), min=1, max=12, step=1, description="Meses", layout=ancho, style=est)
    dd_res = W.Dropdown(options=list(RESOLUCION.items()), value=20, description="Resolución", layout=ancho, style=est)
    dd_dem = W.Dropdown(options=list(DEMS.items()), value="cop30", description="Relieve (DEM)", layout=ancho, style=est)
    dd_cal = W.Dropdown(options=list(CALIDAD_3D), description="Calidad", layout=ancho, style=est)
    dd_vmax = W.Dropdown(options=[("automática (máximo redondeado, como Milos)", "auto"), ("0 a 0.8", 0.8), ("0 a 1.0", 1.0)], value="auto",
                         description="Escala", layout=ancho, style=est)
    dd_red = W.Dropdown(options=[("Mediana de las escenas (como Milos)", "mediana"), ("Media de las escenas", "media")], value="mediana",
                        description="Composición", layout=ancho, style=est)
    dd_alt = W.Dropdown(options=[("Relieve (DEM)", "dem"), ("Probabilidad de árboles (estilo Milos)", "prob"), ("Relieve + probabilidad", "ambos")],
                        value="dem", description="Altura del 3D", layout=ancho, style=est)
    sl_fac = W.FloatSlider(value=1.0, min=0.25, max=3.0, step=0.25, description="Exageración", readout_format=".2f", layout=ancho, style=est)
    dd_luz = W.Dropdown(options=[("Sol del noroeste", "sol"), ("HDRI «Snow Field» de Poly Haven (estilo Milos)", "hdri")], value="sol",
                        description="Luz del 3D", layout=ancho, style=est)
    cb_compara = W.Checkbox(value=False, description="Además, el 2D y una imagen con los dos lado a lado", indent=False)
    caja_3d = W.VBox([dd_alt, sl_fac, dd_luz, cb_compara])
    t_tit = W.Text(value="", description="Título", placeholder="vacío = «Cobertura arbórea: <provincia>»", layout=ancho, style=est)
    t_sub = W.Text(value="", description="Subtítulo", placeholder="vacío = probabilidad (mediana o media), fuente y periodo", layout=ancho, style=est)
    t_aut = W.Text(value="", description="Elaboración", placeholder="vacío = @elisaurysuárez (arboles.AUTOR)", layout=ancho, style=est)
    cb_pueblos = W.Checkbox(value=False, description="Pueblos", indent=False); cb_picos = W.Checkbox(value=False, description="Picos", indent=False)
    cb_mont = W.Checkbox(value=False, description="Montañas", indent=False); cb_rios = W.Checkbox(value=False, description="Ríos", indent=False)
    cb_cons = W.Checkbox(value=False, description="Huella construida", indent=False)
    n_pue = W.BoundedIntText(value=6, min=1, max=20, description="cuántos", layout=W.Layout(width="150px"), style={"description_width": "60px"})
    n_pic = W.BoundedIntText(value=4, min=1, max=15, description="cuántos", layout=W.Layout(width="150px"), style={"description_width": "60px"})
    capas_lbl = W.HTML("<span style='font:12px sans-serif;color:#555'>Capas opcionales, en 2D y en 3D (GeoNames / OpenStreetMap / Overture Maps; "
                       "se descargan una vez por provincia y se añaden a los créditos):</span>")
    capas_caja = W.VBox([capas_lbl, W.HBox([cb_pueblos, n_pue, cb_picos, n_pic]), W.HBox([cb_mont, cb_rios, cb_cons])])
    cb_cpu = W.Checkbox(value=False, description="Permitir CPU (mucho más lento)", indent=False)
    cb_desc = W.Checkbox(value=True, description="Descargar al terminar", indent=False)
    # sin casilla de GPU: Blender usa siempre la GPU cuando la sesión la tiene; esto solo informa
    html_gpu = W.HTML(f"<span style='font:12px sans-serif;color:#2a7'><b>GPU detectada: {estado['gpu']}</b>. Blender la usará.</span>" if estado["gpu"] else
                      "<span style='font:12px sans-serif;color:#b00'><b>Sin GPU en esta sesión.</b> El 3D se detendrá antes de empezar. "
                      f"Para usar la GPU: {COMO_PONER_GPU}, y vuelve a ejecutar desde la celda 1. Para seguir por CPU a propósito, marca «Permitir CPU».</span>")
    b_gen = W.Button(description="Generar mapa", button_style="primary", icon="map", layout=W.Layout(width="200px"))
    barra = W.FloatProgress(value=0, min=0, max=1, description="Progreso", bar_style="info", layout=W.Layout(width="540px"), style=est)
    etq = W.HTML("<span style='font:12px sans-serif;color:#555'>En espera</span>")
    out = W.Output()
    hist = W.Dropdown(options=[], description="Ya generados", layout=W.Layout(width="540px"), style=est)
    b_redesc = W.Button(description="Descargar", icon="download", layout=W.Layout(width="130px"))

    def prog(f, t=""):
        barra.value = max(0.0, min(1.0, f)); etq.value = f"<span style='font:12px sans-serif;color:#333'><b>{int(barra.value * 100)} %</b> · {t}</span>"

    def cambia_tipo(_):
        es3d = tb_tipo.value == "3d"
        dd_cal.options = list(CALIDAD_3D if es3d else CALIDAD_2D)
        dd_cal.value = "borrador (1800 px, 16 muestras)" if es3d else "buena (4000 px)"
        html_gpu.layout.display = "" if es3d else "none"
        caja_3d.layout.display = "" if es3d else "none"
        cb_cpu.layout.display = "" if es3d and not estado["gpu"] else "none"
    tb_tipo.observe(cambia_tipo, names="value"); cambia_tipo(None)

    def descargar(arch):
        try:
            from google.colab import files
            for a in arch:
                if os.path.exists(a): files.download(a)
        except ImportError: print("(fuera de Colab: los archivos quedan en", os.path.abspath(carpeta), ")")

    def refrescar_hist():
        hist.options = sorted(f for f in os.listdir(carpeta) if f.endswith(".jpg") and not f.startswith("_")) if os.path.isdir(carpeta) else []

    def generar(_):
        b_gen.disabled = True; barra.bar_style = "info"; prog(0.0, "Iniciando…")
        with out:
            clear_output(); prov, tipo, t0 = dd_prov.value, tb_tipo.value, time.time()
            proyecto = t_proy.value.strip()
            if not proyecto:
                barra.bar_style = "warning"; etq.value = "<span style='font:12px sans-serif;color:#b00'><b>Falta el proyecto de Cloud.</b></span>"
                print("Escribe el ID de tu proyecto de Google Cloud con Earth Engine activado (por ejemplo «mi-proyecto-123») y vuelve a generar.")
                b_gen.disabled = False; return
            guardar_proyecto(proyecto)
            if tipo == "3d" and not estado["gpu"] and not cb_cpu.value:          # se detiene antes de instalar Blender
                barra.bar_style = "warning"; barra.value = 0
                etq.value = "<span style='font:12px sans-serif;color:#b00'><b>Detenido: no hay GPU.</b> Cambia a GPU T4, marca «Permitir CPU» o usa «2D rápido».</span>"
                print(MSG_SIN_GPU); b_gen.disabled = False; return
            try:
                if tipo == "3d" and estado.get("blender") is None:
                    import mapa_arboles as ma
                    prog(0.01, "Instalando Blender (una sola vez por sesión, ≈1 min)…")
                    print("Instalando Blender (una sola vez por sesión, ≈1 min)…"); estado["blender"] = ma.instalar_blender()
                print(f"Generando mapa {'3D' if tipo == '3d' else '2D'} de {dd_prov.label} ({ar.texto_periodo(dd_anio.value, sl_mes.value)})…")
                arch = generar_una(prov, tipo, dd_anio.value, sl_mes.value, dd_res.value, dd_dem.value, proyecto, dd_cal.value, dd_vmax.value,
                                   t_tit.value.strip() or None, t_sub.value.strip() or None, t_aut.value.strip() or None,
                                   progreso=prog, blender=estado["blender"], gpu=bool(estado["gpu"]), carpeta=carpeta,
                                   pueblos=(n_pue.value if cb_pueblos.value else 0), picos=(n_pic.value if cb_picos.value else 0),
                                   montanas=(3 if cb_mont.value else 0), rios=cb_rios.value, construida=cb_cons.value,
                                   reductor=dd_red.value, altura=dd_alt.value, factor=sl_fac.value, luz=dd_luz.value, comparar=cb_compara.value)
                from PIL import Image
                Image.MAX_IMAGE_PIXELS = None
                im = Image.open(arch[0]); im.thumbnail((1300, 1300)); vp = os.path.join(carpeta, "_vista.jpg"); im.convert("RGB").save(vp, quality=90); display(IPImage(vp))
                print(f"Listo en {(time.time() - t0) / 60:.1f} min: {', '.join(os.path.basename(a) for a in arch)}")
                refrescar_hist(); barra.bar_style = "success"; prog(1.0, f"Listo en {(time.time() - t0) / 60:.1f} min")
                if cb_desc.value: descargar(arch)
            except BaseException as e:
                if isinstance(e, KeyboardInterrupt): raise
                barra.bar_style = "danger"; etq.value = "<span style='font:12px sans-serif;color:#b00'>Falló (ver detalle abajo)</span>"
                print("Falló:", str(e)[:600] if isinstance(e, SystemExit) else repr(e)[:400])
                if not isinstance(e, SystemExit): traceback.print_exc()
        b_gen.disabled = False
    b_gen.on_click(generar)

    def redescargar(_):
        with out:
            if hist.value:
                base = os.path.splitext(os.path.join(carpeta, hist.value))[0]
                descargar([os.path.join(carpeta, hist.value), base + "_arboles.tif", base + "_arboles.csv"])
    b_redesc.on_click(redescargar); refrescar_hist()
    panel = W.VBox([W.HTML("<h3>Mapas de cobertura arbórea (Dynamic World)</h3><div style='font:12px sans-serif;color:#555'>Escribe tu proyecto de Google Cloud, "
                           "elige la provincia, el tipo de mapa, el periodo y las capas que quieras, y pulsa <b>Generar mapa</b>. Cada mapa trae también un GeoTIFF con la probabilidad y "
                           "una tabla de km² por rango. Puedes repetir con otra provincia las veces que quieras.</div>"),
                    t_proy, dd_prov, tb_tipo, W.HBox([dd_anio]), sl_mes, dd_red, dd_res, dd_dem, dd_cal, caja_3d, dd_vmax, t_tit, t_sub, t_aut, capas_caja, html_gpu,
                    W.HBox([cb_cpu, cb_desc]), b_gen, barra, etq, out, W.HBox([hist, b_redesc])])
    display(panel)
    return dict(provincia=dd_prov, tipo=tb_tipo, generar=generar, panel=panel,
                estilo=dict(composicion=dd_red, altura=dd_alt, exageracion=sl_fac, luz=dd_luz, comparar=cb_compara, escala=dd_vmax),
                capas=dict(pueblos=cb_pueblos, n_pueblos=n_pue, picos=cb_picos, n_picos=n_pic, montanas=cb_mont, rios=cb_rios, construida=cb_cons))
