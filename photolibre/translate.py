"""Traduttore offline italiano → inglese per la ricerca per descrizione.

CLIP capisce soprattutto l'inglese: la frase cercata si traduce prima di confrontarla
con le foto. Il modello (Helsinki-NLP opus-mt-it-en, MarianMT, ~340 MB) gira solo su
questo computer e si scarica una volta, quando l'utente lo chiede. Senza modello resta
il piccolo dizionario di search.py.
"""
from __future__ import annotations

import shutil
import threading
import warnings
from functools import lru_cache
from pathlib import Path

from photolibre.tagging import MODELS

REPO = "Helsinki-NLP/opus-mt-it-en"
FOLDER = MODELS / "translate-it-en"
FILES = ["config.json", "generation_config.json", "tokenizer_config.json", "vocab.json",
         "source.spm", "target.spm", "pytorch_model.bin"]
MEGABYTES = 345  # circa, da scaricare

_lock = threading.Lock()
_loaded: tuple | None = None


def available() -> bool:
    """True se il modello è già sul disco (e le librerie ci sono)."""
    if not all((FOLDER / name).exists() for name in FILES):
        return False
    try:
        import sentencepiece  # noqa: F401
        import transformers  # noqa: F401
    except ImportError:
        return False
    return True


def size_bytes() -> int:
    return sum(p.stat().st_size for p in FOLDER.rglob("*") if p.is_file()) if FOLDER.exists() else 0


def download() -> None:
    """Scarica il modello (solo i file che servono, senza la versione TensorFlow)."""
    from huggingface_hub import snapshot_download

    snapshot_download(REPO, local_dir=str(FOLDER), allow_patterns=["*.json", "*.spm",
                                                                    "pytorch_model.bin"])
    cache = FOLDER / ".cache"  # i metadati del download: non servono più
    shutil.rmtree(cache, ignore_errors=True)


def remove() -> None:
    """Toglie il modello dal disco (per liberare spazio): si può riscaricare."""
    global _loaded
    with _lock:
        _loaded = None
        english.cache_clear()
        shutil.rmtree(FOLDER, ignore_errors=True)


def _model():
    global _loaded
    if _loaded is None:
        from transformers import MarianMTModel, MarianTokenizer
        from transformers.utils import logging

        logging.set_verbosity_error()  # niente avvisi della libreria nel registro
        logging.disable_progress_bar()
        # sacremoses migliora solo la punteggiatura di testi lunghi: qui non serve.
        warnings.filterwarnings("ignore", message="Recommended: pip install sacremoses")
        tokenizer = MarianTokenizer.from_pretrained(str(FOLDER))
        model = MarianMTModel.from_pretrained(str(FOLDER)).eval()
        _loaded = (tokenizer, model)
    return _loaded


@lru_cache(maxsize=256)
def english(text: str) -> str:
    """La frase in inglese. Solleva un'eccezione se il modello non c'è o non si legge."""
    import torch

    with _lock:
        tokenizer, model = _model()
        with torch.no_grad():
            out = model.generate(**tokenizer([text], return_tensors="pt"),
                                 max_new_tokens=48, num_beams=2)
    return tokenizer.decode(out[0], skip_special_tokens=True).strip().rstrip(".")
