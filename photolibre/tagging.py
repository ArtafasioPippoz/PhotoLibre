"""Etichette AI: ambiente (CLIP oppure Places365) e numero di persone (YOLO).

I modelli girano in locale (le foto non lasciano il computer) e si caricano solo
alla prima richiesta. I pesi mancanti si scaricano al primo uso.
"""
from __future__ import annotations

import copy
import gc
import json
import sys
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

from photolibre import prefs
from photolibre.i18n import _

pillow_heif.register_heif_opener()

MODELS = Path(__file__).parent / "models"
PERSON_CLASS = 0

GROUPS = ("interno", "mare", "montagna", "esterno")
# I documenti (fogli, ricevute, schermate) si riconoscono a parte, prima dell'ambiente:
# CLIP li confronta con le cose che non sono documenti, non con i paesaggi.
DOCUMENT = "documento"
PROMPT_GROUPS = GROUPS + (DOCUMENT,)
DOC_MIN_CONF = 0.85
NOT_DOCUMENT = [
    "a portrait of a person", "a selfie", "a group of people", "a close-up of an object",
    "food or a meal", "a pet or an animal", "a drawing, a painting or a sketch", "a landscape",
    "a room inside a house", "an electronic device or a machine", "clothes or shoes",
    "a greeting card with a cartoon", "flowers or plants", "a car or a vehicle", "a city street",
]
UNCERTAIN = "incerto"

SCENE_MODELS = {
    "clip-l14": _("CLIP ViT-L/14 (more accurate, slower)"),
    "clip-b32": _("CLIP ViT-B/32 (fast)"),
    "resnet50": "Places365 ResNet-50",
    "resnet18": _("Places365 ResNet-18 (fast)"),
}
CLIP_WEIGHTS = {
    "clip-l14": ("ViT-L-14", "datacomp_xl_s13b_b90k"),
    "clip-b32": ("ViT-B-32", "laion2b_s34b_b79k"),
}
PERSON_MODELS = {
    "yolov8n.pt": _("YOLO nano (fast)"),
    "yolov8s.pt": _("YOLO small (balanced)"),
    "yolov8m.pt": _("YOLO medium (more precise)"),
}
PERSON_SIZES = (640, 960, 1280)

# Descrizioni in inglese (CLIP le capisce meglio), una per riga nelle Opzioni.
DEFAULT_PROMPTS = {
    "interno": [
        "a room inside a house",
        "people sitting around a table inside a house",
        "a birthday cake on a table indoors",
        "a baby playing on a carpet in a living room",
        "a party inside a room",
        "the interior of a church or a museum",
        "a show or a concert inside a theatre",
        "a school classroom or an indoor gym",
        "the inside of a restaurant",
    ],
    "mare": [
        "a sandy beach by the sea",
        "the open sea with waves",
        "a rocky sea coast",
        "a harbour with boats",
        "people swimming in the sea",
        "people at the beach under beach umbrellas",
        "a person on the beach in a swimsuit",
    ],
    "montagna": [
        "a mountain landscape with peaks",
        "a hiking trail in the mountains",
        "people hiking on a mountain meadow",
        "a snowfield or a ski slope in winter",
        "people playing in the snow",
        "an alpine valley with pine forests",
        "an alpine village with mountains behind it",
    ],
    "esterno": [
        "a city street with buildings",
        "a garden or a park",
        "flat countryside with fields",
        "children playing outdoors on a sports field",
        "people standing outdoors in a courtyard",
    ],
    "documento": [
        "a scanned paper document with printed text",
        "a receipt or an invoice",
        "an identity card, a passport or a driving licence",
        "a screenshot of a phone or computer screen",
        "a handwritten letter or notes on paper",
        "a page of a book or a printed form",
    ],
}

DEFAULTS = {
    "scene_model": "clip-l14",
    "person_model": "yolov8s.pt",
    "person_conf": 0.35,
    "person_imgsz": 640,
    "env_min_conf": 0.50,
    "clip_prompts": DEFAULT_PROMPTS,
}

_cache: dict = {}


# ----------------------------------------------------------------------
# Impostazioni
# ----------------------------------------------------------------------

