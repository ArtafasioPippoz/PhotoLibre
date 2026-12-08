"""Addestra il classificatore di rotazione su una cartella di foto (solo lettura).

    python -m photolibre.train_rotation /percorso/foto [--n 1000]

Le foto, dopo l'orientamento EXIF, sono considerate dritte: vengono ruotate di
proposito e il classificatore impara a riconoscere la rotazione. La verifica
usa cartelle diverse da quelle di addestramento.
"""
from __future__ import annotations

import argparse
import random
from pathlib import Path

import torch
from PIL import Image, ImageOps

from photolibre import core, rotation


def sample(groups: list[list[Path]], n: int, per_folder: int = 8) -> list[Image.Image]:
    images: list[Image.Image] = []
    for files in groups:
        for path in random.sample(files, min(per_folder, len(files))):
            try:
                with Image.open(path) as im:
                    im.draft("RGB", (rotation.SIZE, rotation.SIZE))
                    img = ImageOps.exif_transpose(im).convert("RGB")
            except Exception:
                continue
            if min(img.size) < 200:
                continue
            img.thumbnail((rotation.SIZE, rotation.SIZE))
            images.append(img)
            if len(images) >= n:
                return images
    return images


def embed(images, label: str):
    out = []
    for i in range(0, len(images), 4):
        out.append(rotation.embed_rotations(images[i:i + 4]))
        if i % 200 == 0:
            print(f"{label}: {i}/{len(images)}", flush=True)
    return torch.cat(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--n", type=int, default=1000, help="photos used for training")
    args = parser.parse_args()
    random.seed(5)
    torch.manual_seed(0)

    by_folder: dict[Path, list[Path]] = {}
    for path in core.find_images(args.folder):
        by_folder.setdefault(path.parent, []).append(path)
    folders = list(by_folder.values())
    random.shuffle(folders)
    cut = max(1, int(len(folders) * 0.75))
    train, test = sample(folders[:cut], args.n), sample(folders[cut:], 200)
    print(f"photos: {len(train)} for training, {len(test)} for checking")
    x_train, x_test = embed(train, "training"), embed(test, "check")

    head = torch.nn.Linear(x_train.shape[-1], 4)
    optimizer = torch.optim.AdamW(head.parameters(), lr=0.02, weight_decay=0.02)
    x = x_train.reshape(-1, x_train.shape[-1])
    y = torch.arange(4).repeat(len(train))
    for _ in range(300):
        optimizer.zero_grad()
        torch.nn.functional.cross_entropy(head(x), y).backward()
        optimizer.step()
    torch.save(head.state_dict(), rotation.HEAD_PATH)
    print(f"saved {rotation.HEAD_PATH}")

    if not test:
        return
    with torch.no_grad():
        logp = torch.log_softmax(head(x_test), dim=-1)
    n = len(test)
    # La foto ricevuta è la versione k: le sue rotazioni sono le versioni k, k+1, ...
    found = {k: 0 for k in range(4)}
    wrong_way = 0
    for i in range(n):
        for k in range(4):
            probs = rotation.vote(logp[i][[(k + r) % 4 for r in range(4)]])
            h = int(probs.argmax())
            if h and probs[h] >= rotation.THRESHOLD:
                found[k] += h == k if k else 1
                wrong_way += bool(k) and h != k
    print(f"CHECK on {n} photos, threshold {rotation.THRESHOLD:.0%}")
    for k, name in ((1, "sideways (90° counterclockwise)"), (3, "sideways (90° clockwise)"), (2, "upside down")):
        print(f"  {name}: recognized the right way {found[k] / n:.1%}")
    print(f"  suggestions the wrong way: {wrong_way / (3 * n):.1%}")
    print(f"  upright ones flagged by mistake: {found[0] / n:.1%}")


if __name__ == "__main__":
    main()
