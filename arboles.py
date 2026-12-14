"""Datos de los mapas de cobertura arbórea: límite de la provincia (IGN), rejilla UTM, probabilidad de árboles de Google Dynamic World V1
(Earth Engine), relieve (Copernicus GLO-30, GEM-15 o Terrarium), paleta y exportación (GeoTIFF + CSV).

    import arboles as ar
    ar.conectar_ee("mi-proyecto-de-cloud")
    geom = ar.limite("La Vega"); R = ar.rejilla(geom, 20)
    prob = ar.dynamic_world(R, 2025)          # 0..1, NaN fuera de la cobertura
    z = ar.relieve(R, "cop30")

Todo se trabaja en EPSG:32619 (UTM 19N cubre toda la República Dominicana).
"""
import glob, hashlib, io, math, os, re, threading, time, unicodedata
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from scipy import ndimage as ndi

AQUI = os.path.dirname(os.path.abspath(__file__))
LIMITES = os.path.join(AQUI, "provincias.gpkg")
CAMPO = "TOPONIMIA"
EPSG = 32619
AUTOR = "@elisaurysuárez"              # autor de los créditos si no se pasa otro (arboles.AUTOR = "...")
FUENTE_LIMITE = "IGN"
DW = "GOOGLE/DYNAMICWORLD/V1"
NOMBRES_DEM = {"cop30": "Copernicus GLO-30", "gem15": "GEM-15 © Google (CC BY 4.0)", "terrarium": "AWS Terrain Tiles (SRTM)"}
UA = {"User-Agent": "3dcobertura/1.0"}
AUTENTICAR_SI_FALTA = True              # el panel lo pone en False: allí la autenticación se hace en su propia celda del cuaderno

# Paleta de la probabilidad (crema -> ocre claro -> verde -> verde muy oscuro), con los valores de la escala 0–0.8 de la muestra.
# Paleta del tutorial de Milos Popovic (3d-tree-cover-probability), de claro (poca cobertura) a oscuro (bosque denso).
# Como en R: colorRampPalette(...)(8) da 8 colores, y ggplot (scale_fill_gradientn) los reparte por igual entre 0 y el máximo,
# interpolando en el espacio CIELAB.
PALETA_HEX = ["#F3EFDE", "#D0C78D", "#D4A373", "#97A664", "#606C38", "#405f35", "#003724"]


def _hex(h): return tuple(int(h[k:k + 2], 16) for k in (1, 3, 5))


def _rampa_rgb(cols, n):                                        # colorRampPalette(cols)(n): interpolación lineal en RGB
    c = np.array([_hex(h) for h in cols], np.float64); t = np.linspace(0, 1, len(cols)); u = np.linspace(0, 1, n)
    return np.round(np.stack([np.interp(u, t, c[:, k]) for k in range(3)], -1))


def _a_lab(rgb):
    c = np.asarray(rgb, np.float64) / 255; c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    xyz = c @ np.array([[0.4124564, 0.2126729, 0.0193339], [0.3575761, 0.7151522, 0.1191920], [0.1804375, 0.0721750, 0.9503041]])
    xyz = xyz / np.array([0.95047, 1.0, 1.08883]); f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def _de_lab(lab):
    L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]; fy = (L + 16) / 116; fx = fy + a / 500; fz = fy - b / 200
    inv = lambda f: np.where(f ** 3 > 216 / 24389, f ** 3, (116 * f - 16) / (24389 / 27))
    xyz = np.stack([inv(fx), inv(fy), inv(fz)], -1) * np.array([0.95047, 1.0, 1.08883])
    c = xyz @ np.array([[3.2404542, -0.9692660, 0.0556434], [-1.5371385, 1.8760108, -0.2040259], [-0.4985314, 0.0415560, 1.0572252]])
    c = np.where(c > 0.0031308, 1.055 * np.clip(c, 0, None) ** (1 / 2.4) - 0.055, 12.92 * c)
    return np.clip(c * 255, 0, 255)


PALETA = _rampa_rgb(PALETA_HEX, 8)                              # los 8 colores del mapa, repartidos por igual de 0 al máximo de la escala
_LUT = _de_lab(np.stack([np.interp(np.linspace(0, 1, 1024), np.linspace(0, 1, len(PALETA)), _a_lab(PALETA)[:, k]) for k in range(3)], -1)).astype(np.float32)
CORTES = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)  # rangos de la tabla de áreas


