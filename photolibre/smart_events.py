"""Eventi intelligenti: le foto scattate insieme (stessa giornata o uscita) diventano
una proposta di evento con un nome fatto da ciò che si sa di loro: che cosa mostrano
(concerto, compleanno, mare… riconosciuti da CLIP sulle impronte già calcolate), il
luogo, il nome della cartella d'origine e, per un compleanno, chi c'è.

Tutto avviene sul computer. Solo il pulsante «Cerca sul web» della finestra apre,
quando lo premi, una ricerca nel browser con il tipo di evento, la città e la data.
"""
from __future__ import annotations

import datetime as dt
import re
import urllib.parse
from collections import Counter
from pathlib import Path

import numpy as np

from photolibre.i18n import _

#: Oltre questa pausa tra due scatti comincia un altro evento.
GAP = dt.timedelta(hours=5)
#: Sotto, non è un evento ma qualche foto sparsa.
MIN_PHOTOS = 3
#: Quanto deve pesare in media un tipo di evento sulle foto del gruppo per proporlo.
MIN_SHARE = 0.30
#: La cartella d'origine dà il nome se raccoglie almeno questa parte del gruppo.
FOLDER_SHARE = 0.5
#: Una persona dà il nome a un compleanno se compare in questa parte delle foto con volti.
PERSON_SHARE = 0.4
#: Le città con almeno questa parte delle foto datate sono «casa»: lì una giornata
#: qualsiasi non è un evento, se non si riconosce che cosa succede.
HOME_SHARE = 0.05
#: Fuori casa, i giorni di fila nello stesso posto sono un viaggio solo.
TRIP_GAP = dt.timedelta(hours=36)
#: Un evento con solo il nome del posto (niente tipo, niente cartella) ha almeno tante foto.
MIN_PLACE_ONLY = 8

# (chiave, nome, descrizione per CLIP). I nomi sono quelli proposti come evento.
KINDS = [
    ("concert", _("Concert"), "a live concert with a stage, spotlights and a crowd"),
    ("birthday", _("Birthday"), "a birthday party with a cake and candles"),
    ("wedding", _("Wedding"), "a wedding with the bride in a white dress"),
    ("ceremony", _("Ceremony"), "a religious ceremony inside a church"),
    ("graduation", _("Graduation"), "a graduation day with a laurel wreath"),
    ("christmas", _("Christmas"), "Christmas with a decorated tree and presents"),
    ("party", _("Party"), "a party with friends dancing at night"),
    ("dinner", _("Dinner"), "friends having dinner together at a restaurant table"),
    ("match", _("Match"), "a sports match in a stadium"),
    ("sea", _("Sea"), "a day at the beach by the sea"),
    ("mountains", _("Mountains"), "a hike on a mountain trail"),
    ("snow", _("Snow"), "skiing in the snow"),
    ("trip", _("Trip"), "sightseeing among the monuments of a historic city"),
    ("museum", _("Museum"), "visiting a museum or an art exhibition"),
    ("fair", _("Amusement park"), "an amusement park with rides"),
    ("carnival", _("Carnival"), "a carnival parade with masks and costumes"),
    ("zoo", _("Zoo"), "wild animals at a zoo"),
]
# Le foto di tutti i giorni: se vincono queste, il gruppo non ha un tipo.
EVERYDAY = [
    "an ordinary photo at home", "a selfie", "a photo of a document or a screenshot",
    "a pet at home", "a plate of food", "a car on the road", "a person at work in an office",
]
#: I tipi per cui ha senso cercare sul web che cosa c'era quel giorno in quella città.
#: Per questi tipi il nome è il luogo, quando si conosce: «Rimini», non «Mare a Rimini».
PLACE_KINDS = {"sea", "mountains", "snow", "trip"}
SEARCHABLE = {"concert", "match", "fair", "carnival", "party", "museum"}

_text_vectors: np.ndarray | None = None


