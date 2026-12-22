"""Correzioni senza AI, con OpenCV: raddrizzare, migliorare colori e contrasto,
ridurre il rumore. Ognuna scrive un file nuovo accanto all'originale.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
from PIL import Image, ImageOps

from photolibre.i18n import _

MAX_TILT = 30.0     # oltre, non è una foto storta ma una scelta
MIN_TILT = 0.5      # sotto, è già dritta
WORK_SIDE = 1200    # le linee si cercano su una copia ridotta
RETRY_SIDE = 800    # e, se non dicono niente, su una più piccola

# tipo -> suffisso del file nuovo
SUFFIX = {"straighten": "straight", "enhance": "auto", "denoise": "clean",
          "perspective": "upright", "geometry": "adjusted"}


class NothingToDo(Exception):
    """La foto non ha bisogno di questa correzione (es. è già dritta)."""


def _bgr(image: Image.Image) -> np.ndarray:
    return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)


def _rgb(bgr: np.ndarray) -> Image.Image:
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def tilt(image: Image.Image) -> float | None:
    """Di quanti gradi è storta (positivo: in senso antiorario), da orizzonte e
    linee verticali; None se non ci sono linee abbastanza lunghe."""
    gray = cv2.cvtColor(_bgr(image), cv2.COLOR_BGR2GRAY)
    places, vertical, level = _tilt_lines(gray, WORK_SIDE, 4, 80)
    found = _agreed(*vertical)
    if found is None:
        found = _converging(places, *vertical)
    if found is None:
        found = _agreed(*level)
    if found is None:
        # Nelle foto piene di dettagli (vie, facciate) le linee lunghe si spezzano: si
        # riprova su una copia più piccola con linee più corte, ma solo le verticali.
        places, vertical, _level = _tilt_lines(gray, RETRY_SIDE, 6, 60)
        found = _converging(places, *vertical)
    return found


def _tilt_lines(gray: np.ndarray, work: int, part: int, votes: int):
    """Le linee dritte di una copia col lato lungo `work`, lunghe almeno 1/`part` del
    lato corto: (dove sta ogni verticale, (pendenze, lunghezze) delle verticali, delle
    orizzontali)."""
    scale = work / max(gray.shape)
    if scale < 1:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 150)
    side = min(gray.shape)
    lines = cv2.HoughLinesP(edges, 1, math.pi / 720, threshold=votes,
                            minLineLength=side // part, maxLineGap=side // 60)
    # Verticali e orizzontali a parte: le verticali (pali, spigoli) dicono la pendenza
    # meglio delle orizzontali, che in prospettiva o sugli archi non sono a livello.
    groups: dict[str, tuple[list, list]] = {"v": ([], []), "h": ([], [])}
    places: list[float] = []  # 0 al centro, ±0,5 ai bordi
    for x0, y0, x1, y1 in [] if lines is None else np.asarray(lines).reshape(-1, 4):
        angle = math.degrees(math.atan2(y0 - y1, x1 - x0))  # y cresce verso il basso
        for reference, kind in ((0.0, "h"), (180.0, "h"), (-180.0, "h"),
                                (90.0, "v"), (-90.0, "v")):
            off = angle - reference
            if abs(off) <= MAX_TILT:
                groups[kind][0].append(off)
                groups[kind][1].append(math.hypot(x1 - x0, y1 - y0))
                if kind == "v":
                    places.append((x0 + x1) / 2 / gray.shape[1] - 0.5)
                break
    return places, groups["v"], groups["h"]


AGREE = 0.75   # gradi: linee che dicono la stessa pendenza
SUPPORT = 0.5  # quota (per lunghezza) delle linee che devono essere d'accordo


def _agreed(angles: list, weights: list) -> float | None:
    """La mediana pesata, se almeno metà delle linee (per lunghezza) è d'accordo;
    altrimenti None: linee sparse non dicono niente sulla pendenza."""
    if len(angles) < 2:
        return None
    angles, weights = np.asarray(angles), np.asarray(weights)
    order = np.argsort(angles)
    cumulative = np.cumsum(weights[order])
    middle = float(angles[order[np.searchsorted(cumulative, cumulative[-1] / 2)]])
    close = np.abs(angles - middle) <= AGREE
    if close.sum() < 2 or weights[close].sum() < SUPPORT * weights.sum():
        return None
    return float(np.average(angles[close], weights=weights[close]))


CONVERGE = 1.0      # gradi: quanto può scostarsi una verticale dall'andamento comune
MAX_SPREAD = 15.0   # gradi tra un bordo e l'altro: oltre non è prospettiva
MIN_SPAN = 0.4      # le verticali d'accordo devono coprire questa parte della larghezza


def _converging(places: list, angles: list, weights: list) -> float | None:
    """Verticali in prospettiva (palazzi ai due lati di una strada): non sono parallele,
    la pendenza cambia in modo regolare da un lato all'altro. Si cerca la retta
    pendenza = a + b·posizione su cui sta la maggior parte delle linee: `a`, la pendenza
    al centro, è di quanto è storta la foto."""
    if len(angles) < 4:
        return None
    x, y, w = (np.asarray(v, dtype=float) for v in (places, angles, weights))
    longest = np.argsort(w)[::-1][:80]  # le coppie da provare: le linee più lunghe
    best, inliers = 0.0, None
    for n, i in enumerate(longest):
        for j in longest[n + 1:]:
            if abs(x[i] - x[j]) < MIN_SPAN / 2:
                continue
            b = (y[i] - y[j]) / (x[i] - x[j])
            if abs(b) > MAX_SPREAD:
                continue
            close = np.abs(y - (y[i] + b * (x - x[i]))) <= CONVERGE
            score = w[close].sum()
            if score > best:
                best, inliers = score, close
    if inliers is None or inliers.sum() < 4 or best < SUPPORT * w.sum() \
            or np.ptp(x[inliers]) < MIN_SPAN:
        return None
    _b, a = np.polyfit(x[inliers], y[inliers], 1, w=np.sqrt(w[inliers]))
    return float(a) if abs(a) <= MAX_TILT and abs(_b) <= MAX_SPREAD else None


def straighten(image: Image.Image) -> Image.Image:
    """Ruota della pendenza trovata e ritaglia i bordi vuoti."""
    angle = tilt(image)
    if angle is None:
        raise NothingToDo(_("no clear horizon or vertical lines"))
    if abs(angle) < MIN_TILT:
        raise NothingToDo(_("already straight"))
    width, height = image.size
    rotated = image.rotate(-angle, resample=Image.Resampling.BICUBIC, expand=False)
    # Il rettangolo più grande con le stesse proporzioni dentro la foto ruotata.
    a = math.radians(abs(angle))
    factor = 1 / (math.cos(a) + math.sin(a) * max(width / height, height / width))
    w, h = int(width * factor), int(height * factor)
    left, top = (width - w) // 2, (height - h) // 2
    return rotated.crop((left, top, left + w, top + h))


def enhance(image: Image.Image) -> Image.Image:
    """Correzione discreta: toglie solo una dominante evidente e apre un po' ombre e
    luci. Quanto contrasto locale aggiungere dipende dalla foto: tanto a una foto
    piatta (nebbia, controluce), quasi niente a una già contrastata. I colori non si
    rinforzano: dove la luce cambia, il croma segue, così la saturazione percepita
    resta quella di prima."""
    bgr = _bgr(image)
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    light = lab[..., 0]
    step = max(1, max(light.shape) // 600)  # le statistiche su pochi pixel
    sample_light = light[::step, ::step]
    # Dominante: media dei mezzitoni (né ombre né luci bruciate), corretta a metà e
    # al massimo del 6%: una luce calda al tramonto è una scelta, non un errore.
    small = bgr[::step, ::step].reshape(-1, 3).astype(np.float32)
    mid = ((sample_light > 50) & (sample_light < 210)).reshape(-1)
    means = (small[mid] if mid.sum() > 500 else small).mean(axis=0)
    gains = 1 + 0.5 * np.clip(means.mean() / np.maximum(means, 1) - 1, -0.06, 0.06)
    if not np.allclose(gains, 1, atol=0.005):
        table = np.clip(np.outer(np.arange(256), gains), 0, 255).astype(np.uint8)
        bgr = cv2.LUT(bgr, table.reshape(256, 1, 3))
        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    light, a, b = cv2.split(lab)
    # Quanto è piatta: distanza tra le ombre e le luci vere (1° e 99° percentile).
    low, high = np.percentile(light[::step, ::step], (1, 99))
    weight = float(np.clip((210 - (high - low)) / 150, 0.15, 0.55))
    tiles = max(2, round(max(light.shape) / 900))  # riquadri grandi: niente aloni
    opened = cv2.createCLAHE(clipLimit=1.3, tileGridSize=(tiles, tiles)).apply(light)
    before = light.astype(np.float32)
    after = before * (1 - weight) + opened.astype(np.float32) * weight
    # Ombre: se una parte grande della foto è scura (controluce), si schiariscono un po'
    # solo i toni bassi; luci e mezzitoni restano dove sono.
    dark = float((light[::step, ::step] < 70).mean())
    lift = float(np.clip((dark - 0.1) * 80, 0, 22))
    if lift:
        after = after + lift * np.clip(1 - after / 140, 0, 1) ** 2
    # Il croma (a, b attorno a 128) si scala con la luce: dove scurisce non si satura.
    ratio = np.clip((after + 8) / (before + 8), 0.8, 1.15)
    a = 128 + (a.astype(np.float32) - 128) * ratio
    b = 128 + (b.astype(np.float32) - 128) * ratio
    merged = cv2.merge([np.clip(c, 0, 255).astype(np.uint8) for c in (after, a, b)])
    return _rgb(cv2.cvtColor(merged, cv2.COLOR_LAB2BGR))


def denoise(image: Image.Image) -> Image.Image:
    """Riduce la grana (foto al buio, vecchi telefoni) conservando i bordi."""
    return _rgb(cv2.fastNlMeansDenoisingColored(_bgr(image), None, 5, 5, 7, 21))


MAX_KEYSTONE = 0.45  # oltre, le linee non sono verticali che «cadono»
MIN_KEYSTONE = 0.01
VERTICAL = 20.0      # gradi: quanto può pendere una verticale che «cade»
FIT = 0.8            # gradi: scarto ammesso da una linea al punto di fuga comune
MIN_BOTTOM_SPAN = 0.25  # le verticali d'accordo devono coprire questa parte della larghezza
MIN_AGREE = 0.3      # quota delle verticali che devono essere d'accordo
MIN_INLIERS = 6      # e quante almeno


def _lines(gray: np.ndarray, part: int = 5, votes: int = 60) -> np.ndarray:
    """Segmenti (x0, y0, x1, y1) lunghi almeno 1/`part` del lato corto della foto."""
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 150)
    side = min(gray.shape)
    lines = cv2.HoughLinesP(edges, 1, math.pi / 720, threshold=votes,
                            minLineLength=side // part, maxLineGap=side // 60)
    return np.zeros((0, 4)) if lines is None else np.asarray(lines, float).reshape(-1, 4)


def keystone(image: Image.Image) -> tuple[float, float] | None:
    """Come convergono le verticali: x in alto = a * x in basso + b (frazioni della
    larghezza). (1, 0) è una foto senza prospettiva; None se mancano linee.

    Le verticali vere di un palazzo puntano tutte allo stesso punto di fuga; rami,
    bordi della strada e ombre no. Si prova ogni coppia delle linee più lunghe e si
    tiene la retta su cui sta la maggior parte delle linee. Il peso è la radice della
    lunghezza: un pennone lungo non vince da solo su tante finestre."""
    gray = cv2.cvtColor(_bgr(image), cv2.COLOR_BGR2GRAY)
    scale = WORK_SIDE / max(gray.shape)
    if scale < 1:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    height, width = gray.shape
    bottoms, tops, weights = [], [], []
    for x0, y0, x1, y1 in _lines(gray, 10, 50):
        if abs(y1 - y0) < 1 or abs(math.degrees(math.atan2(x1 - x0, abs(y1 - y0)))) > VERTICAL:
            continue  # solo linee quasi verticali
        slope = (x1 - x0) / (y1 - y0)  # dx per pixel di altezza
        top = x0 - slope * y0
        bottoms.append((top + slope * height) / width)
        tops.append(top / width)
        weights.append(math.sqrt(math.hypot(x1 - x0, y1 - y0)))
    if len(bottoms) < 4:
        return None
    x, y, w = (np.asarray(v) for v in (bottoms, tops, weights))
    # Scarto in frazioni di larghezza che corrisponde a FIT gradi su tutta l'altezza.
    tolerance = math.tan(math.radians(FIT)) * height / width
    best, inliers = 0.0, None
    longest = np.argsort(w)[::-1][:120]
    for n, i in enumerate(longest):
        for j in longest[n + 1:]:
            if abs(x[i] - x[j]) < MIN_BOTTOM_SPAN / 2:
                continue  # due linee vicine non dicono dove converge la foto
            a = (y[i] - y[j]) / (x[i] - x[j])
            if abs(a - 1) > MAX_KEYSTONE:
                continue
            close = np.abs(y[i] + a * (x - x[i]) - y) <= tolerance
            score = w[close].sum()
            if score > best:
                best, inliers = score, close
    if inliers is None or inliers.sum() < MIN_INLIERS or best < MIN_AGREE * w.sum() \
            or np.ptp(x[inliers]) < MIN_BOTTOM_SPAN:
        return None
    a, b = np.polyfit(x[inliers], y[inliers], 1, w=w[inliers])
    return float(a), float(b)


def perspective(image: Image.Image) -> Image.Image:
    """Raddrizza le verticali che «cadono» (palazzi fotografati dal basso) e ritaglia
    i bordi vuoti."""
    found = keystone(image)
    if found is None:
        raise NothingToDo(_("no vertical lines found"))
    a, b = found
    if abs(a - 1) < MIN_KEYSTONE and abs(b) < MIN_KEYSTONE:
        raise NothingToDo(_("already upright"))
    if abs(a - 1) > MAX_KEYSTONE or abs(b) > MAX_KEYSTONE:
        raise NothingToDo(_("too strong to correct"))
    width, height = image.size
    source = np.float32([[b * width, 0], [(a + b) * width, 0], [width, height], [0, height]])
    target = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    matrix = cv2.getPerspectiveTransform(source, target)
    warped = cv2.warpPerspective(_bgr(image), matrix, (width, height),
                                 flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT)
    corners = cv2.perspectiveTransform(
        np.float32([[[0, 0]], [[width, 0]], [[width, height]], [[0, height]]]), matrix)[:, 0]
    left = max(0, corners[0][0], corners[3][0])
    right = min(width, corners[1][0], corners[2][0])
    top = max(0, corners[0][1], corners[1][1])
    bottom = min(height, corners[2][1], corners[3][1])
    return _rgb(warped).crop((math.ceil(left), math.ceil(top), int(right), int(bottom)))


OPERATIONS: dict[str, Callable[[Image.Image], Image.Image]] = {
    "straighten": straighten, "enhance": enhance, "denoise": denoise,
    "perspective": perspective}


def free_target(source: Path, suffix: str, extension: str = ".jpg") -> Path:
    """nome_<suffix>.jpg accanto all'originale; un numero in più se c'è già."""
    stem = f"{source.stem}_{suffix}"
    target = source.with_name(stem + extension)
    number = 2
    while target.exists():
        target = source.with_name(f"{stem}_{number}{extension}")
        number += 1
    return target


def open_upright(source: Path, rotation: int = 0) -> tuple:
    """(immagine RGB dritta, exif, profilo colore): l'orientamento dell'EXIF e i gradi
    orari `rotation` del catalogo sono già nei pixel."""
    with Image.open(source) as im:
        exif = im.getexif()
        profile = im.info.get("icc_profile")
        upright = ImageOps.exif_transpose(im).convert("RGB")
    if rotation:
        upright = upright.rotate(-rotation, expand=True)
    return upright, exif, profile


def save_derived(source: Path, image: Image.Image, target: Path, exif, profile) -> Path:
    """Salva (JPEG, o PNG se `target` è .png) con data, GPS e profilo dell'originale;
    l'orientamento è già nei pixel. Ritorna `target`."""
    exif[0x0112] = 1
    png = target.suffix == ".png"
    options = {"exif": exif.tobytes(), **({} if png else {"quality": 95})}
    if profile:
        options["icc_profile"] = profile
    try:
        image.save(target, "PNG" if png else "JPEG", **options)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    stat = source.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    return target


