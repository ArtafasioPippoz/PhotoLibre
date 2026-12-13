"""Ricerca smart: separa dalla frase i filtri sul catalogo, il resto va a CLIP.

Esempio: "torta di compleanno a Roma estate 2010" diventa anno 2010, mesi giugno-agosto,
luogo Roma e la descrizione visiva "birthday cake".
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from photolibre import i18n, labels
from photolibre.i18n import _

MONTHS = {name: i for i, name in enumerate(
    ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
     "settembre", "ottobre", "novembre", "dicembre"), 1)}
SEASONS = {"primavera": (3, 4, 5), "estate": (6, 7, 8), "autunno": (9, 10, 11),
           "inverno": (12, 1, 2)}
# La ricerca capisce le due lingue, qualunque sia quella dell'interfaccia.
MONTHS_EN = {name: i for i, name in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"), 1)}
SEASONS_EN = {"spring": (3, 4, 5), "summer": (6, 7, 8), "autumn": (9, 10, 11),
              "winter": (12, 1, 2)}
DEFECTS = {
    r"sfocat[aeio]|moss[ae]|blurry|blurred|out of focus": "sfocata",
    r"scur[aeio]|bui[ae]|buio|dark|underexposed": "scura",
    r"sovraespost[aeio]|bruciat[aeio]|overexposed": "sovraesposta",
    r"danneggiat[aeio]|rott[aeio]|damaged|broken|corrupt": "danneggiata",
}
BAD_QUALITY = 40
# Nomi che WhatsApp dà alle foto: "IMG-20150731-WA0172.jpg" (Android),
# "WhatsApp Image 2023-04-15 at 12.34.56.jpeg" (computer), cartella "WhatsApp Images".
WHATSAPP = re.compile(r"(?:^|[^A-Za-z])WA\d{4}(?!\d)|whatsapp", re.IGNORECASE)
NUMBERS = {"una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5,
           "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}

# Parole che da sole non descrivono nulla.
FILLER = {"foto", "fotografia", "fotografie", "immagine", "immagini", "di", "del", "della",
          "dello", "dei", "delle", "degli", "in", "nel", "nella", "a", "ad", "al", "alla",
          "con", "e", "il", "lo", "la", "i", "gli", "le", "un", "uno", "una", "su", "sul",
          "sulla", "da", "mostra", "cerca", "tutte",
          "photo", "photos", "picture", "pictures", "image", "images", "of", "the", "an",
          "show", "find", "all", "with", "and", "from"}

# CLIP è addestrato soprattutto in inglese: per le parole più comuni si traduce.
PHRASES = {
    "torta di compleanno": "birthday cake", "albero di natale": "christmas tree",
    "persone a tavola": "people at a dinner table", "foto di gruppo": "group photo",
    "gita in montagna": "mountain hike", "fuochi d'artificio": "fireworks",
    "vigili del fuoco": "firefighters", "campo da calcio": "football pitch",
    "bianco e nero": "black and white",
}
WORDS = {
    "mare": "sea", "spiaggia": "beach", "montagna": "mountain", "montagne": "mountains",
    "neve": "snow", "lago": "lake", "fiume": "river", "bosco": "forest", "prato": "meadow",
    "campagna": "countryside", "giardino": "garden", "parco": "park", "città": "city",
    "strada": "street", "piazza": "town square", "chiesa": "church", "castello": "castle",
    "museo": "museum", "ponte": "bridge", "casa": "house", "cucina": "kitchen",
    "ristorante": "restaurant", "scuola": "school", "palestra": "gym", "piscina": "swimming pool",
    "tramonto": "sunset", "alba": "sunrise", "notte": "night", "cielo": "sky", "nuvole": "clouds",
    "pioggia": "rain", "sole": "sun", "fiore": "flower", "fiori": "flowers", "albero": "tree",
    "alberi": "trees", "cane": "dog", "cani": "dogs", "gatto": "cat", "gatti": "cats",
    "cavallo": "horse", "cavalli": "horses", "mucca": "cow", "mucche": "cows",
    "uccello": "bird", "uccelli": "birds", "pesce": "fish", "animale": "animal",
    "animali": "animals", "bambino": "child", "bambina": "little girl", "bambini": "children",
    "neonato": "newborn baby", "ragazzo": "boy", "ragazza": "girl", "ragazzi": "teenagers",
    "uomo": "man", "donna": "woman", "persona": "person", "persone": "people",
    "gente": "people", "famiglia": "family", "nonno": "grandfather", "nonna": "grandmother",
    "anziani": "elderly people", "gruppo": "group", "sorriso": "smile", "ritratto": "portrait",
    "selfie": "selfie", "torta": "cake", "compleanno": "birthday", "candeline": "candles",
    "natale": "christmas", "pasqua": "easter", "carnevale": "carnival costumes",
    "matrimonio": "wedding", "sposi": "bride and groom", "battesimo": "baptism",
    "comunione": "first communion", "festa": "party", "regalo": "gift", "regali": "gifts",
    "tavola": "dinner table", "tavolo": "table", "cena": "dinner", "pranzo": "lunch",
    "colazione": "breakfast", "cibo": "food", "pizza": "pizza", "pasta": "pasta",
    "gelato": "ice cream", "frutta": "fruit", "vino": "wine", "barca": "boat",
    "barche": "boats", "nave": "ship", "auto": "car", "macchina": "car", "moto": "motorcycle",
    "bicicletta": "bicycle", "bici": "bicycle", "treno": "train", "aereo": "airplane",
    "pallone": "ball", "calcio": "football", "sci": "skiing", "nuoto": "swimming",
    "ballo": "dancing", "concerto": "concert", "teatro": "theatre", "spettacolo": "show",
    "documento": "document", "documenti": "documents", "libro": "book", "disegno": "drawing",
    "quadro": "painting", "statua": "statue", "giocattolo": "toy", "giochi": "toys",
    "divano": "sofa", "letto": "bed", "occhiali": "glasses", "cappello": "hat",
    "rosso": "red", "rossa": "red", "blu": "blue", "verde": "green", "giallo": "yellow",
    "gialla": "yellow", "bianco": "white", "bianca": "white", "nero": "black", "nera": "black",
}
COLORS = {"red", "blue", "green", "yellow", "white", "black"}
PREPOSITIONS = {"in": "in", "nel": "in", "nella": "in", "su": "on", "sul": "on", "sulla": "on",
                "con": "with", "a": "at", "al": "at", "alla": "at", "e": "and"}


def whatsapp(row) -> bool:
    """La foto arriva da WhatsApp? Si guarda il nome e la cartella originali, che il
    catalogo conserva anche dopo la rinomina."""
    for key in ("origin_file", "origin_dir", "file_name"):
        # Niente row.keys(): con decine di migliaia di righe crearne la lista ogni volta
        # costava più del controllo stesso. Una colonna che manca si salta.
        try:
            value = row[key]
        except (IndexError, KeyError):
            continue
        if value and WHATSAPP.search(value):
            return True
    return False


@dataclass
class Query:
    years: set[int] = field(default_factory=set)
    months: set[int] = field(default_factory=set)
    city: str | None = None
    min_persons: int | None = None
    max_persons: int | None = None
    names: list[str] = field(default_factory=list)  # persone riconosciute, tutte presenti
    # Un pezzo del nome ("Mario" per "Mario Rossi"): (parola scritta, le persone che
    # la portano nel nome); basta una di quelle persone.
    partial: list[tuple[str, list[str]]] = field(default_factory=list)
    defects: set[str] = field(default_factory=set)
    bad_only: bool = False
    bad_quality: int = BAD_QUALITY  # soglia di "brutta", dalle preferenze
    whatsapp: bool | None = None  # True: solo da WhatsApp; False: nessuna da WhatsApp
    text: str = ""          # descrizione visiva scritta dall'utente
    english: str = ""       # la stessa in inglese, se conosciamo tutte le parole

    @property
    def has_filters(self) -> bool:
        return bool(self.years or self.months or self.city or self.defects or self.bad_only
                    or self.names or self.partial or self.whatsapp is not None
                    or self.min_persons is not None or self.max_persons is not None)

    def matches(self, row, present: set[str] = frozenset()) -> bool:
        """present: i nomi (casefold) delle persone riconosciute nella foto."""
        if any(name.casefold() not in present for name in self.names):
            return False
        if any(not any(n.casefold() in present for n in who) for _word, who in self.partial):
            return False
        if self.years and row["year"] not in self.years:
            return False
        if self.months and row["month"] not in self.months:
            return False
        if self.city and (row["city"] or "").casefold() != self.city.casefold():
            return False
        if self.min_persons is not None or self.max_persons is not None:
            persons = row["persons"]
            if persons is None:
                return False
            if self.min_persons is not None and persons < self.min_persons:
                return False
            if self.max_persons is not None and persons > self.max_persons:
                return False
        if self.defects and not all(d in (row["quality_note"] or "") for d in self.defects):
            return False
        if self.bad_only and (row["quality"] is None or row["quality"] >= self.bad_quality):
            return False
        if self.whatsapp is not None and whatsapp(row) != self.whatsapp:
            return False
        return True

    def describe(self) -> str:
        """I filtri capiti, nella lingua dell'interfaccia."""
        parts = []
        who = self.names + [word for word, _who in self.partial]
        if who:
            parts.append(_("with {0}").format(f" {_('and')} ".join(who)))
        if self.years:
            parts.append(_("year {0}").format(", ".join(map(str, sorted(self.years)))))
        if self.months:
            parts.append(_("months {0}").format(
                ", ".join(month_name(m) for m in sorted(self.months))))
        if self.city:
            parts.append(_("place {0}").format(self.city))
        low, high = self.min_persons, self.max_persons
        if low is not None or high is not None:
            parts.append(_("no people") if high == 0 else
                         _("{0} people").format(low) if low == high else
                         _("at least {0} person").format(low))
        parts += [labels.show("quality_note", d) for d in sorted(self.defects)]
        if self.whatsapp is not None:
            parts.append(_("from WhatsApp") if self.whatsapp else _("not from WhatsApp"))
        if self.bad_only:
            parts.append(_("quality below {0}").format(self.bad_quality))
        if self.text:
            parts.append(_("picture “{0}”").format(self.text)
                         + (_(" (in English “{0}”)").format(self.english)
                            if self.english else ""))
        return " · ".join(parts)