def kind_vectors() -> np.ndarray:
    """Le descrizioni dei tipi (e quelle di tutti i giorni) per CLIP, normalizzate."""
    global _text_vectors
    if _text_vectors is None:
        import open_clip
        import torch

        from photolibre import tagging, visual
        model, _unused, device = tagging.load_clip_model(visual.CLIP_KEY)
        tokenizer = open_clip.get_tokenizer(tagging.CLIP_WEIGHTS[visual.CLIP_KEY][0])
        texts = [f"a photo of {text}" for *_unused, text in KINDS] + \
                [f"a photo of {text}" for text in EVERYDAY]
        with torch.no_grad():
            emb = model.encode_text(tokenizer(texts).to(device))
            emb = emb / emb.norm(dim=-1, keepdim=True)
        _text_vectors = emb.float().cpu().numpy()
    return _text_vectors


def _taken(row) -> dt.datetime | None:
    if row["date_source"] != "EXIF" or not row["date_taken"]:
        return None  # la data del file (copia, download) non dice quando è stata scattata
    try:
        return dt.datetime.fromisoformat(row["date_taken"])
    except ValueError:
        return None


def groups(rows, home: set[str] = frozenset(), country: str | None = None) -> list[list]:
    """Le foto con la data della fotocamera, in ordine di tempo, divise dove tra due
    scatti passano più di GAP ore; i giorni di fila nello stesso posto fuori casa
    restano insieme. Solo i gruppi di almeno MIN_PHOTOS foto."""
    dated = sorted(((t, r) for r in rows if (t := _taken(r)) is not None), key=lambda x: x[0])
    found: list[list] = []
    current: list = []
    last = None
    for taken, row in dated:
        if last is not None and taken - last > GAP:
            found.append(current)
            current = []
        current.append(row)
        last = taken
    if current:
        found.append(current)
    return [g for g in merge_trips(found, home, country) if len(g) >= MIN_PHOTOS]


def home_country(rows) -> str | None:
    """Il paese dove sono state scattate più foto: fuori di lì è una vacanza."""
    countries = Counter(r["country_code"] for r in rows if r["country_code"]
                        and _taken(r) is not None)
    return countries.most_common(1)[0][0] if countries else None


def _country(group) -> str | None:
    return _most_common((r["country_code"] for r in group), 0.5, len(group))


def _abroad(group, country: str | None) -> bool:
    here = _most_common((r["country_code"] for r in group if r["country_code"]), 0.5,
                        sum(1 for r in group if r["country_code"]))
    return bool(country and here and here != country)


def _main_city(group) -> str | None:
    """La città con più foto, anche se non è la metà (una vacanza in giro)."""
    cities = Counter(r["city"] for r in group if r["city"])
    return cities.most_common(1)[0][0] if cities else None


# ----------------------------------------------------------------------
# Feste a data fissa (e Pasqua, calcolata): il nome viene dalla data
# ----------------------------------------------------------------------

HOLIDAYS = {"christmas": _("Christmas"), "new_year": _("New Year's Eve"),
            "ferragosto": _("Ferragosto"), "easter": _("Easter"),
            "easter_monday": _("Easter Monday")}
#: Una festa prende il posto di questi tipi; un concerto, un matrimonio, un compleanno
#: restano quello che sono.
HOLIDAY_OVER = {None, "party", "dinner", "christmas", "sea", "mountains", "snow", "trip",
                "museum", "zoo", "fair"}


def easter(year: int) -> dt.date:
    """La domenica di Pasqua (calendario gregoriano, algoritmo di Meeus)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def holiday(day: dt.date) -> str | None:
    """La festa di quel giorno: christmas (24-26/12), new_year (31/12-1/1), ferragosto
    (15/8), easter, easter_monday; altrimenti None."""
    if day.month == 12 and 24 <= day.day <= 26:
        return "christmas"
    if (day.month, day.day) in ((12, 31), (1, 1)):
        return "new_year"
    if (day.month, day.day) == (8, 15):
        return "ferragosto"
    sunday = easter(day.year)
    if day == sunday:
        return "easter"
    if day == sunday + dt.timedelta(days=1):
        return "easter_monday"
    return None


def _holiday_of(group) -> tuple[str, int] | None:
    """La festa dei giorni del gruppo (al massimo tre: non una vacanza lunga) e l'anno
    del nome: il Capodanno è dell'anno che comincia."""
    # dopo mezzanotte (fino alle 6) è ancora la sera prima, tranne a Capodanno
    days = sorted({_taken(r).date() for r in group})
    if len(days) > 3:
        return None
    found = Counter(h for day in days if (h := holiday(day)))
    if not found:
        return None
    key = found.most_common(1)[0][0]
    year = days[0].year
    if key == "new_year" and days[0].month == 12:
        year += 1
    return key, year