def prompt_shown(text: str) -> str:
    """Una frase per CLIP come si mostra nelle Preferenze: quelle predefinite nella lingua
    del programma, le altre (scritte dall'utente) così come sono."""
    defaults = {line for lines in DEFAULT_PROMPTS.values() for line in lines}
    return _(text) if text in defaults else text


def prompt_for_clip(shown: str) -> str:
    """Il contrario di prompt_shown: una frase predefinita tradotta torna in inglese,
    perché CLIP capisce bene solo quello. Le altre restano come sono."""
    english = {_(line): line for lines in DEFAULT_PROMPTS.values() for line in lines}
    return english.get(shown, shown)


def default_settings() -> dict:
    return copy.deepcopy(DEFAULTS)


def load_settings() -> dict:
    """Impostazioni salvate, con i valori predefiniti al posto di quelli mancanti o non validi."""
    settings = default_settings()
    saved = prefs.get("ai")
    if saved.get("scene_model") in SCENE_MODELS:
        settings["scene_model"] = saved["scene_model"]
    if saved.get("person_model") in PERSON_MODELS:
        settings["person_model"] = saved["person_model"]
    if saved.get("person_imgsz") in PERSON_SIZES:
        settings["person_imgsz"] = saved["person_imgsz"]
    for key in ("person_conf", "env_min_conf"):
        if isinstance(saved.get(key), (int, float)) and 0 <= saved[key] < 1:
            settings[key] = float(saved[key])
    prompts = saved.get("clip_prompts")
    if isinstance(prompts, dict):
        for group in PROMPT_GROUPS:
            lines = [str(x).strip() for x in prompts.get(group) or [] if str(x).strip()]
            if lines:
                settings["clip_prompts"][group] = lines
    return settings


def save_settings(settings: dict) -> None:
    """Salva le scelte e scarta i modelli caricati."""
    prefs.update("ai", settings)
    _cache.clear()


def _open_rgb(path: Path, side: int | None = None) -> Image.Image:
    # PIL apre anche HEIC (pillow-heif). exif_transpose applica la rotazione del
    # telefono: senza, le persone risultano di lato.
    # Con `side` i JPEG si decodificano già ridotti (lato corto almeno `side`): i modelli
    # lavorano a 224-1280 pixel, e leggere 12-48 megapixel per poi ridurli costa
    # tempo e memoria.
    with Image.open(path) as im:
        if side:
            im.draft("RGB", (side, side))
        return ImageOps.exif_transpose(im).convert("RGB")


def _device() -> str:
    import torch
    return "mps" if torch.backends.mps.is_available() else "cpu"


def release_models() -> None:
    """Toglie dalla memoria i modelli caricati (CLIP da solo vale circa 2 GB): al
    prossimo uso si ricaricano, in qualche secondo. Solo con nessun lavoro in corso."""
    _cache.clear()
    for name, attribute in (("faces", "_models"), ("upscale", "_net"), ("translate", "_loaded")):
        module = sys.modules.get(f"photolibre.{name}")  # non importati: nulla da togliere
        if module is not None:
            setattr(module, attribute, None)
    gc.collect()
    torch = sys.modules.get("torch")
    if torch is not None and torch.backends.mps.is_available():
        torch.mps.empty_cache()


# ----------------------------------------------------------------------
# CLIP
# ----------------------------------------------------------------------

def load_clip_model(key: str):
    """(modello, preprocess, device) del CLIP richiesto, caricato una volta sola."""
    cache_key = ("clip-model", key)
    if cache_key not in _cache:
        import open_clip

        arch, tag_name = CLIP_WEIGHTS[key]
        device = _device()
        model, _unused, preprocess = open_clip.create_model_and_transforms(
            arch, pretrained=tag_name, cache_dir=str(MODELS / "clip"), device=device)
        model.eval()
        _cache[cache_key] = (model, preprocess, device)
    return _cache[cache_key]


