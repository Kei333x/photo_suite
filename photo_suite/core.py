"""Operazioni sulle immagini: conversione, ridimensionamento, collage, rinomina, metadati."""
import io
import os
import re
import struct
from dataclasses import dataclass, field
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont, ImageOps, ExifTags
from pillow_heif import register_heif_opener

register_heif_opener()
Image.MAX_IMAGE_PIXELS = 300_000_000

INPUT_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif",
             ".heic", ".heif", ".avif", ".jfif"}

OUTPUT_FORMATS = {  # etichetta -> (formato PIL, estensione)
    "JPG": ("JPEG", ".jpg"),
    "PNG": ("PNG", ".png"),
    "WEBP": ("WEBP", ".webp"),
    "AVIF": ("AVIF", ".avif"),
    "Originale": (None, None),
}

GPS_IFD = 0x8825
ORIENTATION = 0x0112


def is_image(path):
    return os.path.splitext(path)[1].lower() in INPUT_EXT


def scan_folder(folder, recursive=False):
    found = []
    if recursive:
        for root, _, files in os.walk(folder):
            found += [os.path.join(root, f) for f in files if is_image(f)]
    else:
        found = [os.path.join(folder, f) for f in os.listdir(folder)
                 if is_image(f) and os.path.isfile(os.path.join(folder, f))]
    return sorted(found, key=lambda p: p.lower())


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def open_image(path):
    """Apre l'immagine applicando l'orientamento EXIF."""
    img = Image.open(path)
    img.load()
    return ImageOps.exif_transpose(img)


def image_info(path):
    with Image.open(path) as img:
        return {"format": (img.format or os.path.splitext(path)[1][1:]).upper(),
                "size": img.size, "bytes": os.path.getsize(path)}