def home_cities(rows) -> set[str]:
    """Le città dove sono state scattate tante foto: casa, lavoro, i nonni."""
    cities = [r["city"] for r in rows if r["city"] and _taken(r) is not None]
    if not cities:
        return set()
    return {city for city, n in Counter(cities).items() if n >= HOME_SHARE * len(cities)}


def _city(group) -> str | None:
    return _most_common((r["city"] for r in group), 0.5, len(group))


def merge_trips(found: list[list], home: set[str], country: str | None = None) -> list[list]:
    """Unisce i giorni di fila passati nello stesso posto fuori casa (una vacanza al
    mare è un evento, non uno al giorno), e all'estero anche in posti diversi (un
    giro in Spagna è una vacanza sola)."""
    merged: list[list] = []
    for group in found:
        if merged:
            before = merged[-1]
            city = _city(group)
            near = _taken(group[0]) - _taken(before[-1]) <= TRIP_GAP
            same_place = city and city not in home and city == _city(before)
            # le foto senza GPS in mezzo a una vacanza all'estero ne fanno parte
            unknown = not any(r["country_code"] for r in group)
            if near and (same_place or (_abroad(before, country)
                                        and (unknown or _abroad(group, country)))):
                before.extend(group)
                continue
        merged.append(list(group))
    return merged


def guess_kind(vectors: list[np.ndarray]) -> tuple[str | None, float]:
    """Il tipo di evento più probabile per le foto del gruppo e quanto pesa (0-1).
    Per ogni foto si fa una scelta morbida tra tutte le descrizioni; poi la media."""
    if not vectors:
        return None, 0.0
    texts = kind_vectors()
    logits = 100.0 * (np.stack(vectors) @ texts.T)
    logits -= logits.max(axis=1, keepdims=True)
    probs = np.exp(logits)
    probs /= probs.sum(axis=1, keepdims=True)
    share = probs.mean(axis=0)
    best = int(share.argmax())
    if best >= len(KINDS) or share[best] < MIN_SHARE:
        return None, float(share[best])
    return KINDS[best][0], float(share[best])


def _most_common(values, share: float, total: int):
    counted = Counter(v for v in values if v)
    if not counted:
        return None
    value, count = counted.most_common(1)[0]
    return value if count >= share * total else None


#: Un compleanno nel giorno giusto prende il posto di questi tipi (una cena, una festa,
#: una giornata qualsiasi); un concerto o un matrimonio restano quello che sono.
BIRTHDAY_OVER = {None, "party", "dinner"}
#: La festa di compleanno può cadere qualche giorno dopo (il sabato).
PARTY_SLACK = 7


#: All'estero questi tipi restano quello che sono; gli altri diventano «Vacanza a …».
ABROAD_KEEP = {"concert", "wedding", "ceremony", "graduation", "birthday", "match"}


def _age(person: str | None, group, people, birthdays, start: dt.datetime) -> int | None:
    """Gli anni che compie `person`, se si sa l'anno di nascita."""
    if not person or not birthdays:
        return None
    pid = next((pid for r in group for pid, name in people.get(r["id"], []) if name == person),
               None)
    born = birthdays.get(pid, "") if pid is not None else ""
    if not born[:4].isdigit():
        return None
    age = start.year - int(born[:4])
    return age if 0 < age < 120 else None