def apply(source: Path, kind: str, rotation: int = 0) -> Path:
    """Applica la correzione `kind` e ritorna il file nuovo. NothingToDo se non serve."""
    source = Path(source)
    upright, exif, profile = open_upright(source, rotation)
    result = OPERATIONS[kind](upright)
    return save_derived(source, result, free_target(source, SUFFIX[kind]), exif, profile)


def flatten(image: Image.Image) -> Image.Image:
    """In RGB per mostrarla: le parti trasparenti su una scacchiera, come nei programmi
    di grafica (convertita e basta, un PNG scontornato sembrava uguale all'originale)."""
    if image.mode not in ("RGBA", "LA", "PA") and "transparency" not in image.info:
        return image.convert("RGB")
    rgba = image.convert("RGBA")
    square = max(8, max(rgba.size) // 60)
    x, y = np.meshgrid(np.arange(rgba.width) // square, np.arange(rgba.height) // square)
    board = np.where(((x + y) % 2 == 0)[..., None], 236, 200).astype(np.uint8)
    ground = Image.fromarray(np.repeat(board, 3, axis=2)).convert("RGBA")
    ground.alpha_composite(rgba)
    return ground.convert("RGB")


# ----------------------------------------------------------------------
# Geometria a mano: rotazione sui tre assi, come girare la macchina fotografica
# ----------------------------------------------------------------------

def _homography(width: int, height: int, roll: float, pitch: float, yaw: float) -> np.ndarray:
    """La trasformazione di una foto ripresa con la macchina girata di roll (nel piano,
    gradi antiorari), pitch (in su / in giù) e yaw (a destra / a sinistra)."""
    focal = max(width, height)  # circa un 50 mm
    camera = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1]], float)
    r, p, y = (math.radians(v) for v in (roll, pitch, yaw))
    rz = np.array([[math.cos(r), math.sin(r), 0], [-math.sin(r), math.cos(r), 0], [0, 0, 1]])
    rx = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]])
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    return camera @ rz @ rx @ ry @ np.linalg.inv(camera)