def _load_clip(settings: dict):
    key = settings["scene_model"]
    prompts = [(g, text) for g in GROUPS for text in settings["clip_prompts"][g]]
    cache_key = ("clip", key, tuple(prompts))
    if cache_key not in _cache:
        import open_clip
        import torch

        model, _unused, device = load_clip_model(key)
        tokens = open_clip.get_tokenizer(CLIP_WEIGHTS[key][0])([f"a photo of {t}" for _unused, t in prompts]).to(device)
        with torch.no_grad():
            text = model.encode_text(tokens)
            text /= text.norm(dim=-1, keepdim=True)
        _cache[cache_key] = (model, text, prompts)
    return _cache[cache_key]


def _load_document(settings: dict):
    """Testi di confronto per i documenti: prima quelli dei documenti, poi gli altri."""
    key = settings["scene_model"]
    docs = tuple(settings["clip_prompts"][DOCUMENT])
    cache_key = ("document", key, docs)
    if cache_key not in _cache:
        import open_clip
        import torch

        model, _unused, device = load_clip_model(key)
        tokenizer = open_clip.get_tokenizer(CLIP_WEIGHTS[key][0])
        tokens = tokenizer([f"a photo of {t}" for t in docs + tuple(NOT_DOCUMENT)]).to(device)
        with torch.no_grad():
            text = model.encode_text(tokens)
            text /= text.norm(dim=-1, keepdim=True)
        _cache[cache_key] = (text, docs)
    return _cache[cache_key]


def _clip_vector(img: Image.Image, key: str):
    """Il vettore CLIP della foto, di lunghezza 1."""
    import torch

    model, preprocess, device = load_clip_model(key)
    with torch.no_grad():
        image = model.encode_image(preprocess(img).unsqueeze(0).to(device))
        return image / image.norm(dim=-1, keepdim=True)


def _probabilities(image, text, model) -> list[float]:
    import torch

    with torch.no_grad():
        return torch.softmax(model.logit_scale.exp() * image @ text.T, dim=-1)[0].tolist()


def _document_clip(image, settings: dict):
    """(descrizione, probabilità, top-5) se la foto (il suo vettore CLIP) è un documento,
    altrimenti None."""
    text, docs = _load_document(settings)
    probs = _probabilities(image, text, load_clip_model(settings["scene_model"])[0])
    total = sum(probs[:len(docs)])
    if total < DOC_MIN_CONF:
        return None
    ranked = sorted(zip(docs, probs), key=lambda item: item[1], reverse=True)
    return ranked[0][0], total, [(t, round(p, 3)) for t, p in ranked[:5]]


def _scene_clip(image, settings: dict):
    """Confronta la foto (il suo vettore CLIP) con tutte le descrizioni; il gruppo somma
    le loro probabilità."""
    model, text, prompts = _load_clip(settings)
    probs = _probabilities(image, text, model)

    totals = {g: 0.0 for g in GROUPS}
    for (group, _unused), p in zip(prompts, probs):
        totals[group] += p
    group = max(totals, key=totals.get)
    ranked = sorted(zip(prompts, probs), key=lambda item: item[1], reverse=True)
    label = next(t for (g, t), _unused in ranked if g == group)
    top = [(t, round(p, 3)) for (_unused, t), p in ranked[:5]]
    return label, group, totals[group], top


# ----------------------------------------------------------------------
# Places365
# ----------------------------------------------------------------------

# Categorie Places365 (nome completo, senza il prefisso "/a/") per i gruppi all'aperto.
MARE = {"beach", "beach_house", "boat_deck", "boathouse", "coast", "harbor", "islet",
        "lagoon", "lighthouse", "ocean", "pier", "underwater/ocean_deep", "wave"}
MONTAGNA = {"butte", "canyon", "cliff", "crevasse", "glacier", "mountain",
            "mountain_path", "mountain_snowy", "ski_resort", "ski_slope", "snowfield",
            "valley"}


def _category_name(raw: str) -> str:
    """ "/c/church/outdoor" -> "church/outdoor": toglie solo la lettera iniziale."""
    return raw[3:]