def _birthday_person(group, people, birthdays, slack: int):
    """Chi compie gli anni nei giorni del gruppo (entro `slack` giorni) ed è nelle
    foto: (id, nome) di quello che c'è di più, o None."""
    from photolibre.birthdays import on_day

    present = Counter(pid for r in group for pid, name in people.get(r["id"], []) if name)
    names = {pid: name for r in group for pid, name in people.get(r["id"], []) if name}
    days = {_taken(r).date() for r in group}
    hits = {pid for day in days for pid in on_day(birthdays, day, slack) if pid in present}
    if not hits:
        return None
    pid = max(hits, key=lambda i: present[i])
    return pid, names[pid]


def full_name(name: str, city: str | None, start: dt.datetime) -> str:
    """Il nome con il luogo e l'anno, se non li dice già: «Caparezza» -> «Caparezza a
    Brescia 2022», «Gita a Pisa» -> «Gita a Pisa 2023»."""
    if city and city.casefold() not in name.casefold():
        name = _("{0} in {1}").format(name, city)
    if not re.search(r"\b(19|20)\d\d\b", name):
        name = f"{name} {start:%Y}"
    return name


#: Da cosa si deducono gli eventi intelligenti (le caselle della pagina Eventi).
SOURCES = ("folders", "kind", "place", "people", "birthdays")


def propose(rows, vectors: dict[int, np.ndarray], people: dict[int, list],
            folder_name, taken_names: set[str] = frozenset(),
            home: set[str] | None = None,
            birthdays: dict[int, str] | None = None,
            use: set[str] | frozenset = frozenset(SOURCES),
            country: str | None = None) -> list[dict]:
    """Le proposte: [{name, ids, start, end, kind, share, city, country, folder,
    person}]. `folder_name(cartella)` dà l'evento dal nome della cartella (o "");
    `taken_names`: i nomi già usati, per non unire per sbaglio due eventi diversi;
    `home`: le città di casa (senza, si ricavano da `rows`); `use`: da cosa dedurli
    (SOURCES: nomi delle cartelle, cosa mostrano le foto, luogo, persone, compleanni);
    `country`: il paese di casa (senza, quello con più foto in `rows`)."""
    country = home_country(rows) if country is None else country
    if "place" not in use:
        country = None
    if "kind" not in use:
        vectors = {}
    if "people" not in use:
        people, birthdays = {}, None
    if "birthdays" not in use:
        birthdays = None
    labels = {key: name for key, name, _unused in KINDS}
    home = home_cities(rows) if home is None else home
    proposals = []
    for group in groups(rows, home, country):
        total = len(group)
        kind, share = guess_kind([vectors[r["id"]] for r in group if r["id"] in vectors])
        city = _city(group) if "place" in use else None
        here = _country(group)
        folder = _most_common((r["origin_dir"] for r in group), FOLDER_SHARE, total)
        from_folder = folder_name(Path(folder).name) if folder and "folders" in use else ""
        person = None
        by_date = False  # riconosciuto dalla data del compleanno
        if birthdays:
            if kind == "birthday":
                hit = _birthday_person(group, people, birthdays, PARTY_SLACK)
            elif kind in BIRTHDAY_OVER and len({_taken(r).date() for r in group}) <= 2:
                hit = _birthday_person(group, people, birthdays, 0)
                by_date = hit is not None
            else:
                hit = None
            if hit:
                kind, person = "birthday", hit[1]
        if kind == "birthday" and person is None:
            with_faces = [people[r["id"]] for r in group if people.get(r["id"])]
            names = [name for faces in with_faces for _pid, name in faces if name]
            person = _most_common(names, PERSON_SHARE, len(with_faces)) if with_faces else None
        start = _taken(group[0])
        age = _age(person, group, people, birthdays, start) if kind == "birthday" else None
        abroad = _abroad(group, country)
        party = _holiday_of(group) if kind in HOLIDAY_OVER and not by_date else None
        if from_folder:
            name = from_folder  # il nome che hai dato tu alla cartella vale più di un'ipotesi
        elif abroad and kind not in ABROAD_KEEP and (place := _main_city(group)):
            name = _("Holiday in {0}").format(place)  # all'estero: una vacanza
            city = place
            kind = "holiday"
        elif party:
            name = HOLIDAYS[party[0]]  # Natale, Capodanno: dalla data
            kind = party[0]
        elif kind in PLACE_KINDS and city:
            name = city  # al mare, in montagna: conta dove («Rimini 2023»)
        elif kind:
            name = labels[kind]
            if person:
                name = _("{0} of {1}").format(name, person.split()[0])  # il nome di battesimo
                if age:
                    name = f"{name} ({_('{0} years').format(age)})"
            if city:
                name = _("{0} in {1}").format(name, city)
        elif city and city not in home and total >= MIN_PLACE_ONLY:
            name = city  # una giornata fuori casa, senza un tipo riconosciuto
        else:
            continue  # una giornata qualsiasi: non è un evento
        end = _taken(group[-1])
        # il Capodanno porta l'anno che comincia
        name = full_name(name, city, start if not party or from_folder
                         else dt.datetime(party[1], 1, 1))
        proposals.append({
            "name": name, "ids": [r["id"] for r in group], "start": start, "end": end,
            "kind": kind, "share": share, "city": city, "country": here,
            "folder": folder, "person": person, "from_folder": bool(from_folder),
            "by_date": by_date})
    _unique_names(proposals, taken_names)
    return proposals


