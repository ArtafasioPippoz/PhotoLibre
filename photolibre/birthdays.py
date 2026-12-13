"""Compleanni delle persone: dalla rubrica (file vCard .vcf, esportato da Contatti del
Mac, da Google Contatti, dal telefono) o scritti a mano nella pagina Persone.

Un compleanno si salva come "1966-12-06", o "--12-06" quando l'anno non si sa. La
rubrica si legge sul computer: non va in rete niente.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata

from photolibre.tickets import MONTHS

NO_YEAR = "--"


def _date(year: int | None, month: int, day: int) -> str | None:
    try:
        dt.date(year or 2000, month, day)  # 2000: bisestile, il 29 febbraio vale
    except ValueError:
        return None
    return f"{year:04d}-{month:02d}-{day:02d}" if year else f"{NO_YEAR}{month:02d}-{day:02d}"


def parse_vcard_date(value: str) -> str | None:
    """BDAY di una vCard: 1966-12-06, 19661206, --1206, --12-06, 1966-12-06T00:00:00Z.
    Contatti del Mac scrive l'anno 1604 quando non c'è (X-APPLE-OMIT-YEAR)."""
    value = value.strip()
    match = re.match(r"^(\d{4}|--)-?(\d{2})-?(\d{2})", value)
    if not match:
        return None
    year = None if match[1] == "--" or match[1] == "1604" else int(match[1])
    return _date(year, int(match[2]), int(match[3]))


def parse_typed(text: str) -> str | None | bool:
    """La data scritta a mano: «6/12/1966», «06.12», «6 dicembre», «6 dic 1966»,
    «1966-12-06». Ritorna la data, None se il campo è vuoto, False se non si capisce."""
    text = " ".join(text.split()).casefold()
    if not text:
        return None
    match = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if match:
        return _date(int(match[1]), int(match[2]), int(match[3])) or False
    match = re.fullmatch(r"(\d{1,2})\s*[/.\-]\s*(\d{1,2})(?:\s*[/.\-]\s*(\d{2}|\d{4}))?", text)
    if not match:
        match = re.fullmatch(r"(\d{1,2})\s+([^\W\d_]+)\.?(?:\s+(\d{4}))?", text)
        if not match or match[2] not in MONTHS:
            return False
        month = MONTHS[match[2]]
    else:
        month = int(match[2])
    year = match[3]
    if year and len(year) == 2:  # «66» -> 1966, «12» -> 2012
        year = ("20" if int(year) <= dt.date.today().year % 100 else "19") + year
    return _date(int(year) if year else None, month, int(match[1])) or False


def shown(birthday: str | None) -> str:
    """Come si mostra: «06/12/1966», «06/12»."""
    if not birthday:
        return ""
    month, day = birthday.split("-")[-2:]
    return f"{day}/{month}" if birthday.startswith(NO_YEAR) else f"{day}/{month}/{birthday[:4]}"


def month_day(birthday: str) -> tuple[int, int]:
    month, day = birthday.split("-")[-2:]  # "1966-12-06" e "--12-06"
    return int(month), int(day)


def read_vcf(text: str) -> dict[str, str]:
    """Nome -> compleanno, per i contatti della rubrica che ce l'hanno. Il nome è FN
    (come si mostra), o N (cognome;nome) se FN manca."""
    text = re.sub(r"\r?\n[ \t]", "", text)  # righe lunghe spezzate (RFC 6350)
    found: dict[str, str] = {}
    for card in re.split(r"(?im)^BEGIN:VCARD\s*$", text):
        name = birthday = None
        for line in card.splitlines():
            key, _sep, value = line.partition(":")
            field = key.split(";")[0].split(".")[-1].upper()  # «item1.BDAY» di Apple
            if field == "FN" and value.strip():
                name = _unescape(value)
            elif field == "N" and not name:
                parts = [_unescape(p) for p in value.split(";")]
                name = " ".join(p for p in (parts[1:2] + parts[:1]) if p) or None
            elif field == "BDAY":
                birthday = parse_vcard_date(value)
        if name and birthday:
            found[name] = birthday
    return found


def _unescape(value: str) -> str:
    return " ".join(value.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").split())


def _key(name: str) -> str:
    """Il nome per il confronto: senza accenti e maiuscole, parole in ordine."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().casefold()
    return " ".join(sorted(re.findall(r"\w+", plain)))


