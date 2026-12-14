"""Mapas de cobertura arbórea por provincia de RD: probabilidad de árboles de Google Dynamic World V1 sobre el relieve.

    import mapa_arboles as ma
    ma.generar("La Vega", tipo="3d", anio=2025, proyecto="mi-proyecto", blender=ma.instalar_blender(), gpu=True)
    ma.generar("La Vega", tipo="2d", anio=2025, proyecto="mi-proyecto")      # versión rápida sin Blender

Tipos: "3d" (relieve renderizado con Blender/Cycles, con sombra) y "2d" (relieve sombreado calculado en Python, en segundos).
La composición sigue la muestra: título arriba a la izquierda, leyenda vertical de la probabilidad, flecha norte, barra de escala y créditos.
Encima del mapa se pueden poner pueblos, picos, montañas, ríos y la huella construida (capas.py y capas_geo.py: GeoNames, OpenStreetMap, Overture).
Junto a cada mapa se escriben un GeoTIFF con la probabilidad recortada a la provincia y un CSV con km² por rango de probabilidad.
"""
import json, math, os, shutil, subprocess, sys, tarfile
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage as ndi
Image.MAX_IMAGE_PIXELS = None
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import arboles as ar
import capas as cc

BLENDER_URL = "https://download.blender.org/release/Blender4.2/blender-4.2.3-linux-x64.tar.xz"
FUENTES = {"Regular": "FiraSans-Regular.ttf", "Medium": "FiraSans-Medium.ttf", "Light": "FiraSans-Light.ttf"}


def fuente(peso, px):
    try: return ImageFont.truetype(os.path.join(AQUI, "fuentes", FUENTES.get(peso, FUENTES["Regular"])), max(8, int(px)))
    except Exception:
        try: return ImageFont.truetype("DejaVuSans.ttf", max(8, int(px)))
        except Exception: return ImageFont.load_default()


# ---------------------------------------------------------------- Blender
def instalar_blender(destino="blender_portable"):
    """Descarga Blender 4.2 LTS portable (Linux) y devuelve la ruta al ejecutable. Útil en Google Colab."""
    exe = os.path.join(destino, "blender-4.2.3-linux-x64", "blender")
    if os.path.exists(exe): return exe
    os.makedirs(destino, exist_ok=True); tar = os.path.join(destino, "b.tar.xz")
    subprocess.run(["curl", "-sL", "-o", tar, BLENDER_URL], check=True)
    with tarfile.open(tar) as t: t.extractall(destino)
    os.remove(tar); return exe


def _comando_blender(params, blender):
    script = os.path.join(AQUI, "render_bl.py")
    blender = blender or os.environ.get("BLENDER") or shutil.which("blender")
    if blender: return [blender, "-b", "--python", script, "--", params]
    try:
        import bpy  # noqa: F401
        return [sys.executable, script, params]
    except ImportError:
        raise SystemExit("No encuentro Blender. En Colab:  blender = instalar_blender()  y  generar(..., blender=blender).\n"
                         "En tu PC:  pip install bpy  o instala Blender y pasa blender=r'C:\\...\\blender.exe'.")


HDRI_URL = "https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/2k/snow_field_2k.hdr"   # «Snow Field» de Poly Haven (CC0), la luz del tutorial de Milos


def bajar_hdri(carpeta="trabajo_3dcobertura", url=HDRI_URL):
    """Descarga el HDRI de iluminación (una vez; queda en caché). Devuelve la ruta, o None si no se pudo bajar."""
    destino = os.path.join(carpeta, "hdri", os.path.basename(url))
    if os.path.exists(destino) and os.path.getsize(destino) > 10000: return os.path.abspath(destino)
    try:
        import httpx
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        r = httpx.get(url, timeout=300, follow_redirects=True, headers=ar.UA); r.raise_for_status()
        open(destino, "wb").write(r.content); return os.path.abspath(destino)
    except Exception as e:
        print("  (no se pudo bajar el HDRI de Poly Haven:", repr(e)[:120], "; se usa la luz de sol)"); return None


