"""Raggruppa i volti simili e li assegna alle persone con un nome.

Funzioni pure sui vettori (lunghezza 1): la somiglianza è il prodotto scalare.
Le soglie vengono dalle prove sulle foto: sopra 0,50 due persone diverse si
confondono in circa lo 0,1-0,2% delle coppie.
"""
from __future__ import annotations

import numpy as np

MATCH = 0.50        # un volto va a una persona con nome
CLUSTER = 0.50      # un volto entra in un gruppo senza nome (confronto col centro)
MERGE = 0.60        # due gruppi sono la stessa persona
SEED_SIDE = 40      # solo volti grandi e netti aprono un gruppo
SEED_SCORE = 0.85
MIN_GROUP = 3       # gruppi più piccoli restano "sconosciuti"
NEIGHBOURS = 3      # si media sui volti confermati più simili


def match_named(vectors: np.ndarray, references: dict[int, np.ndarray],
                rejected: list[set[int]], threshold: float = MATCH) -> list[int | None]:
    """Per ogni volto la persona con nome più simile, se supera la soglia.

    references: persona -> vettori dei volti confermati (n, 128). La somiglianza è la
    media dei NEIGHBOURS volti più vicini (o di tutti, se sono meno): più robusta del
    singolo più vicino, e segue chi cambia crescendo meglio di una media unica.
    rejected: per ogni volto le persone che l'utente ha escluso.
    """
    result: list[int | None] = [None] * len(vectors)
    if not len(vectors) or not references:
        return result
    people = list(references)
    scores = np.full((len(people), len(vectors)), -1.0, np.float32)
    for p, person in enumerate(people):
        sim = vectors @ references[person].T
        k = min(NEIGHBOURS, sim.shape[1])
        top = np.partition(sim, sim.shape[1] - k, axis=1)[:, -k:]
        # Con più vicini si pretende comunque che il migliore superi la soglia.
        mean, best = top.mean(axis=1), top.max(axis=1)
        scores[p] = np.where(best >= threshold, (mean + best) / 2, -1.0)
    for i in range(len(vectors)):
        for p in np.argsort(-scores[:, i]):
            if scores[p, i] < threshold:
                break
            if people[p] not in rejected[i]:
                result[i] = people[p]
                break
    return result


def recognised(sims: np.ndarray, threshold: float = MATCH) -> bool:
    """Se un volto è ancora riconosciuto come la persona, date le somiglianze con i suoi
    volti confermati: la stessa regola di match_named (migliore e media dei più vicini)."""
    if not len(sims):
        return True  # niente con cui confrontarlo: non si può dire che non lo sia
    k = min(NEIGHBOURS, len(sims))
    top = np.partition(sims, len(sims) - k)[-k:]
    best = float(top.max())
    return best >= threshold and (float(top.mean()) + best) / 2 >= threshold


def cluster(vectors: np.ndarray, sides: np.ndarray, scores: np.ndarray,
            photos: list[int]) -> list[int]:
    """Numero di gruppo (da 0, il più numeroso per primo) di ogni volto; -1 = nessuno.

    Due volti della stessa foto non finiscono mai nello stesso gruppo.
    """
    n = len(vectors)
    labels = [-1] * n
    if not n:
        return labels
    seed = (sides >= SEED_SIDE) & (scores >= SEED_SCORE)
    # Prima i volti migliori: i centri dei gruppi partono da quelli.
    order = np.lexsort((-sides, -scores, ~seed))
    sums = np.zeros((0, vectors.shape[1]), np.float32)
    centres = np.zeros_like(sums)
    inside: list[set[int]] = []  # le foto già presenti in ogni gruppo
    for i in order:
        chosen = -1
        if len(centres):
            sim = centres @ vectors[i]
            for g in np.argsort(-sim):
                if sim[g] < CLUSTER:
                    break
                if photos[i] not in inside[g]:
                    chosen = int(g)
                    break
        if chosen < 0:
            if not seed[i]:
                continue
            chosen = len(inside)
            sums = np.vstack([sums, np.zeros((1, vectors.shape[1]), np.float32)])
            centres = np.vstack([centres, vectors[i][None]])
            inside.append(set())
        labels[i] = chosen
        inside[chosen].add(photos[i])
        sums[chosen] += vectors[i]
        centres[chosen] = sums[chosen] / np.linalg.norm(sums[chosen])
    # Unisce i gruppi quasi uguali, dal più grande, se non condividono foto.
    sizes = [labels.count(g) for g in range(len(inside))]
    target = list(range(len(inside)))
    by_size = sorted(range(len(inside)), key=lambda g: -sizes[g])
    for position, big in enumerate(by_size):
        if target[big] != big:
            continue
        rest = [g for g in by_size[position + 1:] if target[g] == g]
        if not rest:
            break
        sim = centres[rest] @ centres[big]
        for g, value in zip(rest, sim):
            if value >= MERGE and not (inside[g] & inside[big]):
                target[g] = big
                inside[big] |= inside[g]
    merged = [target[g] if g >= 0 else -1 for g in labels]
    counts: dict[int, int] = {}
    for g in merged:
        if g >= 0:
            counts[g] = counts.get(g, 0) + 1
    ranked = sorted((g for g, c in counts.items() if c >= MIN_GROUP), key=lambda g: -counts[g])
    rename = {g: number for number, g in enumerate(ranked)}
    return [rename.get(g, -1) for g in merged]