def match(contacts: dict[str, str], people: dict[int, str]) -> dict[int, tuple[str, str]]:
    """Le persone (id -> nome) che si trovano nella rubrica: id -> (nome in rubrica,
    compleanno). Vale lo stesso nome anche con l'ordine invertito e senza accenti
    («Rossi Mario», «Mário Rossi»); un nome solo («Anna») vale se in rubrica c'è un solo
    contatto con quel nome di battesimo."""
    by_key = {_key(name): (name, day) for name, day in contacts.items()}
    by_first: dict[str, list] = {}
    for name, day in contacts.items():
        words = _key(name.split()[0]) if name.split() else ""
        by_first.setdefault(words, []).append((name, day))
    found = {}
    for person_id, name in people.items():
        if not name:
            continue
        hit = by_key.get(_key(name))
        if hit is None and len(name.split()) == 1:
            same = by_first.get(_key(name), [])
            hit = same[0] if len(same) == 1 else None
        if hit:
            found[person_id] = hit
    return found


def on_day(birthdays: dict[int, str], day: dt.date, slack: int = 0) -> list[int]:
    """Le persone che compiono gli anni quel giorno (o entro `slack` giorni: la festa
    il sabato dopo)."""
    found = []
    for person_id, birthday in birthdays.items():
        month, d = month_day(birthday)
        for year in (day.year - 1, day.year, day.year + 1):
            try:
                party = dt.date(year, month, d)
            except ValueError:  # 29 febbraio in un anno normale: il 28
                party = dt.date(year, month, 28)
            if abs((day - party).days) <= slack:
                found.append(person_id)
                break
    return found


# ----------------------------------------------------------------------
# Altri formati di rubrica: Contatti del Mac (.abbu), CSV di Outlook e Google,
# Contatti di Windows (.contact)
# ----------------------------------------------------------------------

#: Le date di Core Data contano i secondi dal 1° gennaio 2001.
_CORE_DATA = dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc)


def read_abcddb(path) -> dict[str, str]:
    """Un database di Contatti del Mac (AddressBook-v22.abcddb), letto senza toccarlo.
    Nome e cognome, e anche il soprannome («Pippo»), danno il compleanno."""
    import sqlite3
    import urllib.parse

    uri = "file:" + urllib.parse.quote(str(path)) + "?mode=ro&immutable=1"
    found: dict[str, str] = {}
    try:
        con = sqlite3.connect(uri, uri=True)
        rows = con.execute(
            "SELECT ZFIRSTNAME, ZMIDDLENAME, ZLASTNAME, ZNICKNAME, ZBIRTHDAY, "
            "ZBIRTHDAYYEARLESS, ZBIRTHDAYYEAR FROM ZABCDRECORD "
            "WHERE ZBIRTHDAY IS NOT NULL OR ZBIRTHDAYYEARLESS IS NOT NULL").fetchall()
        con.close()
    except sqlite3.Error:
        return found
    for first, middle, last, nick, when, yearless, year in rows:
        if when is not None:  # mezzogiorno UTC del giorno giusto
            day = (_CORE_DATA + dt.timedelta(seconds=when)).date()
            month, d = day.month, day.day
        else:  # secondi dall'inizio di un anno non bisestile
            day = (dt.datetime(2001, 1, 1) + dt.timedelta(seconds=yearless)).date()
            month, d = day.month, day.day
        year = int(year) if year and int(year) not in (1604, 0) else None
        birthday = _date(year, month, d)
        if not birthday:
            continue
        name = " ".join(p for p in (first, middle, last) if p)
        for key in (name, " ".join(p for p in (first, last) if p), nick):
            if key and key.strip():
                found[" ".join(key.split())] = birthday
    return found


def read_abbu(path) -> dict[str, str]:
    """Un archivio di Contatti del Mac (File → Esporta → Archivio Contatti…): una
    cartella con un database per ogni account (iCloud, Google…)."""
    from pathlib import Path

    found: dict[str, str] = {}
    for db in sorted(Path(path).rglob("*.abcddb")):
        if "ABAssistantChangelog" not in db.name:
            found.update(read_abcddb(db))
    return found


# Le intestazioni delle colonne di Outlook e Google, in italiano e in inglese.
_CSV_BIRTHDAY = ("birthday", "compleanno", "data di nascita", "birth date", "geburtstag",
                 "anniversaire", "cumpleaños")
_CSV_FIRST = ("first name", "given name", "nome", "vorname", "prénom")
_CSV_MIDDLE = ("middle name", "additional name", "secondo nome")
_CSV_LAST = ("last name", "family name", "cognome", "nachname", "nom")
_CSV_FULL = ("name", "display name", "nome visualizzato", "nome completo", "full name")
_CSV_NICK = ("nickname", "soprannome")