def month_name(number: int) -> str:
    """Il nome del mese nella lingua dell'interfaccia."""
    return (_("january"), _("february"), _("march"), _("april"), _("may"), _("june"),
            _("july"), _("august"), _("september"), _("october"), _("november"),
            _("december"))[number - 1]


def _translate(text: str) -> str:
    """Traduzione parola per parola; stringa vuota se manca anche una sola parola."""
    for italian, english in PHRASES.items():
        text = re.sub(rf"\b{re.escape(italian)}\b", f"\0{english}\0", text)
    out = []
    for i, chunk in enumerate(text.split("\0")):
        if i % 2:  # frase già tradotta
            out.append(chunk)
            continue
        for word in re.findall(r"[\w']+", chunk):
            if word in WORDS:
                english = WORDS[word]
                # In italiano il colore segue il nome, in inglese lo precede.
                if english in COLORS and out and out[-1] not in PREPOSITIONS.values():
                    out.insert(len(out) - 1, english)
                else:
                    out.append(english)
            elif word in PREPOSITIONS:
                out.append(PREPOSITIONS[word])
            elif word not in FILLER:
                return ""
    return " ".join(out)


def parse(raw: str, cities: list[str], bad_quality: int = BAD_QUALITY,
          names: list[str] | None = None) -> Query:
    query = Query(bad_quality=bad_quality)
    text = " ".join(raw.split())

    def take(pattern: str, flags: int = re.IGNORECASE) -> list[re.Match]:
        nonlocal text
        found = list(re.finditer(pattern, text, flags))
        if found:
            text = " ".join(re.sub(pattern, " ", text, flags=flags).split())
        return found

    # I nomi dati alle persone, prima di tutto il resto (anche i più lunghi per primi).
    for name in sorted(names or [], key=len, reverse=True):
        if take(rf"(?<!\w){re.escape(name)}(?!\w)"):
            query.names.append(name)
    # Poi un pezzo del nome, di almeno 3 lettere. Se è anche una parola che la ricerca
    # conosce ("Mare", "Rosa") vale solo scritto con la maiuscola, come i luoghi.
    pieces: dict[str, list[str]] = {}
    for name in names or []:
        if name not in query.names:
            for word in re.findall(r"\w{3,}", name):
                pieces.setdefault(word.casefold(), []).append(name)
    for piece in sorted(pieces, key=len, reverse=True):
        word = next(w for w in re.findall(r"\w{3,}", pieces[piece][0])
                    if w.casefold() == piece)
        common = piece in WORDS or piece in FILLER or piece in PREPOSITIONS
        found = take(rf"(?<!\w){re.escape(word)}(?!\w)", 0 if common else re.IGNORECASE)
        if found:
            query.partial.append((word, pieces[piece]))

    # Il luogo vale se è preceduto da "a/ad/presso", scritto maiuscolo o è tutta la frase,
    # così un paese dal nome comune non cattura una parola qualsiasi.
    for city in sorted((c for c in cities if c and len(c) >= 3), key=len, reverse=True):
        name = re.escape(city)
        # "in" si aggiunge solo in inglese: in italiano precede spesso parole comuni.
        english = "|near|at|in" if i18n.language() == "en" else "|near"
        if (take(rf"\b(?:vicino a|presso|ad|a{english})\s+{name}(?!\w)")
                or take(rf"(?<!\w){re.escape(city)}(?!\w)", 0)
                or take(rf"^{name}$")):
            query.city = city
            break

    for m in take(r"\b(?:19|20)\d\d\b"):
        query.years.add(int(m[0]))
    for name, number in (*MONTHS.items(), *MONTHS_EN.items()):
        if take(rf"\b{name}\b"):
            query.months.add(number)
    for name, months in (*SEASONS.items(), *SEASONS_EN.items()):
        if take(rf"\b(?:(?:in|d')\s*)?{name}\b"):
            query.months.update(months)

    if take(r"\bsenza (?:persone|gente|nessuno)\b|\bwithout (?:people|anyone)\b|\bno people\b"):
        query.min_persons = query.max_persons = 0
    for m in take(r"\b(\d+|una|due|tre|quattro|cinque|one|two|three|four|five) "
                  r"(?:person[ae]?|people)\b"):
        count = NUMBERS.get(m[1].lower()) or int(m[1])
        query.min_persons = query.max_persons = count
    if take(r"\b(?:con (?:persone|gente)|with people)\b"):
        query.min_persons = 1

    for pattern, defect in DEFECTS.items():
        if take(rf"\b(?:{pattern})\b"):
            query.defects.add(defect)
    if take(r"\b(?:non|senza|not|without|no) (?:da |di |from )?whats\s?app\b"):
        query.whatsapp = False
    elif take(r"\b(?:(?:da|di|from|on|su) )?whats\s?app\b"):
        query.whatsapp = True
    if take(r"\b(?:brutt[aeio]|bad)\b"):
        query.bad_only = True

    words = text.split()
    while words and words[0].lower().strip(",.;") in FILLER:
        words.pop(0)
    while words and words[-1].lower().strip(",.;") in FILLER:
        words.pop()
    query.text = " ".join(words).strip(" ,.;")
    if query.text:
        english = _translate(query.text.lower())
        if english and english != query.text.lower():
            query.english = english
    return query