def informar_dispositivo(salida_blender, pedida_gpu=False):
    """Imprime con qué renderizó Blender (GPU o CPU), a partir de la línea «DISPOSITIVO:» que escribe render_bl.py."""
    lin = next((l for l in (salida_blender or "").splitlines() if l.startswith("DISPOSITIVO:")), None)
    disp = lin.split(":", 1)[1].strip() if lin else "desconocido (Blender no lo informó)"
    print(f"Render de Blender con: {disp}")
    if pedida_gpu and not disp.startswith("GPU"):
        print("AVISO: se pidió GPU pero Blender renderizó por CPU. Revisa que la sesión de Colab tenga GPU T4 y vuelve a ejecutar desde la celda 1.")
    return disp


# ---------------------------------------------------------------- datos
def preparar(provincia, anio=2025, meses=(1, 12), res=20, dem="cop30", proyecto=None, trabajo="trabajo_3dcobertura", archivo_prob=None, progreso=None,
             reductor="mediana"):
    """Límite IGN + rejilla + probabilidad de árboles + relieve. Devuelve un dict con todo lo que usan los mapas."""
    P = progreso or (lambda f, t="": None)
    P(0.03, "Leyendo el límite de la provincia (IGN)…")
    geom = ar.limite(provincia); R = ar.rejilla(geom, res); nombre = ar.slug(provincia)
    print(f"{ar.bonito(provincia)}: {R['W'] * R['RES'] / 1000:.0f}×{R['H'] * R['RES'] / 1000:.0f} km, rejilla {R['W']}×{R['H']} a {R['RES']:.0f} m")
    frac = ar.mascara(geom, R); dentro = frac > 0.5
    if archivo_prob:
        P(0.10, "Leyendo la probabilidad del archivo propio…"); prob = ar.leer_prob(archivo_prob, R)
    else:
        P(0.06, "Conectando con Earth Engine…"); ar.conectar_ee(proyecto)
        P(0.08, "Pidiendo Dynamic World a Earth Engine…")
        prob = ar.dynamic_world(R, anio, meses, trabajo, nombre, progreso=P, reductor=reductor)
    prob, n_rell = ar.rellenar(prob, dentro)
    if n_rell: print(f"  {n_rell} píxeles de la provincia sin observaciones en el periodo: se rellenaron con el vecino más cercano")
    P(0.48, f"Descargando el relieve ({ar.nombre_dem(dem)}; la primera vez tarda, luego queda en caché)…")
    z = ar.relieve(R, dem, trabajo, nombre)
    return dict(provincia=provincia, nombre=nombre, geom=geom, R=R, frac=frac, dentro=dentro, prob=prob, z=z, dem=dem,
                anio=anio, meses=tuple(meses), propio=bool(archivo_prob), reductor="media" if str(reductor).startswith("media") else "mediana")


def _redimensionar(a, w, h, metodo):
    return np.asarray(Image.fromarray(np.ascontiguousarray(a, dtype=np.float32), "F").resize((w, h), metodo), np.float32)


def _a_tamano(D, lado):
    """(prob, z, frac, cs) remuestreados para que el lado largo del mapa mida `lado` px (reduce con BOX, amplía con BICUBIC)."""
    R = D["R"]; f = lado / max(R["W"], R["H"]); w, h = max(2, round(R["W"] * f)), max(2, round(R["H"] * f))
    m = Image.BOX if f < 1 else Image.BICUBIC
    return (np.clip(_redimensionar(D["prob"], w, h, m), 0, 1), _redimensionar(D["z"], w, h, m),
            np.clip(_redimensionar(D["frac"], w, h, Image.BOX if f < 1 else Image.BILINEAR), 0, 1), R["RES"] / f)


def _exageracion(z, dentro):
    v = z[dentro] if dentro.any() else z.ravel()
    p = float(np.percentile(v, 99) - np.percentile(v, 1)) if v.size else 300.0
    return float(np.clip(2.0 * (1500 / max(p, 100)) ** 0.6, 2.0, 8.0)), float(np.percentile(v, 0.5)) if v.size else 0.0


# ---------------------------------------------------------------- composición (estilo de la muestra)
def _metros_bonitos(objetivo):
    """Longitud total de la barra de escala (3 tramos iguales), la mayor que no pase de `objetivo` metros."""
    tramos = [50, 100, 200, 250, 500, 1000, 2000, 2500, 3000, 5000, 10000, 15000, 20000, 25000, 50000]
    t = max([x for x in tramos if 3 * x <= objetivo] or [tramos[0]])
    return 3 * t, t