def read_csv(text: str) -> dict[str, str]:
    """Il CSV di Outlook («Esporta in un file → Valori separati da virgola») o di
    Google Contatti. Le date «6/12/1966» si leggono giorno/mese se una supera il 12 o
    se le colonne sono in italiano, altrimenti mese/giorno come in Outlook inglese."""
    import csv
    import io

    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿")), dialect))
    if not rows:
        return {}
    header = [h.strip().casefold() for h in rows[0]]

    def column(names):
        return next((i for i, h in enumerate(header) if h in names), None)

    birthday = column(_CSV_BIRTHDAY)
    if birthday is None:
        return {}
    first, middle, last = column(_CSV_FIRST), column(_CSV_MIDDLE), column(_CSV_LAST)
    full, nick = column(_CSV_FULL), column(_CSV_NICK)
    italian = "compleanno" in header or "cognome" in header

    def cell(row, i):
        return row[i].strip() if i is not None and i < len(row) else ""

    values = [cell(r, birthday) for r in rows[1:]]
    pairs = [re.match(r"^\s*(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})", v) for v in values]
    day_first = italian or any(m and int(m[1]) > 12 for m in pairs)
    if any(m and int(m[2]) > 12 for m in pairs):
        day_first = False
    found: dict[str, str] = {}
    for row in rows[1:]:
        value = cell(row, birthday)
        if not value or value.startswith(("0/0/", "00/00/", "0.0.")):
            continue  # Outlook scrive 0/0/00 quando manca
        when = parse_vcard_date(value)
        if when is None:
            m = re.match(r"^\s*(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{2,4}))?", value)
            if not m:
                continue
            a, b = int(m[1]), int(m[2])
            day, month = (a, b) if day_first else (b, a)
            year = m[3]
            if year and len(year) == 2:
                year = ("20" if int(year) <= dt.date.today().year % 100 else "19") + year
            when = _date(int(year) if year and int(year) > 1604 else None, month, day)
        if not when:
            continue
        names = [" ".join(p for p in (cell(row, first), cell(row, middle), cell(row, last)) if p),
                 " ".join(p for p in (cell(row, first), cell(row, last)) if p),
                 cell(row, full), cell(row, nick)]
        for name in names:
            if name:
                found[" ".join(name.split())] = when
    return found


def read_contact(text: str) -> dict[str, str]:
    """Un file .contact di Contatti di Windows (XML): nome e data «wab:Birthday»."""
    def tag(name):
        m = re.search(rf"<c:{name}[^>]*>([^<]*)</c:{name}>", text)
        return " ".join(m[1].split()) if m else ""

    birthday = None
    for block in re.findall(r"<c:Date\b.*?</c:Date>", text, re.S):
        if "birthday" in block.casefold():
            value = re.search(r"<c:Value[^>]*>([^<]+)</c:Value>", block)
            birthday = parse_vcard_date(value[1]) if value else None
            break
    if not birthday:
        return {}
    found = {}
    for name in (tag("FormattedName"), " ".join(p for p in (tag("GivenName"), tag("FamilyName"))
                                                 if p), tag("NickName")):
        if name:
            found[name] = birthday
    return found


#: I file che read_file sa leggere, per la finestra di scelta.
FILE_TYPES = "*.vcf *.vcard *.abbu *.abcddb *.csv *.contact"


def read_file(path) -> dict[str, str]:
    """Nome -> compleanno da un file di rubrica, qualunque sia il formato: vCard,
    archivio di Contatti del Mac, CSV di Outlook o Google, .contact di Windows, o una
    cartella di file .contact."""
    from pathlib import Path

    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".abbu" or (path.is_dir() and any(path.rglob("*.abcddb"))):
        return read_abbu(path)
    if path.is_dir() or suffix == ".contact":
        # La cartella Contatti di Windows: scelto un file, si leggono tutti i suoi vicini.
        folder = path if path.is_dir() else path.parent
        found: dict[str, str] = {}
        for file in sorted(folder.glob("*.contact")):
            found.update(read_contact(_text(file)))
        return found
    if suffix == ".abcddb":
        return read_abcddb(path)
    text = _text(path)
    if suffix == ".csv":
        return read_csv(text)
    return read_vcf(text)


def _text(path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):  # Outlook scrive anche UTF-16
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if encoding != "utf-16" or "\x00" not in text:
            return text
    return data.decode("utf-8", errors="replace")