def unique_path(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 1
    while os.path.exists(f"{base}_{i}{ext}"):
        i += 1
    return f"{base}_{i}{ext}"


# ---------------------------------------------------------------- metadati

def read_metadata(path):
    """Restituisce una lista di (etichetta, valore) leggibili."""
    rows = []
    with Image.open(path) as img:
        rows.append(("File", os.path.basename(path)))
        rows.append(("Formato", img.format or "?"))
        rows.append(("Dimensioni", f"{img.width} × {img.height} px"))
        rows.append(("Peso", human_size(os.path.getsize(path))))
        rows.append(("Modalità colore", img.mode))
        exif = img.getexif()
        if not exif:
            rows.append(("EXIF", "nessun metadato"))
            return rows
        wanted = {"Make": "Marca", "Model": "Modello", "LensModel": "Obiettivo",
                  "DateTimeOriginal": "Data scatto", "DateTime": "Data modifica",
                  "ExposureTime": "Esposizione", "FNumber": "Diaframma",
                  "ISOSpeedRatings": "ISO", "FocalLength": "Focale", "Software": "Software"}
        merged = dict(exif)
        try:
            merged.update(exif.get_ifd(ExifTags.IFD.Exif))
        except Exception:
            pass
        for tag_id, value in merged.items():
            name = ExifTags.TAGS.get(tag_id)
            if name in wanted:
                if name == "ExposureTime" and value:
                    value = f"1/{round(1 / float(value))} s" if float(value) < 1 else f"{value} s"
                elif name == "FNumber":
                    value = f"f/{float(value):.1f}"
                elif name == "FocalLength":
                    value = f"{float(value):.0f} mm"
                rows.append((wanted[name], str(value).strip("\x00 ")))
        gps = exif.get_ifd(GPS_IFD)
        coords = _gps_to_decimal(gps) if gps else None
        if coords:
            rows.append(("GPS", f"{coords[0]:.6f}, {coords[1]:.6f}  ⚠ posizione presente"))
        elif gps:
            rows.append(("GPS", "presente"))
        else:
            rows.append(("GPS", "assente"))
    return rows


def _gps_to_decimal(gps):
    try:
        def conv(v):
            d, m, s = (float(x) for x in v)
            return d + m / 60 + s / 3600
        lat, lon = conv(gps[2]), conv(gps[4])
        if gps.get(1) == "S":
            lat = -lat
        if gps.get(3) == "W":
            lon = -lon
        return lat, lon
    except Exception:
        return None


def exif_date(path):
    try:
        with Image.open(path) as img:
            exif = img.getexif()
            raw = exif.get_ifd(ExifTags.IFD.Exif).get(36867) or exif.get(306)
            if raw:
                return datetime.strptime(str(raw).strip("\x00 "), "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    return datetime.fromtimestamp(os.path.getmtime(path))


def _jpeg_segments(data):
    """Divide un JPEG in (marker, bytes) fino allo SOS; il resto è restituito a parte."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("Non è un JPEG")
    pos, segs = 2, []
    while pos < len(data):
        if data[pos] != 0xFF:
            raise ValueError("JPEG corrotto")
        marker = data[pos + 1]
        if marker == 0xDA:  # inizio scansione: il resto è dati immagine
            return segs, data[pos:]
        length = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        segs.append((marker, data[pos:pos + 2 + length]))
        pos += 2 + length
    return segs, b""


def strip_metadata(path, mode="all", out_path=None):
    """mode='all' rimuove EXIF/XMP/IPTC, mode='gps' solo la posizione.
    Per i JPEG avviene senza ricompressione (nessuna perdita di qualità)."""
    out_path = out_path or path
    with open(path, "rb") as f:
        data = f.read()
    if data[:2] == b"\xff\xd8":
        segs, rest = _jpeg_segments(data)
        kept = []
        for marker, seg in segs:
            is_exif = marker == 0xE1 and seg[4:10] == b"Exif\x00\x00"
            if mode == "all" and marker in (0xE1, 0xED, 0xFE):  # APP1, APP13 (IPTC), commenti
                continue
            if mode == "gps" and is_exif:
                with Image.open(io.BytesIO(data)) as img:
                    exif = img.getexif()
                    if GPS_IFD in exif:
                        del exif[GPS_IFD]
                    payload = exif.tobytes()  # include già il prefisso "Exif\0\0"
                seg = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
            kept.append(seg)
        with open(out_path, "wb") as f:
            f.write(b"\xff\xd8" + b"".join(kept) + rest)
        return out_path
    # altri formati: ricodifica conservando i pixel
    with Image.open(path) as img:
        fmt = img.format
        img.load()
        params = {}
        if mode == "gps":
            exif = img.getexif()
            if GPS_IFD in exif:
                del exif[GPS_IFD]
            params["exif"] = exif.tobytes()
        if img.info.get("icc_profile"):
            params["icc_profile"] = img.info["icc_profile"]
        clean = img.copy()
        clean.info = {}
        if fmt in ("HEIF", "HEIC"):
            out_path = os.path.splitext(out_path)[0] + ".heic"
            clean.save(out_path, format="HEIF", quality=95, **params)
        else:
            clean.save(out_path, format=fmt, **({"quality": 95} if fmt in ("WEBP", "AVIF") else {}), **params)
    return out_path


# ---------------------------------------------------------------- conversione

@dataclass
class ConvertOptions:
    out_format: str = "JPG"
    quality: int = 90
    resize_mode: str = "Nessuno"  # Nessuno | Lato lungo | Percentuale | Larghezza | Altezza
    resize_value: int = 1920
    max_kb: int = 0
    metadata: str = "Mantieni"    # Mantieni | Rimuovi GPS | Rimuovi tutti
    watermark: str = ""
    watermark_pos: str = "Basso destra"
    watermark_opacity: int = 60
    output: str = "Stessa cartella"  # Stessa cartella | Sottocartella | percorso assoluto
    subfolder: str = "convertite"
    suffix: str = ""
    delete_original: bool = False
    extra: dict = field(default_factory=dict)


def _resize(img, mode, value):
    w, h = img.size
    if mode == "Lato lungo" and max(w, h) > value:
        scale = value / max(w, h)
    elif mode == "Percentuale":
        scale = value / 100
    elif mode == "Larghezza" and w != value:
        scale = value / w
    elif mode == "Altezza" and h != value:
        scale = value / h
    else:
        return img
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    return img.resize(size, Image.LANCZOS)


def _watermark(img, text, pos, opacity):
    base = img.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    size = max(14, base.width // 30)
    try:
        font = ImageFont.truetype("segoeuib.ttf", size)
    except OSError:
        font = ImageFont.load_default(size)
    l, t, r, b = draw.textbbox((0, 0), text, font=font)
    tw, th = r - l, b - t
    m = size
    xy = {"Basso destra": (base.width - tw - m, base.height - th - m),
          "Basso sinistra": (m, base.height - th - m),
          "Alto destra": (base.width - tw - m, m),
          "Alto sinistra": (m, m),
          "Centro": ((base.width - tw) // 2, (base.height - th) // 2)}[pos]
    alpha = round(255 * opacity / 100)
    draw.text((xy[0] + 2, xy[1] + 2), text, font=font, fill=(0, 0, 0, alpha // 2))
    draw.text(xy, text, font=font, fill=(255, 255, 255, alpha))
    out = Image.alpha_composite(base, layer)
    return out if img.mode == "RGBA" else out.convert(img.mode if img.mode in ("RGB", "L") else "RGB")


def _encode(img, fmt, quality, exif, icc):
    buf = io.BytesIO()
    params = {}
    if exif:
        params["exif"] = exif
    if icc:
        params["icc_profile"] = icc
    if fmt == "JPEG":
        if img.mode not in ("RGB", "L"):
            img = _flatten(img)
        img.save(buf, "JPEG", quality=quality, optimize=True, progressive=True, subsampling="4:2:0" if quality < 90 else "4:4:4", **params)
    elif fmt == "PNG":
        img.save(buf, "PNG", optimize=True, **params)
    elif fmt in ("WEBP", "AVIF"):
        img.save(buf, fmt, quality=quality, **({"method": 4} if fmt == "WEBP" else {}), **params)
    else:
        if fmt == "GIF" and img.mode not in ("P", "L"):
            img = img.convert("P", palette=Image.ADAPTIVE)
        if fmt == "BMP" and img.mode not in ("RGB", "L", "P"):
            img = _flatten(img)
        img.save(buf, fmt, **({"quality": quality} if fmt in ("HEIF",) else {}), **params)
    return buf.getvalue()


def _flatten(img, bg=(255, 255, 255)):
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        canvas = Image.new("RGB", img.size, bg)
        canvas.paste(img, mask=img.split()[-1])
        return canvas
    return img.convert("RGB")


def output_dir_for(src, opts):
    if opts.output == "Stessa cartella":
        return os.path.dirname(src)
    if opts.output == "Sottocartella":
        return os.path.join(os.path.dirname(src), opts.subfolder or "convertite")
    return opts.output


def convert_image(src, opts):
    """Converte/ottimizza un file. Restituisce (percorso_output, byte_prima, byte_dopo)."""
    before = os.path.getsize(src)
    with Image.open(src) as raw:
        src_format = raw.format
        raw.load()
        icc = raw.info.get("icc_profile")
        img = ImageOps.exif_transpose(raw)

    fmt, ext = OUTPUT_FORMATS[opts.out_format]
    if fmt is None:
        fmt = "HEIF" if src_format in ("HEIF", "HEIC") else (src_format or "JPEG")
        ext = os.path.splitext(src)[1].lower()

    exif_bytes = None
    if opts.metadata != "Rimuovi tutti":
        exif = img.getexif()
        exif.pop(ORIENTATION, None)  # già applicato ai pixel
        if opts.metadata == "Rimuovi GPS":
            exif.pop(GPS_IFD, None)
        if len(exif):
            exif_bytes = exif.tobytes()
    # il profilo colore ICC si mantiene sempre: non contiene dati personali

    img = _resize(img, opts.resize_mode, opts.resize_value)
    if opts.watermark.strip():
        img = _watermark(img, opts.watermark.strip(), opts.watermark_pos, opts.watermark_opacity)

    quality = opts.quality
    data = _encode(img, fmt, quality, exif_bytes, icc)
    if opts.max_kb and fmt in ("JPEG", "WEBP", "AVIF"):
        limit = opts.max_kb * 1024
        lo, hi, best = 20, quality, None
        if len(data) > limit:
            while lo <= hi:  # ricerca binaria sulla qualità
                mid = (lo + hi) // 2
                attempt = _encode(img, fmt, mid, exif_bytes, icc)
                if len(attempt) <= limit:
                    best, lo = attempt, mid + 1
                else:
                    hi = mid - 1
            if best is None:  # anche a qualità minima è troppo grande: riduci i pixel
                small = img
                while best is None and min(small.size) > 200:
                    small = small.resize((round(small.width * .85), round(small.height * .85)), Image.LANCZOS)
                    attempt = _encode(small, fmt, 70, exif_bytes, icc)
                    if len(attempt) <= limit:
                        best = attempt
                best = best or attempt
            data = best

    out_dir = output_dir_for(src, opts)
    os.makedirs(out_dir, exist_ok=True)
    name = os.path.splitext(os.path.basename(src))[0] + opts.suffix
    out_path = os.path.join(out_dir, name + ext)
    same_file = os.path.normcase(os.path.abspath(out_path)) == os.path.normcase(os.path.abspath(src))
    if not same_file:
        out_path = unique_path(out_path)
    with open(out_path, "wb") as f:
        f.write(data)
    if opts.delete_original and not same_file:
        os.remove(src)
    return out_path, before, len(data)


# ---------------------------------------------------------------- collage

def _fit(img, w, h, mode):
    if mode == "Riempi":
        return ImageOps.fit(img, (w, h), Image.LANCZOS)
    return ImageOps.contain(img, (w, h), Image.LANCZOS)


def build_collage(paths, layout="Griglia", columns=0, spacing=20, margin=20,
                  bg="#ffffff", fit="Adatta", max_cell=1600):
    """Layout: Orizzontale | Verticale | Griglia. Le immagini vengono uniformate."""
    images = [_flatten(open_image(p)) for p in paths]
    n = len(images)
    if layout == "Orizzontale":
        rows, cols = 1, n
    elif layout == "Verticale":
        rows, cols = n, 1
    else:
        cols = columns or max(1, round(n ** 0.5 + 0.49))
        rows = -(-n // cols)

    aspects = sorted(i.width / i.height for i in images)
    aspect = aspects[len(aspects) // 2]  # aspetto mediano
    if layout == "Orizzontale":
        cell_h = min(max_cell, min(i.height for i in images))
        cell_w = round(cell_h * aspect)
    else:
        cell_w = min(max_cell, min(i.width for i in images))
        cell_h = round(cell_w / aspect)

    W = margin * 2 + cols * cell_w + (cols - 1) * spacing
    H = margin * 2 + rows * cell_h + (rows - 1) * spacing
    canvas = Image.new("RGB", (W, H), bg)
    for idx, img in enumerate(images):
        r, c = divmod(idx, cols)
        tile = _fit(img, cell_w, cell_h, fit)
        x = margin + c * (cell_w + spacing) + (cell_w - tile.width) // 2
        y = margin + r * (cell_h + spacing) + (cell_h - tile.height) // 2
        canvas.paste(tile, (x, y))
    return canvas


def save_jpeg(img, path, quality=92):
    path = unique_path(path)
    img.convert("RGB").save(path, "JPEG", quality=quality, optimize=True)
    return path


# ---------------------------------------------------------------- rinomina

def sanitize(s):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(s)).strip(" .")
    return s or "file"


def plan_rename(paths, pattern, start=1, case="Invariato", find="", replace=""):
    """Restituisce [(vecchio, nuovo)] senza toccare il disco.
    Segnaposto: {nome} {n} {n:03} {data} {ora} {cartella} {ext} {larghezza} {altezza}"""
    plan, taken = [], set()
    for i, p in enumerate(paths):
        folder = os.path.dirname(p)
        stem, ext = os.path.splitext(os.path.basename(p))
        if find:
            stem = stem.replace(find, replace)
        dt = exif_date(p) if ("{data" in pattern or "{ora" in pattern) else None
        dims = None
        if "{larghezza}" in pattern or "{altezza}" in pattern:
            with Image.open(p) as im:
                dims = im.size

        def token(m):
            key, fmt = m.group(1), m.group(2)
            if key == "nome":
                return stem
            if key == "n":
                num = start + i
                return format(num, fmt) if fmt else str(num)
            if key == "data":
                return dt.strftime(fmt or "%Y-%m-%d")
            if key == "ora":
                return dt.strftime(fmt or "%H-%M-%S")
            if key == "cartella":
                return os.path.basename(folder)
            if key == "ext":
                return ext.lstrip(".")
            if key == "larghezza":
                return str(dims[0])
            if key == "altezza":
                return str(dims[1])
            return m.group(0)

        new_stem = re.sub(r"\{(\w+)(?::([^}]*))?\}", token, pattern) if pattern else stem
        if case == "minuscolo":
            new_stem = new_stem.lower()
        elif case == "MAIUSCOLO":
            new_stem = new_stem.upper()
        elif case == "Iniziali Maiuscole":
            new_stem = new_stem.title()
        new_name = sanitize(new_stem) + ext.lower()
        candidate = os.path.join(folder, new_name)
        base, e = os.path.splitext(candidate)
        k = 1
        while os.path.normcase(candidate) in taken or (
                os.path.exists(candidate) and os.path.normcase(candidate) != os.path.normcase(p)):
            candidate = f"{base}_{k}{e}"
            k += 1
        taken.add(os.path.normcase(candidate))
        plan.append((p, candidate))
    return plan


def apply_rename(plan):
    """Esegue la rinomina in due fasi (evita collisioni a catena). Restituisce le coppie eseguite."""
    temp = []
    for old, new in plan:
        if old == new:
            continue
        tmp = old + ".__ren__"
        os.rename(old, tmp)
        temp.append((old, tmp, new))
    done = []
    for old, tmp, new in temp:
        if os.path.exists(new):
            new = unique_path(new)
        os.rename(tmp, new)
        done.append((old, new))
    return done
