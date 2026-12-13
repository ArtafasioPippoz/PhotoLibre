"""Rilevamento delle foto ruotate: CLIP ViT-L/14 più un piccolo classificatore.

Il classificatore impara a riconoscere di quanti quarti di giro è ruotata una
foto (train_rotation.py). In uso si valutano insieme le quattro rotazioni della
stessa foto: è molto più affidabile della singola risposta.

Gli angoli sono i gradi IN SENSO ORARIO da applicare per raddrizzare la foto.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from photolibre import tagging
from photolibre.i18n import _

HEAD_PATH = tagging.MODELS / "rotation_head.pt"
CLIP_KEY = "clip-l14"
THRESHOLD = 0.90  # sotto questa sicurezza non si propone nulla
SIZE = 640

_head = None


def embed_rotations(images: list[Image.Image]):
    """Tensore (foto, 4, dim): per ogni foto le versioni ruotate di 0, 90, 180, 270 antiorari."""
    import torch

    model, preprocess, device = tagging.load_clip_model(CLIP_KEY)
    batch = []
    for img in images:
        small = img.copy()
        small.thumbnail((SIZE, SIZE))
        batch += [preprocess(small.rotate(q * 90, expand=True)) for q in range(4)]
    with torch.no_grad():
        emb = model.encode_image(torch.stack(batch).to(device))
        emb = emb / emb.norm(dim=-1, keepdim=True)
    return emb.float().cpu().reshape(len(images), 4, -1)


def vote(logp):
    """Da logp (4 versioni x 4 classi) alla probabilità di ogni ipotesi h.

    h = quarti di giro antiorari di cui la foto ricevuta è ruotata: se è h, la
    versione ruotata ancora di r deve risultare di classe (h + r) % 4.
    """
    import torch

    scores = torch.stack([sum(logp[r, (h + r) % 4] for r in range(4)) for h in range(4)])
    return torch.softmax(scores, dim=0)


def load_head():
    global _head
    if _head is None:
        import torch

        if not HEAD_PATH.exists():
            raise FileNotFoundError(
                _("Detector not trained: run\npython -m photolibre.train_rotation <folder "
                    "with upright photos>"))
        state = torch.load(HEAD_PATH, map_location="cpu", weights_only=True)
        _head = torch.nn.Linear(state["weight"].shape[1], 4)
        _head.load_state_dict(state)
        _head.eval()
    return _head


def detect(path: Path) -> tuple[int, float]:
    """(gradi orari da applicare, sicurezza). 0 se dritta o se non si è abbastanza sicuri."""
    import torch

    head = load_head()
    img = tagging._open_rgb(path, SIZE)  # già dritta (EXIF) e ridotta
    with torch.no_grad():
        logp = torch.log_softmax(head(embed_rotations([img])[0]), dim=-1)
        probs = vote(logp)
    h = int(probs.argmax())
    confidence = float(probs[h])
    return (h * 90 if confidence >= THRESHOLD else 0), confidence