def _corners(matrix: np.ndarray, width: int, height: int) -> np.ndarray:
    points = np.float32([[[0, 0]], [[width, 0]], [[width, height]], [[0, height]]])
    return cv2.perspectiveTransform(points, matrix)[:, 0]


def _inner_box(quad: np.ndarray, aspect: float) -> tuple[float, float, float, float]:
    """Il rettangolo più grande con proporzioni `aspect` (larghezza / altezza), centrato
    nel quadrilatero e tutto dentro: nessun angolo vuoto."""
    contour = quad.astype(np.float32).reshape(-1, 1, 2)
    cx, cy = quad.mean(axis=0)
    span = float(np.ptp(quad[:, 0]))
    low, high = 0.0, span
    for _step in range(30):
        half_w = (low + high) / 4
        half_h = half_w / aspect
        corners = ((cx - half_w, cy - half_h), (cx + half_w, cy - half_h),
                   (cx + half_w, cy + half_h), (cx - half_w, cy + half_h))
        inside = all(cv2.pointPolygonTest(contour, (float(x), float(y)), False) >= 0
                     for x, y in corners)
        low, high = ((low + high) / 2, high) if inside else (low, (low + high) / 2)
    half_w = low / 2
    return cx - half_w, cy - half_w / aspect, cx + half_w, cy + half_w / aspect