def nombre_dem(dem):
    return NOMBRES_DEM.get(str(dem or "cop30").strip(), "DEM propio")


def _norm(t):
    return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", str(t).lower()).encode("ascii", "ignore").decode()).strip()


def slug(s):
    return _norm(s).replace(" ", "_")


def bonito(n):
    """«SAN JOSÉ DE OCOA» -> «San José de Ocoa»."""
    return str(n).title().replace(" De ", " de ").replace(" Del ", " del ")


# ---------------------------------------------------------------- límites y rejilla
def provincias():
    """Lista [(etiqueta, valor)] de las 32 provincias del IGN, en orden alfabético."""
    from pyogrio import raw
    _, _, _, campos = raw.read(LIMITES, read_geometry=False, columns=[CAMPO])
    nombres = sorted(set(str(v) for v in campos[0]), key=_norm)
    return [(bonito(n), n) for n in nombres]


def limite(provincia):
    """Geometría shapely (EPSG:32619) de la provincia en provincias.gpkg (IGN). Acepta mayúsculas/minúsculas y sin tildes."""
    import shapely
    from shapely.ops import unary_union
    from pyogrio import raw
    meta, _, geom, campos = raw.read(LIMITES, force_2d=True)
    col = campos[list(meta["fields"]).index(CAMPO)]
    sel = [shapely.from_wkb(g) for g, v in zip(geom, col) if g is not None and _norm(v) == _norm(provincia)]
    if not sel: raise SystemExit(f"«{provincia}» no está en {os.path.basename(LIMITES)}. Valores: {sorted(set(map(str, col)))}")
    return unary_union([shapely.make_valid(g) for g in sel])