def _load_places(key: str):
    cache_key = ("places", key)
    if cache_key not in _cache:
        import torch
        import torchvision
        from torchvision import transforms

        categories = []
        for line in (MODELS / "categories_places365.txt").read_text().splitlines():
            if line.strip():
                categories.append(_category_name(line.split()[0]))
        indoor = {}
        for line in (MODELS / "IO_places365.txt").read_text().splitlines():
            if line.strip():
                name, flag = line.split()
                indoor[_category_name(name)] = flag == "1"

        arch = {"resnet18": torchvision.models.resnet18, "resnet50": torchvision.models.resnet50}[key]
        net = arch(num_classes=365)
        checkpoint = torch.load(MODELS / f"{key}_places365.pth.tar", map_location="cpu",
                                weights_only=False)
        state = {k.replace("module.", ""): v for k, v in checkpoint["state_dict"].items()}
        net.load_state_dict(state)
        net.eval()

        preprocess = transforms.Compose([
            transforms.Resize((256, 256)),
            transforms.CenterCrop(224),
            transforms.ToTensor(),
            transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
        ])
        _cache[cache_key] = (net, preprocess, categories, indoor)
    return _cache[cache_key]


def _group_of(name: str, indoor: dict) -> str:
    if indoor.get(name):
        return "interno"
    if name in MARE:
        return "mare"
    if name in MONTAGNA:
        return "montagna"
    return "esterno"


def _scene_places(img: Image.Image, settings: dict):
    import torch

    net, preprocess, categories, indoor = _load_places(settings["scene_model"])
    with torch.no_grad():
        probs = torch.softmax(net(preprocess(img).unsqueeze(0)), dim=1)[0]
    values, idx = probs.topk(5)
    top = [(categories[i], round(float(v), 3)) for v, i in zip(values.tolist(), idx.tolist())]

    totals = {g: 0.0 for g in GROUPS}
    for i, p in enumerate(probs.tolist()):
        totals[_group_of(categories[i], indoor)] += p
    group = max(totals, key=totals.get)
    return top[0][0], group, totals[group], top


# ----------------------------------------------------------------------
# Persone e interfaccia pubblica
# ----------------------------------------------------------------------

def scene(img: Image.Image, settings: dict, vector=None) -> tuple[str, str, float, list]:
    """Ritorna (descrizione, gruppo, probabilità del gruppo, top-5).

    Con CLIP i documenti diventano il gruppo "documento". Sotto la soglia env_min_conf
    il gruppo diventa "incerto". `vector`: il vettore CLIP della foto se è già nel
    catalogo (numpy, dello stesso modello), per non ricalcolarlo.
    """
    key = settings["scene_model"]
    if key in CLIP_WEIGHTS:
        if vector is None:
            image = _clip_vector(img, key)
        else:
            import torch
            image = torch.from_numpy(vector)[None].to(load_clip_model(key)[2])
        found = _document_clip(image, settings)
        if found:
            label, confidence, top = found
            return label, DOCUMENT, confidence, top
        label, group, confidence, top = _scene_clip(image, settings)
    else:
        label, group, confidence, top = _scene_places(img, settings)
    if confidence < settings["env_min_conf"]:
        group = UNCERTAIN
    return label, group, confidence, top


def count_people(img: Image.Image, settings: dict) -> int:
    cache_key = ("yolo", settings["person_model"])
    if cache_key not in _cache:
        from ultralytics import YOLO
        _cache[cache_key] = YOLO(str(MODELS / settings["person_model"]))
    result = _cache[cache_key](img, verbose=False, classes=[PERSON_CLASS],
                               conf=settings["person_conf"], imgsz=settings["person_imgsz"],
                               device=_device())[0]  # da solo userebbe la CPU
    return len(result.boxes)


def open_photo(path: Path, settings: dict, rotation: int = 0) -> Image.Image:
    """La foto pronta per tag(). rotation: gradi in senso orario confermati dall'utente."""
    img = _open_rgb(path, max(1280, int(settings.get("person_imgsz") or 0)))
    return img.rotate(-rotation, expand=True) if rotation else img


def tag(img: Image.Image, settings: dict, vector=None) -> dict:
    """Scena, ambiente e persone di una foto già aperta (open_photo)."""
    label, group, _unused, top = scene(img, settings, vector)
    return {
        "scene": label,
        "scene_group": group,
        "scene_top": json.dumps(top, ensure_ascii=False),
        "persons": count_people(img, settings),
    }