def _outer_box(quad: np.ndarray, aspect: float) -> tuple[float, float, float, float]:
    """Il rettangolo con proporzioni `aspect` che contiene tutto il quadrilatero."""
    left, top = quad.min(axis=0)
    right, bottom = quad.max(axis=0)
    cx, cy = (left + right) / 2, (top + bottom) / 2
    half_w = max((right - left) / 2, (bottom - top) / 2 * aspect)
    return cx - half_w, cy - half_w / aspect, cx + half_w, cy + half_w / aspect


def geometry(image: Image.Image, roll: float = 0.0, pitch: float = 0.0, yaw: float = 0.0,
             crop: bool = True) -> Image.Image:
    """Ruota la foto sui tre assi. Il risultato si ricentra: con crop si tiene il
    rettangolo più grande senza angoli vuoti, altrimenti tutta la foto su fondo bianco.
    Le proporzioni restano quelle dell'originale, la grandezza al massimo la sua."""
    width, height = image.size
    if not (roll or pitch or yaw):
        return image.copy()
    matrix = _homography(width, height, roll, pitch, yaw)
    quad = _corners(matrix, width, height)
    left, top, right, bottom = (_inner_box if crop else _outer_box)(quad, width / height)
    scale = min(1.0, width / max(right - left, 1e-6))  # mai più grande dell'originale
    out_w, out_h = max(8, round((right - left) * scale)), max(8, round((bottom - top) * scale))
    fit = np.array([[out_w / (right - left), 0, -left * out_w / (right - left)],
                    [0, out_h / (bottom - top), -top * out_h / (bottom - top)],
                    [0, 0, 1]])
    warped = cv2.warpPerspective(_bgr(image), fit @ matrix, (out_w, out_h),
                                 flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT,
                                 borderValue=(255, 255, 255))
    return _rgb(warped)