def _unique_names(proposals: list[dict], taken: set[str]) -> None:
    """Due gruppi con lo stesso nome (il mare ogni estate) restano eventi diversi:
    si aggiunge l'anno, e se non basta la data."""
    used = {name.casefold() for name in taken}
    counts = Counter(p["name"].casefold() for p in proposals)
    for p in proposals:
        name = p["name"]
        if counts[name.casefold()] > 1 or name.casefold() in used:
            year = f"{p['start']:%Y}"
            base = name[:-5] if name.endswith(" " + year) else name
            name = f"{base} {year}" if base == name else name
            if counts[name.casefold()] > 1 or name.casefold() in used:
                name = f"{base} {p['start']:%Y-%m-%d}"
        used.add(name.casefold())
        p["name"] = name


def why(p: dict) -> str:
    """Da dove viene il nome, in parole: «concerto 62% · Milano · cartella»."""
    if p.get("merged"):
        return _("merged: {0}").format(" + ".join(p["merged"]))
    if p.get("artist"):  # dal biglietto
        hour = f"{p['show']:%H:%M}"
        return (_("ticket: {0}").format(p["ticket"]) if p["ticket"] else _("ticket")) \
            + f" · {hour}"
    labels = {key: name for key, name, _unused in KINDS}
    parts = []
    if p.get("by_date"):
        parts.append(_("birthday on that day"))
    elif p["kind"] == "holiday":
        parts.append(_("abroad"))
    elif p["kind"] in HOLIDAYS and p["kind"] not in labels:
        parts.append(_("from the date"))
    elif p["kind"]:
        parts.append(f"{labels[p['kind']].lower()} {p['share']:.0%}")
    if p["person"]:
        parts.append(p["person"])
    if p["city"]:
        parts.append(p["city"])
    if p["from_folder"]:
        parts.append(_("folder “{0}”").format(Path(p["folder"]).name))
    return " · ".join(parts)


def search_url(p: dict) -> str | None:
    """La ricerca da aprire nel browser per un concerto o un evento pubblico: tipo,
    città e giorno. None se manca la città (senza, la ricerca non trova niente)."""
    if p.get("artist"):  # dal biglietto: chi suonava si sa, si cerca la scaletta
        day = p["show"].strftime("%d/%m/%Y")
        query = f"{p['artist']} {p['city'] or ''} {day} setlist".replace("  ", " ")
        return "https://duckduckgo.com/?" + urllib.parse.urlencode({"q": query})
    if p["kind"] not in SEARCHABLE or not p["city"]:
        return None
    labels = {key: name for key, name, _unused in KINDS}
    day = p["start"].strftime("%d/%m/%Y") if p["start"] else ""
    query = f"{labels[p['kind']].lower()} {p['city']} {day}".strip()
    return "https://duckduckgo.com/?" + urllib.parse.urlencode({"q": query})