def _flecha_norte(dr, x, y, w, h, S):
    cx = x + w / 2; ap = (cx, y); iz = (x, y + h); de = (x + w, y + h); mu = (cx, y + 0.70 * h)
    g = max(2, int(3 * S))
    dr.polygon([ap, iz, mu], fill=(255, 255, 255), outline=(15, 15, 15), width=g)
    dr.polygon([ap, mu, de], fill=(15, 15, 15), outline=(15, 15, 15), width=g)
    fo = fuente("Regular", 78 * S); dr.text((cx, y + h + 8 * S), "N", font=fo, fill=(15, 15, 15), anchor="mt")


def componer(mapa, m_px, titulo, subtitulo, vmax, pie, fondo=(255, 255, 255), encima=None):
    """Lienzo final: `mapa` (PIL RGBA, transparente fuera de la provincia) con título, leyenda vertical, flecha norte, escala y créditos.
    m_px = metros por píxel del mapa. La leyenda y el norte van sobre el hueco del mapa si está vacío; si no, se abre una columna.
    encima: RGBA del mismo tamaño que el mapa con las capas (pueblos, picos, ríos…), que se pone sobre el mapa."""
    mw, mh = mapa.size; S = max(mw, mh) / 4000.0
    al = np.asarray(mapa)[..., 3] > 80
    pad, top, bot = int(160 * S), int(380 * S), int(360 * S)
    F = lambda p, s: fuente(p, s * S)
    # medidas de la leyenda
    tl = ["Probabilidad de", "cobertura arbórea"]; ft, fl = F("Regular", 66), F("Regular", 60)
    tmp = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    marcas = [round(0.1 * k, 1) for k in range(int(round(vmax * 10)) + 1)]
    bw, bh = int(75 * S), int(max(520, 85 * len(marcas)) * S)
    lw = int(max(max(tmp.textlength(t, font=ft) for t in tl), bw + 30 * S + max(tmp.textlength(f"{v:.1f}", font=fl) for v in marcas)))
    lh = int(2 * 82 * S + 50 * S + bh + 40 * S)
    nw, nh = int(150 * S), int(260 * S)

    def ocupado(x0, y0, x1, y1):                              # fracción del recuadro (coordenadas del mapa) que tapa la provincia
        x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(mw, int(x1)), min(mh, int(y1))
        return float(al[y0:y1, x0:x1].mean()) if x1 > x0 and y1 > y0 else 0.0
    izq = pad + (lw + int(90 * S) if ocupado(0, mh - lh - 40 * S, lw + 60 * S, mh) > 0.01 else 0)
    der = pad + (nw + int(90 * S) if ocupado(mw - nw - 80 * S, 0, mw, nh + 140 * S) > 0.01 else 0)
    CW, CH = izq + mw + der, top + mh + bot
    img = Image.new("RGBA", (CW, CH), fondo + (255,)); img.alpha_composite(mapa, (izq, top))
    if encima is not None: img.alpha_composite(encima, (izq, top))
    img = img.convert("RGB")
    dr = ImageDraw.Draw(img)
    # título y subtítulo (arriba a la izquierda)
    dr.text((pad, 95 * S), titulo, font=F("Regular", 135), fill=(15, 15, 15))
    if subtitulo: dr.text((pad, 95 * S + 175 * S), subtitulo, font=F("Light", 62), fill=(80, 80, 80))
    # flecha norte (arriba a la derecha)
    _flecha_norte(dr, CW - pad - nw, top + 30 * S, nw, nh * 0.72, S)
    # leyenda vertical (abajo a la izquierda)
    lx, ly = pad, top + mh - lh
    for k, t in enumerate(tl): dr.text((lx, ly + k * 82 * S), t, font=ft, fill=(15, 15, 15))
    by = int(ly + 2 * 82 * S + 50 * S)
    grad = ar.colorear(np.linspace(vmax, 0, bh)[:, None].repeat(bw, 1), vmax)
    img.paste(Image.fromarray(np.clip(grad, 0, 255).astype(np.uint8)), (int(lx), by)); dr = ImageDraw.Draw(img)
    for v in marcas:
        y = by + (1 - v / vmax) * (bh - 1)
        dr.line([(lx, y), (lx + 14 * S, y)], fill=(255, 255, 255), width=max(1, int(3 * S)))
        dr.line([(lx + bw - 14 * S, y), (lx + bw, y)], fill=(255, 255, 255), width=max(1, int(3 * S)))
        dr.text((lx + bw + 30 * S, y), f"{v:.1f}", font=fl, fill=(15, 15, 15), anchor="lm")
    # barra de escala (debajo del mapa, a la izquierda)
    total, tramo = _metros_bonitos(0.22 * mw * m_px)
    sx, sy, sh = pad + 20 * S, top + mh + 120 * S, 48 * S; lp = tramo / m_px
    for k in range(3):
        dr.rectangle([sx + k * lp, sy, sx + (k + 1) * lp, sy + sh], fill=(15, 15, 15) if k != 1 else (255, 255, 255), outline=(15, 15, 15), width=max(2, int(3 * S)))
    et = f"{total / 1000:g} km" if total >= 1000 else f"{total} m"
    dr.text((sx + 3 * lp + 25 * S, sy + sh / 2), et, font=F("Regular", 58), fill=(15, 15, 15), anchor="lm")
    # créditos (abajo a la derecha)
    tam = 50
    while tam > 26 and dr.textlength(pie, font=F("Regular", tam)) > CW - 2 * pad - (sx + 3 * lp + 300 * S if tam > 40 else 0): tam -= 1
    dr.text((CW - pad, CH - 95 * S), pie, font=F("Regular", tam), fill=(40, 40, 40), anchor="rs")
    return img