def _pitch_for(keystone_a: float, width: int, height: int) -> float:
    """L'inclinazione in su / in giù che rende parallele verticali convergenti di a."""
    def top_ratio(pitch: float) -> float:
        quad = _corners(_homography(width, height, 0, pitch, 0), width, height)
        return (quad[1][0] - quad[0][0]) / max(quad[2][0] - quad[3][0], 1e-6)
    best, error = 0.0, float("inf")
    for tenth in range(-300, 301):
        pitch = tenth / 10
        miss = abs(top_ratio(pitch) * keystone_a - 1)
        if miss < error:
            best, error = pitch, miss
    return best


def auto_geometry(image: Image.Image) -> tuple[float, float, float]:
    """(roll, pitch, yaw) proposti da orizzonte e verticali; 0 dove non si sa."""
    angle = tilt(image)
    roll = -angle if angle is not None and abs(angle) >= MIN_TILT else 0.0
    pitch = 0.0
    found = keystone(image)
    if found is not None and MIN_KEYSTONE <= abs(found[0] - 1) <= MAX_KEYSTONE:
        pitch = _pitch_for(found[0], *image.size)
    return roll, pitch, 0.0


def apply_geometry(source: Path, roll: float, pitch: float, yaw: float, crop: bool = True,
                   rotation: int = 0) -> Path:
    """Scrive nome_adjusted.jpg accanto all'originale e ne ritorna il percorso."""
    if not (roll or pitch or yaw):
        raise NothingToDo(_("nothing to change"))
    source = Path(source)
    upright, exif, profile = open_upright(source, rotation)
    return save_derived(source, geometry(upright, roll, pitch, yaw, crop),
                        free_target(source, SUFFIX["geometry"]), exif, profile)