def rejilla(geom, res=20, borde=400):
    """Rejilla UTM alineada a `res` que cubre la provincia con un borde: dict(X0, Y1, W, H, RES)."""
    x0, y0, x1, y1 = geom.bounds
    X0 = math.floor((x0 - borde) / res) * res; Y0 = math.floor((y0 - borde) / res) * res
    X1 = math.ceil((x1 + borde) / res) * res; Y1 = math.ceil((y1 + borde) / res) * res
    return dict(X0=float(X0), Y1=float(Y1), W=int((X1 - X0) // res), H=int((Y1 - Y0) // res), RES=float(res))


def transform(R):
    from rasterio.transform import from_origin
    return from_origin(R["X0"], R["Y1"], R["RES"], R["RES"])


def mascara(geom, R, sobre=2):
    """Fracción (0..1) de cada píxel dentro de la provincia, con bordes suavizados (rasteriza a 1/sobre del píxel y promedia)."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    H, W = R["H"] * sobre, R["W"] * sobre; r = R["RES"] / sobre
    m = rasterize([(geom, 1)], out_shape=(H, W), transform=from_origin(R["X0"], R["Y1"], r, r), fill=0, dtype="uint8")
    return m.reshape(R["H"], sobre, R["W"], sobre).mean((1, 3)).astype(np.float32)


def bbox_ll(R, margen=0.0):
    from pyproj import Transformer
    t = Transformer.from_crs(EPSG, 4326, always_xy=True)
    X1 = R["X0"] + R["W"] * R["RES"]; Y0 = R["Y1"] - R["H"] * R["RES"]
    ll = [t.transform(x, y) for x in (R["X0"], X1) for y in (Y0, R["Y1"])]
    return (min(p[0] for p in ll) - margen, min(p[1] for p in ll) - margen, max(p[0] for p in ll) + margen, max(p[1] for p in ll) + margen)


# ---------------------------------------------------------------- Earth Engine / Dynamic World
def conectar_ee(proyecto=None):
    """Inicializa Earth Engine con el proyecto de Google Cloud. Si no hay credenciales, pide autenticarse (en Colab abre la ventana de Google)."""
    import ee
    proyecto = (proyecto or os.environ.get("EE_PROJECT") or os.environ.get("GOOGLE_CLOUD_PROJECT") or "").strip() or None
    if not proyecto: raise SystemExit("Falta el ID del proyecto de Google Cloud con Earth Engine activado (p. ej. «mi-proyecto-123»).")
    try:
        ee.Initialize(project=proyecto)
    except Exception as e:
        t = str(e).lower()
        if not any(k in t for k in ("credential", "authenticate", "authorize", "token")):
            raise SystemExit(f"Earth Engine rechazó el proyecto «{proyecto}»: {str(e)[:300]}\n"
                             "Revisa que el proyecto tenga la API de Earth Engine activada y registrado su uso (code.earthengine.google.com/register).")
        if not AUTENTICAR_SI_FALTA:
            raise SystemExit("Earth Engine no tiene credenciales en esta sesión. Ejecuta la celda «3. Conectar Earth Engine», acepta el acceso "
                             "con tu cuenta de Google y vuelve a pulsar Generar mapa.")
        ee.Authenticate(); ee.Initialize(project=proyecto)
    os.environ["EE_PROJECT"] = proyecto
    return proyecto


def periodo(anio, meses=(1, 12)):
    """('AAAA-MM-01', 'AAAA-MM-01') con fin exclusivo, para filterDate."""
    m0, m1 = int(meses[0]), int(meses[1])
    fin = f"{anio + 1}-01-01" if m1 == 12 else f"{anio}-{m1 + 1:02d}-01"
    return f"{anio}-{m0:02d}-01", fin


def texto_periodo(anio, meses=(1, 12)):
    M = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
    m0, m1 = int(meses[0]), int(meses[1])
    return str(anio) if (m0, m1) == (1, 12) else (f"{M[m0 - 1]} {anio}" if m0 == m1 else f"{M[m0 - 1]}–{M[m1 - 1]} {anio}")


def _tiff_a_array(contenido):
    import rasterio
    from rasterio.io import MemoryFile
    with MemoryFile(contenido) as mf, mf.open() as s: return s.read(1)


def _error_ee(r):
    """Mensaje de error que Earth Engine manda en el cuerpo de una respuesta HTTP fallida (JSON {"error": {"message": ...}})."""
    try:
        d = r.json(); e = d.get("error", d) if isinstance(d, dict) else d
        return str(e.get("message", e) if isinstance(e, dict) else e).strip()
    except Exception:
        return (r.text or "").strip()[:400]


# errores de Earth Engine que se arreglan pidiendo un trozo más pequeño (memoria, tiempo, tamaño de la petición)
_PARTIR = re.compile(r"memory|timed out|timeout|too large|too many|must be less|exceed|limit|payload|capacity", re.I)


def dynamic_world(R, anio=2025, meses=(1, 12), trabajo="trabajo_3dcobertura", nombre="prov", tesela=1024, hilos=6, progreso=None, minimo=128,
                  reductor="mediana"):
    """Probabilidad de la banda «trees» de Dynamic World V1 en el periodo (mediana de las escenas, como el tutorial de Milos, o media), sobre la rejilla R (0..1; NaN donde no hubo observaciones).
    Se descarga por teselas con getDownloadURL (GeoTIFF uint8, valor×250, rejilla explícita con crs_transform) y se guarda en caché.
    Si Earth Engine rechaza una tesela por memoria, tiempo o tamaño, se parte en cuatro y se piden las partes (hasta `minimo` px de lado).
    Cualquier otro error muestra el mensaje que devuelve Earth Engine."""
    import ee, httpx
    P = progreso or (lambda f, t="": None)
    ini, fin = periodo(anio, meses); res = int(R["RES"])
    os.makedirs(trabajo, exist_ok=True)
    med = str(reductor).startswith("med") and not str(reductor).startswith("media")
    cache = os.path.join(trabajo, f"{nombre}_dw_{'mediana' if med else 'media'}_{ini}_{fin}_{res}m_{R['W']}x{R['H']}.npy")
    if os.path.exists(cache):
        P(0.45, "Probabilidad de árboles ya descargada (caché)"); return np.load(cache)
    lon0, lat0, lon1, lat1 = bbox_ll(R, 0.01)
    region = ee.Geometry.Rectangle([lon0, lat0, lon1, lat1], None, False)
    col = ee.ImageCollection(DW).filterBounds(region).filterDate(ini, fin)
    n = int(col.size().getInfo())
    if n == 0: raise SystemExit(f"Dynamic World no tiene imágenes de esta zona entre {ini} y {fin}. Prueba otro año u otros meses.")
    print(f"Dynamic World: {n} escenas entre {ini} y {fin}; rejilla {R['W']}×{R['H']} a {res} m")
    img = (col.select("trees").median() if med else col.select("trees").mean()).setDefaultProjection(crs=f"EPSG:{EPSG}", scale=10)
    if res > 10: img = img.reduceResolution(ee.Reducer.mean(), maxPixels=1024)
    img = img.multiply(250).round().unmask(255).toUint8()
    out = np.full((R["H"], R["W"]), 255, np.uint8)
    teselas = [(r0, c0, min(tesela, R["H"] - r0), min(tesela, R["W"] - c0)) for r0 in range(0, R["H"], tesela) for c0 in range(0, R["W"], tesela)]
    partidas = [0]; candado = threading.Lock()

    def url_de(r0, c0, h, w):
        x0 = R["X0"] + c0 * res; y1 = R["Y1"] - r0 * res
        with candado:                                                      # el cliente de EE no es seguro entre hilos
            return img.getDownloadURL({"crs": f"EPSG:{EPSG}", "crs_transform": [res, 0, x0, 0, -res, y1], "dimensions": f"{w}x{h}", "format": "GEO_TIFF"})

    def bajar(r0, c0, h, w):
        """Baja la tesela y la escribe en `out`. Reintenta errores pasajeros; parte la tesela si EE la rechaza por memoria o tamaño."""
        err = None
        for k in range(5):
            try:
                r = httpx.get(url_de(r0, c0, h, w), timeout=600, follow_redirects=True, headers=UA)
            except Exception as e:                                         # red o EE al pedir la URL
                err = repr(e)[:300]; time.sleep(2 + 3 * k); continue
            if r.status_code == 200:
                a = _tiff_a_array(r.content); out[r0:r0 + h, c0:c0 + w] = a[:h, :w]; return
            msg = _error_ee(r); err = f"HTTP {r.status_code}: {msg}"
            if r.status_code in (429, 500, 502, 503, 504):                  # demasiadas peticiones o fallo del servidor: esperar y repetir
                time.sleep(3 + 5 * k); continue
            if _PARTIR.search(msg) and max(h, w) > minimo:                 # demasiado grande para EE: cuatro partes
                partidas[0] += 1; h2, w2 = (h + 1) // 2, (w + 1) // 2
                for rr, cc, hh, ww in ((r0, c0, h2, w2), (r0, c0 + w2, h2, w - w2), (r0 + h2, c0, h - h2, w2), (r0 + h2, c0 + w2, h - h2, w - w2)):
                    if hh > 0 and ww > 0: bajar(rr, cc, hh, ww)
                return
            break                                                          # otro error de la petición: no sirve repetir
        raise RuntimeError(f"Earth Engine no entregó una tesela de Dynamic World ({w}×{h} px): {err}"[:900])

    hechos = 0
    with ThreadPoolExecutor(hilos) as ex:
        futs = [ex.submit(bajar, *t) for t in teselas]
        for f in futs:
            f.result(); hechos += 1
            P(0.08 + 0.37 * hechos / len(teselas), f"Bajando Dynamic World: tesela {hechos} de {len(teselas)}")
    if partidas[0]: print(f"  ({partidas[0]} teselas eran grandes para Earth Engine y se pidieron en partes)")
    prob = np.where(out == 255, np.nan, out.astype(np.float32) / 250.0).astype(np.float32)
    np.save(cache, prob); return prob


def leer_prob(archivo, R):
    """Probabilidad (0..1) desde un GeoTIFF propio (cualquier CRS; valores 0–1 o 0–100), remuestreada a la rejilla R."""
    import rasterio
    from rasterio.warp import reproject, Resampling
    z = np.full((R["H"], R["W"]), np.nan, np.float32)
    with rasterio.open(archivo) as s:
        reproject(rasterio.band(s, 1), z, dst_transform=transform(R), dst_crs=f"EPSG:{EPSG}", resampling=Resampling.average,
                  src_nodata=s.nodata, dst_nodata=np.nan)
    if np.nanmax(z) > 1.5: z = z / 100.0
    return z


def rellenar(prob, dentro):
    """Píxeles sin observaciones dentro de la provincia -> valor del vecino más cercano con dato. Devuelve (prob, nº rellenados)."""
    vacio = np.isnan(prob)
    n = int((vacio & dentro).sum())
    if vacio.any() and not vacio.all():
        prob = prob[tuple(ndi.distance_transform_edt(vacio, return_distances=False, return_indices=True))]
    return np.nan_to_num(prob, nan=0.0).astype(np.float32), n


# ---------------------------------------------------------------- relieve
def _terrarium(bb, z=13):
    """Mosaico de teselas AWS Terrarium (SRTM) que cubre bb=(lon0, lat0, lon1, lat1). Devuelve (alturas, transform en Web Mercator)."""
    import httpx
    from PIL import Image
    from rasterio.transform import from_origin
    n = 2 ** z; tx = lambda lo: (lo + 180) / 360 * n; ty = lambda la: (1 - math.asinh(math.tan(math.radians(la))) / math.pi) / 2 * n
    x0, x1 = int(tx(bb[0])) - 1, int(tx(bb[2])) + 1; y0, y1 = int(ty(bb[3])) - 1, int(ty(bb[1])) + 1
    mos = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256), np.float32)

    def pedir(xy):
        x, y = xy; url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"; err = None
        for k in range(5):
            try:
                r = httpx.get(url, timeout=60, follow_redirects=True); r.raise_for_status()
                a = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), np.float32); return x, y, a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
            except Exception as e:
                err = e; time.sleep(1 + k)
        raise err
    with ThreadPoolExecutor(8) as ex:
        for x, y, a in ex.map(pedir, [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]):
            mos[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = a
    c = 2 * math.pi * 6378137.0; res = c / (256 * n)
    return mos, from_origin(x0 * 256 * res - c / 2, c / 2 - y0 * 256 * res, res, res)


def relieve(R, dem="cop30", trabajo="trabajo_3dcobertura", nombre="prov"):
    """Alturas (m) en la rejilla R. dem: "cop30" (Copernicus GLO-30, defecto), "gem15" (Google, 15 m), "terrarium" (AWS/SRTM, ~19 m)
    o GeoTIFF propios (cualquier CRS) separados por ";". Se guarda en caché."""
    import httpx, rasterio
    from rasterio.warp import reproject, Resampling
    fuente = str(dem or "cop30").strip()
    clave = fuente if fuente in NOMBRES_DEM else "propio_" + hashlib.md5(fuente.encode()).hexdigest()[:8]
    os.makedirs(trabajo, exist_ok=True)
    df = os.path.join(trabajo, f"{nombre}_dem_{clave}_{int(R['RES'])}m_{R['W']}x{R['H']}.npy")
    if os.path.exists(df): return np.load(df)
    bb = bbox_ll(R); tf = transform(R); H, W = R["H"], R["W"]; z = np.full((H, W), np.nan, np.float32)

    def poner(src_band, **kw):
        tmp = np.full((H, W), np.nan, np.float32)
        reproject(src_band, tmp, dst_transform=tf, dst_crs=f"EPSG:{EPSG}", resampling=Resampling.bilinear, dst_nodata=np.nan, **kw)
        m = np.isnan(z) & ~np.isnan(tmp); z[m] = tmp[m]
    if fuente == "gem15":
        import gem15
        for u in gem15.fuentes(bb):
            with gem15.abrir(u, trabajo) as s_: poner(rasterio.band(s_, 1), src_nodata=(np.nan if s_.nodata is None else s_.nodata))
    elif fuente == "terrarium":
        mos, tf_m = _terrarium(bb); poner(mos, src_transform=tf_m, src_crs="EPSG:3857")
    else:
        archivos = []
        if fuente == "cop30":
            for la in range(math.floor(bb[1]), math.floor(bb[3]) + 1):
                for lo in range(math.floor(bb[0]), math.floor(bb[2]) + 1):
                    n = f"Copernicus_DSM_COG_10_{'N' if la >= 0 else 'S'}{abs(la):02d}_00_{'E' if lo >= 0 else 'W'}{abs(lo):03d}_00_DEM"
                    f = os.path.join(trabajo, n + ".tif")
                    if not os.path.exists(f):
                        r = None
                        for intento in range(4):
                            try:
                                r = httpx.get(f"https://copernicus-dem-30m.s3.amazonaws.com/{n}/{n}.tif", timeout=300, follow_redirects=True)
                                if r.status_code in (200, 404): break
                            except Exception:
                                pass
                            time.sleep(2 + 2 * intento)
                        if r is None or r.status_code != 200:
                            print(f"  AVISO: no se pudo bajar {n} (código {getattr(r, 'status_code', 'sin respuesta')}); esa zona saldrá sin relieve"); continue
                        open(f, "wb").write(r.content)
                    archivos.append(f)
        else:
            for pat in fuente.split(";"): archivos += glob.glob(pat.strip())
        if not archivos: raise SystemExit("No hay DEM para esta zona")
        for f in archivos:
            with rasterio.open(f) as s_: poner(rasterio.band(s_, 1))
    z = np.nan_to_num(z, nan=0.0); np.save(df, z); return z


# ---------------------------------------------------------------- color, sombreado y salida
def colorear(prob, vmax=0.8):
    """RGB float (0..255) de la probabilidad con la paleta, de 0 a vmax (lo que pase de vmax toma el color más oscuro)."""
    k = np.clip(np.nan_to_num(np.asarray(prob, np.float32) / max(vmax, 1e-6)), 0, 1) * (len(_LUT) - 1)
    return _LUT[np.round(k).astype(np.int32)]


def escala_auto(prob, dentro):
    """Tope de la escala como en el tutorial de Milos: el máximo de la provincia redondeado a un decimal (mínimo 0.1)."""
    v = prob[dentro] if dentro.any() else prob.ravel()
    v = v[np.isfinite(v)]
    return max(0.1, round(float(v.max()), 1)) if v.size else 0.8


def sombreado(z, cs, exageracion=2.5, fuerza=1.6):
    """Factor de luz (≈0.4–1.3) del relieve: sombreado multidireccional (luz del NO) y oclusión suave en los valles."""
    gy, gx = np.gradient(z * exageracion, cs)
    slope = np.arctan(np.hypot(gx, gy)); asp = np.arctan2(-gx, gy)
    hs = lambda az, alt: np.sin(np.radians(alt)) * np.cos(slope) + np.cos(np.radians(alt)) * np.sin(slope) * np.cos(np.radians(az) - asp)
    sh = 0.55 * hs(315, 40) + 0.25 * hs(270, 40) + 0.20 * hs(0, 50)
    flat = 0.55 * math.sin(math.radians(40)) + 0.25 * math.sin(math.radians(40)) + 0.20 * math.sin(math.radians(50))
    f = np.clip(1 + fuerza * (sh - flat), 0.4, 1.3)
    s = max(1.0, 300.0 / cs)
    return (f * (1 + 0.3 * np.clip((ndi.gaussian_filter(z, s) - z) / 150.0, -0.5, 0.5))).astype(np.float32)


def exportar(prob, dentro, R, base, frac=None):
    """Escribe <base>_arboles.tif (probabilidad 0–1, NaN fuera de la provincia) y <base>_arboles.csv (km² y % por rango, media).
    Devuelve las rutas."""
    import csv, rasterio
    tif, tcsv = base + "_arboles.tif", base + "_arboles.csv"
    p = np.where(dentro, prob, np.nan).astype(np.float32)
    with rasterio.open(tif, "w", driver="GTiff", width=R["W"], height=R["H"], count=1, dtype="float32", crs=f"EPSG:{EPSG}",
                       transform=transform(R), nodata=np.nan, compress="deflate", predictor=3, tiled=True) as d:
        d.write(p, 1)
        d.update_tags(DESCRIPCION="Probabilidad media de árboles (Dynamic World V1, banda trees)")
    w = (frac if frac is not None else dentro.astype(np.float32)) * (R["RES"] ** 2) / 1e6     # km² de cada píxel dentro de la provincia
    tot = float(w.sum()) or 1.0; v = np.clip(prob, 0, 1)
    with open(tcsv, "w", newline="", encoding="utf-8-sig") as fh:
        c = csv.writer(fh); c.writerow(["rango_probabilidad", "km2", "pct"])
        for a, b in zip(CORTES[:-1], CORTES[1:]):
            m = (v >= a) & ((v < b) if b < 1 else (v <= b))
            k = float(w[m].sum()); c.writerow([f"{a:.1f}–{b:.1f}", round(k, 3), round(100 * k / tot, 3)])
        k5 = float(w[v >= 0.5].sum())
        c.writerow([]); c.writerow(["área total de la provincia (km²)", round(tot, 3), 100.0])
        c.writerow(["área con probabilidad ≥ 0.5 (km²)", round(k5, 3), round(100 * k5 / tot, 3)])
        c.writerow(["probabilidad media", round(float((v * w).sum() / tot), 4), ""])
    return tif, tcsv