INSPIRACION = "Inspirado en Milos Popovic"   # último crédito de los mapas


def _textos(D, titulo, subtitulo, autor, motor, extras=()):
    per = ar.texto_periodo(D["anio"], D["meses"])
    titulo = titulo or f"Cobertura arbórea: {ar.bonito(D['provincia'])}"
    if subtitulo is None:
        subtitulo = ("Probabilidad de árboles" if D["propio"] else f"Probabilidad {D.get('reductor', 'mediana')} de árboles · Dynamic World V1 · {per}")
    fuente_p = "probabilidad propia" if D["propio"] else f"Google Dynamic World V1 ({per})"
    pie = (f"Fuente: {fuente_p} y {ar.nombre_dem(D['dem'])}" + "".join(f"; {e}" for e in extras) + f" | Límite: {ar.FUENTE_LIMITE}"
           + (f" | {autor}" if autor else "") + f" | {motor}")
    return titulo, subtitulo, pie


# ---------------------------------------------------------------- mapas
def mapa_2d(D, lado=4000, vmax=0.8, exageracion=None):
    """Mapa en relieve sombreado (sin Blender): RGBA, metros por píxel y esquina superior izquierda en UTM (x, y)."""
    prob, z, frac, cs = _a_tamano(D, lado)
    ex = exageracion or _exageracion(z, frac > 0.5)[0]
    col = ar.colorear(prob, vmax) * ar.sombreado(z, cs, exageracion=ex * 0.6, fuerza=1.5)[..., None]
    rgba = np.dstack([np.clip(col, 0, 255), frac * 255]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA"), cs, (D["R"]["X0"], D["R"]["Y1"])


def mapa_3d(D, trabajo, lado_textura=4000, ancho=1800, muestras=16, vmax=0.8, gpu=False, blender=None, azimut=315, elevacion=40,
            exageracion=None, sol=2.2, ambiente=0.55, render_existente=None, altura="dem", factor=1.0, luz="sol", hdri=None, hdri_fuerza=1.75):
    """Render de Blender (Cycles): malla del relieve con la probabilidad como color y sombra sobre el suelo.
    Devuelve (RGBA recortado, m/px, esquina superior izquierda del recorte en UTM). La cámara es cenital y ortográfica, así que un punto UTM cae
    en el render con una simple escala (sirve para dibujar pueblos, picos y ríos encima).
    altura: "dem" (el relieve), "prob" (la probabilidad de árboles levanta el bosque, como plot_gg de rayshader en el tutorial de Milos)
    o "ambos" (relieve más un poco de probabilidad). factor: multiplica la exageración. luz: "sol" (sol del noroeste) o "hdri" (solo luz
    de entorno del HDRI «Snow Field» de Poly Haven, como render_highquality(light = FALSE, environment_light = ...))."""
    carp = os.path.abspath(os.path.join(trabajo, D["nombre"] + "_bl")); os.makedirs(carp, exist_ok=True)
    prob, zt, frac, cst = _a_tamano(D, lado_textura)
    col = ar.colorear(prob, vmax)
    if altura != "prob": col = col * ar.sombreado(zt, cst, exageracion=2.0, fuerza=0.5)[..., None]   # un poco de sombreado del relieve en el color
    Image.fromarray(np.dstack([np.clip(col, 0, 255), frac * 255]).astype(np.uint8), "RGBA").save(f"{carp}/color.png")
    # malla: la rejilla del relieve, ampliada si la provincia es pequeña (relieve más suave)
    R = D["R"]; z = D["z"].astype(np.float32); cs = R["RES"]
    f = min(4.0, math.sqrt(1.5e6 / max(1, z.size)))
    if f > 1.2: z = ndi.zoom(z, f, order=1); cs = cs * D["z"].shape[1] / z.shape[1]
    z = ndi.gaussian_filter(z, 0.8).astype(np.float32)
    dentro = ndi.zoom(D["dentro"].astype(np.float32), (z.shape[0] / R["H"], z.shape[1] / R["W"]), order=0) > 0.5
    zona = ndi.binary_dilation(dentro, iterations=3) if dentro.any() else np.ones_like(dentro)
    ex_auto, _ = _exageracion(z, dentro); ex = (exageracion or ex_auto) * (factor if altura == "dem" else 1.0)
    if altura in ("prob", "ambos"):
        # la probabilidad como altura: 0 fuera de la provincia (borde en escalón, como el ggplot extruido) y suavizada un poco
        pr = ndi.zoom(np.nan_to_num(D["prob"] * D["frac"]).astype(np.float32), (z.shape[0] / R["H"], z.shape[1] / R["W"]), order=1)
        pr = ndi.gaussian_filter(np.clip(pr, 0, 1), 1.2)
        hmax = 0.04 * max(z.shape) * cs * factor                       # la probabilidad 1 sube el 4 % del lado del mapa (× factor)
        if altura == "prob": z = (pr * hmax).astype(np.float32); ex = 1.0
        else: z = ((z - float(z[zona].min())) * ex + pr * 0.6 * hmax).astype(np.float32); ex = 1.0
    # el suelo de sombra va justo debajo del punto más bajo de la provincia (si no, las partes más bajas quedan tapadas y salen en blanco)
    zmin = float(z[zona].min())
    np.save(f"{carp}/height.npy", z); json.dump({"w": z.shape[1], "h": z.shape[0], "cs": cs}, open(f"{carp}/meta.json", "w"))
    paso = max(1, math.ceil(math.sqrt(z.size / 3.5e6)))
    marco = [1.06, 1.06]
    if luz == "hdri" and not hdri: hdri = bajar_hdri(trabajo)
    alt_txt = {"dem": f"relieve ×{ex:.1f}", "prob": f"probabilidad de árboles (×{factor:g})", "ambos": f"relieve + probabilidad (×{factor:g})"}[altura]
    print(f"altura 3D: {alt_txt}; luz: {'HDRI ' + os.path.basename(hdri) if hdri else 'sol del noroeste'}; malla cada {cs * paso:.0f} m; "
          f"render {ancho} px, {muestras} muestras")
    out_png = f"{carp}/render.png"
    par = dict(carpeta=carp, salida=out_png, ancho=ancho, muestras=muestras, paso=paso, azimut=azimut, elevacion=elevacion, exageracion=ex,
               sol=sol, ambiente=ambiente, gpu=gpu, zmin=zmin, marco=marco, desplaza=0.0, camara_dy=0.0, sol_ang=8, rugosidad=0.9, especular=0.04)
    if hdri: par.update(hdri=hdri, hdri_fuerza=hdri_fuerza)
    json.dump(par, open(f"{carp}/params.json", "w"))
    if render_existente: out_png = render_existente
    else:
        r = subprocess.run(_comando_blender(f"{carp}/params.json", blender), capture_output=True, text=True)
        if r.returncode or not os.path.exists(out_png):
            print(r.stdout[-1500:], r.stderr[-2500:]); raise SystemExit("falló el render de Blender")
        informar_dispositivo(r.stdout, gpu)
    rimg = Image.open(out_png).convert("RGBA"); RW, RH = rimg.size
    Wm = (math.ceil(z.shape[1] / paso) - 1) * cs * paso; Hm = (math.ceil(z.shape[0] / paso) - 1) * cs * paso
    m_px = marco[0] * Wm / RW
    # la malla empieza en el centro del primer píxel de la rejilla; la cámara mira al centro de la malla (desplaza = 0)
    ex0 = R["X0"] + R["RES"] / 2 + Wm / 2 - RW / 2 * m_px
    ey1 = R["Y1"] - R["RES"] / 2 - Hm / 2 + RH / 2 * m_px
    # sombra del suelo sin borde de cuadro + recorte a lo que tiene contenido
    a = np.asarray(rimg).copy(); al = a[..., 3].astype(np.float32) / 255; hh, ww = al.shape; m = int(0.05 * max(hh, ww))
    ramp = lambda n: np.clip(np.minimum(np.arange(n), np.arange(n)[::-1]) / max(1, m), 0, 1) ** 2
    al = np.where(al > 0.95, al, np.clip((al - 0.012) / 0.988, 0, 1) * ramp(hh)[:, None] * ramp(ww)[None, :])
    a[..., 3] = (al * 255).astype(np.uint8)
    ys, xs = np.nonzero(al > 0.03); mg = int(0.01 * max(hh, ww))
    if len(xs):
        y0, x0 = max(0, ys.min() - mg), max(0, xs.min() - mg)
        a = a[y0:ys.max() + mg + 1, x0:xs.max() + mg + 1]; ex0 += x0 * m_px; ey1 -= y0 * m_px
    return Image.fromarray(a, "RGBA"), m_px, (ex0, ey1)


def generar(provincia, tipo="3d", anio=2025, meses=(1, 12), res=20, dem="cop30", proyecto=None, vmax="auto", titulo=None, subtitulo=None, autor=None,
            lado=4000, ancho=1800, muestras=16, gpu=False, blender=None, carpeta="salidas_3dcobertura", trabajo="trabajo_3dcobertura",
            archivo_prob=None, exportar=True, progreso=None, mostrar=True,
            pueblos=0, picos=0, montanas=0, rios=False, construida=False, carpeta_datos="datos_capas",
            reductor="mediana", altura="dem", factor=1.0, luz="sol", comparar=False):
    """Genera el mapa de la provincia y devuelve [imagen, GeoTIFF, CSV]. tipo: "3d" (Blender) o "2d" (rápido, sin Blender).
    anio/meses: periodo de Dynamic World. reductor: "mediana" (como el tutorial de Milos) o "media" de las escenas.
    res: metros por píxel de la descarga (10, 20 o 30). vmax: tope de la escala; "auto" = máximo de la provincia redondeado a un decimal (como Milos).
    Solo 3D: altura "dem", "prob" o "ambos"; factor de exageración; luz "sol" o "hdri"; comparar=True añade el 2D y una imagen con los dos lado a lado.
    archivo_prob: GeoTIFF propio de probabilidad (0–1) en lugar de Earth Engine.
    Capas opcionales encima del mapa: pueblos (cuántos, los más poblados), picos (cuántas cimas, las más altas), montanas (cuántas sierras/cordilleras),
    rios y construida (huella de edificios). Se descargan una vez (GeoNames, OpenStreetMap, Overture) y se guardan en carpeta_datos."""
    P = progreso or (lambda f, t="": None)
    autor = autor or ar.AUTOR
    os.makedirs(carpeta, exist_ok=True)
    D = preparar(provincia, anio, meses, res, dem, proyecto, trabajo, archivo_prob, P, reductor)
    if vmax in (None, "auto"): vmax = ar.escala_auto(D["prob"], D["dentro"]); print(f"escala de la leyenda: 0 a {vmax:.1f}")
    if tipo == "2d":
        P(0.65, "Calculando el relieve sombreado…")
        mapa, m_px, esq = mapa_2d(D, lado, vmax); motor = INSPIRACION
        sal = os.path.join(carpeta, f"arboles_{D['nombre']}_2d.jpg")
    else:
        P(0.62, "Renderizando el relieve con Blender (GPU)…" if gpu else "Renderizando el relieve con Blender…")
        mapa, m_px, esq = mapa_3d(D, trabajo, lado_textura=max(lado, 2 * ancho), ancho=ancho, muestras=muestras, vmax=vmax, gpu=gpu, blender=blender,
                                  altura=altura, factor=factor, luz=luz)
        motor = INSPIRACION; sal = os.path.join(carpeta, f"arboles_{D['nombre']}_3d.jpg")

    def terminar(mapa, m_px, esq, motor):
        encima, extras = None, []
        if cc.hay_capas(pueblos, picos, montanas, rios, construida):
            P(0.86, "Dibujando pueblos, picos, montañas y ríos…")
            encima = cc.dibujar(Image.new("RGBA", mapa.size, (0, 0, 0, 0)), D["geom"], esq[0], esq[1], m_px, max(mapa.size) / 4000.0,
                                lambda negrita, px: fuente("Medium" if negrita else "Regular", px), carpeta_datos, D["nombre"],
                                pueblos, picos, montanas, rios, construida)
            extras = cc.fuentes_capas(pueblos, picos, montanas, rios, construida)
        P(0.9, "Componiendo título, leyenda, norte, escala y créditos…")
        t, st, pie = _textos(D, titulo, subtitulo, autor, motor, extras)
        return componer(mapa, m_px, t, st, vmax, pie, encima=encima)

    img = terminar(mapa, m_px, esq, motor)
    img.save(sal, quality=93); print("listo:", sal, img.size)
    arch = [sal]
    if comparar and tipo != "2d":                                     # el 2D y los dos lado a lado
        P(0.92, "Haciendo el 2D para la comparación…")
        m2, p2, e2 = mapa_2d(D, lado, vmax); i2 = terminar(m2, p2, e2, INSPIRACION)
        s2 = os.path.join(carpeta, f"arboles_{D['nombre']}_2d.jpg"); i2.save(s2, quality=93)
        h = min(img.height, i2.height, 3000)
        a, b = (x.resize((round(x.width * h / x.height), h), Image.LANCZOS) for x in (i2, img))
        lienzo = Image.new("RGB", (a.width + b.width, h), (255, 255, 255)); lienzo.paste(a, (0, 0)); lienzo.paste(b, (a.width, 0))
        sc = os.path.join(carpeta, f"arboles_{D['nombre']}_2d_3d.jpg"); lienzo.save(sc, quality=92); print("comparación:", sc, lienzo.size)
        arch += [sc, s2]
    if exportar:
        P(0.96, "Guardando el GeoTIFF y la tabla de áreas…")
        arch += list(ar.exportar(D["prob"], D["dentro"], D["R"], os.path.splitext(sal)[0], D["frac"]))
    if mostrar:
        try:
            from IPython.display import display; display(img.resize((img.width // 4, img.height // 4), Image.LANCZOS))
        except Exception: pass
    P(1.0, "Listo"); return arch


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument("provincia"); ap.add_argument("--tipo", default="2d", choices=["2d", "3d"])
    ap.add_argument("--anio", type=int, default=2025); ap.add_argument("--res", type=int, default=20); ap.add_argument("--proyecto")
    ap.add_argument("--dem", default="cop30"); ap.add_argument("--prob", help="GeoTIFF propio de probabilidad"); ap.add_argument("--gpu", action="store_true")
    ap.add_argument("--blender"); ap.add_argument("--ancho", type=int, default=1800); ap.add_argument("--muestras", type=int, default=16)
    ap.add_argument("--pueblos", type=int, default=0); ap.add_argument("--picos", type=int, default=0); ap.add_argument("--montanas", type=int, default=0)
    ap.add_argument("--rios", action="store_true"); ap.add_argument("--construida", action="store_true")
    ap.add_argument("--media", action="store_true", help="media de las escenas en vez de la mediana")
    ap.add_argument("--altura", default="dem", choices=["dem", "prob", "ambos"]); ap.add_argument("--factor", type=float, default=1.0)
    ap.add_argument("--luz", default="sol", choices=["sol", "hdri"]); ap.add_argument("--comparar", action="store_true")
    a = ap.parse_args()
    generar(a.provincia, a.tipo, a.anio, res=a.res, dem=a.dem, proyecto=a.proyecto, archivo_prob=a.prob, gpu=a.gpu, blender=a.blender,
            ancho=a.ancho, muestras=a.muestras, mostrar=False, pueblos=a.pueblos, picos=a.picos, montanas=a.montanas, rios=a.rios,
            construida=a.construida, reductor="media" if a.media else "mediana", altura=a.altura, factor=a.factor, luz=a.luz, comparar=a.comparar)
