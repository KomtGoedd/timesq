"""Knowledge library: manuals, tutorials, videos and FAQ per device model (US-08, US-09, US-35).

The content lives in code for the prototype. In production it comes from the CMS that the
content manager maintains (US-37). Kept free of Flask so the search rules are easy to test.
"""
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

ARTICLE_TYPES = ("Handleiding", "Tutorial", "Video", "FAQ")
TOPICS = ("Configuratie", "Synchronisatie", "Software-updates", "Batterij", "Probleemoplossing")
DEFAULT_LANGUAGE = "nl"
FALLBACK_LANGUAGE = "en"

PULSE_S2 = "Pulse S2 Smartwatch"
PULSE_ACTIVE = "Pulse Active Tracker"
PULSE_PRO = "Pulse Pro Titanium"
STRIDE = "Stride Run GPS"


@dataclass(frozen=True)
class Article:
    key: str                     # same key = same article in another language
    language: str
    type: str
    topic: str
    title: str
    summary: str
    steps: tuple[str, ...]
    models: tuple[str, ...] = ()  # empty = applies to every device
    tags: tuple[str, ...] = ()
    duration: str = ""           # videos only, e.g. "2:40"
    subtitles: tuple[str, ...] = ()  # subtitle languages, videos only

    def __post_init__(self):
        if self.type not in ARTICLE_TYPES or self.topic not in TOPICS:
            raise ValueError(f"Onbekend type of onderwerp in artikel {self.key}")
        if self.type == "Video" and not self.subtitles:
            raise ValueError(f"Video {self.key} heeft geen ondertiteling")  # US-08: every video has subtitles

    @property
    def slug(self) -> str:
        return self.key

    def applies_to(self, model: str | None) -> bool:
        return model is None or not self.models or model in self.models


ARTICLES: tuple[Article, ...] = (
    Article(
        "batterij-optimaal-laden", "nl", "Video", "Batterij", "Batterij optimaal laden",
        "In 2:40 zie je hoe je de batterij van je Pulse langer gezond houdt.",
        ("Laad bij voorkeur tussen 20% en 80%.",
         "Gebruik de magnetische oplader van Time Square; andere opladers laden te snel of te heet.",
         "Laat je horloge niet in de zon of in een warme auto liggen tijdens het laden.",
         "Zet 'Geoptimaliseerd laden' aan via Instellingen > Batterij."),
        (PULSE_S2, PULSE_ACTIVE, PULSE_PRO), ("batterij", "accu", "opladen", "laden", "leeg", "oplader"),
        duration="2:40", subtitles=("nl", "en"),
    ),
    Article(
        "batterijbeheer", "nl", "Handleiding", "Batterij", "Handleiding: batterijbeheer",
        "Batterijgezondheid lezen, stroom besparen en weten wanneer vervanging nodig is.",
        ("Open in de app je apparaat en tik op Device Health Score om de batterijgezondheid te zien.",
         "Onder 80% batterijgezondheid raden we vervanging aan; binnen de garantie is dat gratis.",
         "Bespaar stroom: zet 'Altijd aan'-scherm uit en meet je hartslag om de 10 minuten in plaats van continu.",
         "Laadt je apparaat niet op? Maak de laadcontacten schoon met een droge doek en probeer een andere USB-poort."),
        (PULSE_S2, PULSE_ACTIVE, PULSE_PRO, STRIDE), ("batterij", "accu", "stroom", "laadt", "leeg", "vervangen"),
    ),
    Article(
        "opnieuw-koppelen", "nl", "Tutorial", "Synchronisatie", "Tutorial: opnieuw koppelen met je telefoon",
        "Synchroniseert je horloge niet meer? Koppel het in vijf stappen opnieuw.",
        ("Zet Bluetooth op je telefoon uit en weer aan.",
         "Vergeet het horloge in de Bluetooth-instellingen van je telefoon.",
         "Houd op je horloge de zijknop 10 seconden ingedrukt tot het logo verschijnt.",
         "Open in de app Apparaten > Toevoegen > Bluetooth/NFC en kies je horloge.",
         "Wacht tot de eerste synchronisatie klaar is (ongeveer 2 minuten)."),
        (), ("bluetooth", "koppelen", "synchroniseren", "sync", "verbinding", "telefoon", "pairen"),
    ),
    Article(
        "software-update-installeren", "nl", "Handleiding", "Software-updates", "Software-update installeren",
        "Zo installeer je de nieuwste software en wat je doet als een update mislukt.",
        ("Zorg dat je horloge minstens 50% batterij heeft en op de oplader ligt.",
         "Open in de app je apparaat; staat er 'Update beschikbaar', tik dan op Nu updaten.",
         "Houd je telefoon tijdens de update binnen 5 meter van het horloge.",
         "Mislukt de update? Herstart het horloge en probeer het opnieuw. Lukt het nog niet, meld dan een probleem."),
        (), ("software", "update", "firmware", "versie", "installeren", "beveiligingsupdate"),
    ),
    Article(
        "hartslagsensor", "nl", "Handleiding", "Probleemoplossing", "Hartslagmeting klopt niet",
        "Wat je kunt doen als de hartslag wegvalt of onrealistisch hoog of laag is.",
        ("Draag het horloge een vingerbreedte boven je polsbot, strak maar comfortabel.",
         "Maak de sensor aan de achterkant schoon met een licht vochtige doek.",
         "Tatoeages en koude handen kunnen de meting verstoren; warm eerst rustig op.",
         "Blijft het probleem? Gebruik Probleem melden: de diagnose controleert de sensoren van je apparaat."),
        (PULSE_S2, PULSE_ACTIVE, PULSE_PRO), ("hartslag", "sensor", "meting", "pols", "hartslagmeter"),
    ),
    Article(
        "pulse-s2-instellen", "nl", "Handleiding", "Configuratie", "Pulse S2: aan de slag",
        "De eerste keer instellen: taal, wijzerplaat, meldingen en sportprofielen.",
        ("Laad het horloge volledig op en zet het aan met de zijknop.",
         "Registreer het in de app via de QR-code op de verpakking.",
         "Kies onder Instellingen > Wijzerplaat een van de 12 wijzerplaten.",
         "Bepaal onder Meldingen welke apps je horloge laten trillen.",
         "Voeg onder Sport je favoriete sporten toe, zoals hardlopen en fietsen."),
        (PULSE_S2,), ("instellen", "installatie", "starten", "wijzerplaat", "meldingen", "configureren"),
    ),
    Article(
        "pulse-active-waterdicht", "nl", "FAQ", "Configuratie", "Kan ik zwemmen met de Pulse Active Tracker?",
        "Ja, tot 50 meter diepte (5 ATM). Niet geschikt voor duiken of de sauna.",
        ("Zet de zwemmodus aan, zodat het scherm niet reageert op water.",
         "Spoel de tracker na zwemmen in zee of chloorwater af met kraanwater.",
         "Laad pas op als de laadcontacten droog zijn."),
        (PULSE_ACTIVE,), ("zwemmen", "water", "waterdicht", "douchen", "atm"),
    ),
    Article(
        "stride-gps-calibrate", "en", "Tutorial", "Probleemoplossing", "Calibrating the GPS of your Stride Run",
        "Inaccurate distance or pace? Recalibrate the GPS in four steps.",
        ("Go outside, away from tall buildings, and open the Run app.",
         "Wait until the GPS icon turns green (up to 60 seconds).",
         "Run or walk at a steady pace for 10 minutes.",
         "Sync the watch with the app to save the calibration."),
        (STRIDE,), ("gps", "afstand", "tempo", "kalibreren", "calibrate", "distance", "pace", "hardlopen"),
    ),
    Article(
        "garantie", "nl", "FAQ", "Probleemoplossing", "Hoe lang heb ik garantie?",
        "Twee jaar vanaf de aankoopdatum. Je ziet de einddatum bij je apparaat.",
        ("Open Apparaten en kies je apparaat: onder Specificaties & garantie staat de einddatum.",
         "Binnen de garantie is reparatie gratis; daarna krijg je vooraf een prijsopgave."),
        (), ("garantie", "garantietermijn", "reparatie", "gratis", "aankoopdatum"),
    ),
    Article(
        "reparatie-duur", "nl", "FAQ", "Probleemoplossing", "Hoe lang duurt een reparatie?",
        "Gemiddeld 10 werkdagen. Je volgt elke stap in Mijn verzoeken.",
        ("Na je melding beoordelen we het apparaat binnen 2 werkdagen.",
         "Je krijgt een melding bij elke stap: beoordeling, reparatie en verzending."),
        (), ("reparatie", "duur", "status", "verzoek", "werkdagen"),
    ),
    Article(
        "inruilen", "nl", "FAQ", "Batterij", "Kan ik mijn oude wearable inruilen?",
        "Ja. Open de Health Score van je apparaat en kies Inruilen / refurbish.",
        ("Je ziet direct een indicatieve inruilwaarde.",
         "Na ontvangst en controle krijg je de waarde als tegoed of terugbetaling."),
        (), ("inruilen", "refurbish", "oud", "recyclen", "duurzaam", "tegoed"),
    ),
    Article(
        "batterij-optimaal-laden", "en", "Video", "Batterij", "Charging your battery the right way",
        "Learn in 2:40 how to keep the battery of your Pulse healthy.",
        ("Charge between 20% and 80% when possible.",
         "Use the Time Square magnetic charger.",
         "Do not charge in direct sunlight.",
         "Turn on Optimised charging in Settings > Battery."),
        (PULSE_S2, PULSE_ACTIVE, PULSE_PRO), ("battery", "charging", "charger"),
        duration="2:40", subtitles=("en", "nl"),
    ),
)


def articles_for(language: str = DEFAULT_LANGUAGE) -> list[Article]:
    """One version per article: the user's language, else English (US-08)."""
    chosen: dict[str, Article] = {}
    for article in ARTICLES:
        current = chosen.get(article.key)
        if article.language == language:
            chosen[article.key] = article
        elif current is None or (current.language != language and article.language == FALLBACK_LANGUAGE):
            chosen[article.key] = article
    return list(chosen.values())


def get_article(slug: str, language: str = DEFAULT_LANGUAGE) -> Article | None:
    return next((a for a in articles_for(language) if a.slug == slug), None)


def for_models(models: set[str] | None, language: str = DEFAULT_LANGUAGE) -> list[Article]:
    """Articles for these models (and general articles). None = no filter."""
    items = articles_for(language)
    if models is None:
        return items
    return [a for a in items if not a.models or set(a.models) & models]


def faq(language: str = DEFAULT_LANGUAGE) -> list[Article]:
    return [a for a in articles_for(language) if a.type == "FAQ"]


# --------------------------------------------------------------------------- #
# Search (US-09): ranked by relevance, filtered on the device, tolerant to typos
# --------------------------------------------------------------------------- #
STOPWORDS = {"de", "het", "een", "en", "van", "mijn", "ik", "is", "in", "op", "te", "met", "voor", "hoe",
             "wat", "kan", "je", "the", "a", "of", "to", "my", "how", "bij", "wordt", "word", "niet", "geen",
             "als", "dan", "wel", "er", "nog", "werkt"}
FIELD_WEIGHTS = (("title", 3.0), ("tags", 2.5), ("summary", 1.5), ("body", 1.0))
FUZZY_CUTOFF = 0.78
RELATIVE_CUTOFF = 0.4  # results scoring below 40% of the best hit are left out as noise


def tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return [t for t in re.findall(r"[a-z0-9]+", text) if t not in STOPWORDS]


def _similarity(query: str, word: str) -> float:
    if query == word:
        return 1.0
    if len(query) >= 3 and len(word) >= 3 and (word.startswith(query) or query.startswith(word)):
        return 0.9
    if len(query) >= 4:
        ratio = SequenceMatcher(None, query, word).ratio()
        if ratio >= FUZZY_CUTOFF:
            return ratio * 0.8  # a typo counts, but less than an exact hit
    return 0.0


def _fields(article: Article) -> dict[str, list[str]]:
    return {
        "title": tokens(article.title),
        "tags": tokens(" ".join(article.tags)),
        "summary": tokens(article.summary),
        "body": tokens(" ".join(article.steps)),
    }


def score(article: Article, query_tokens: list[str]) -> float:
    fields = _fields(article)
    total, matched = 0.0, 0
    for q in query_tokens:
        best = 0.0
        for name, weight in FIELD_WEIGHTS:
            sim = max((_similarity(q, w) for w in fields[name]), default=0.0)
            best = max(best, sim * weight)
        if best:
            matched += 1
            total += best
    # At least half of the search words must match, otherwise the result is not relevant.
    if not query_tokens or matched * 2 < len(query_tokens):
        return 0.0
    return total


def search(query: str, models: set[str] | None = None, language: str = DEFAULT_LANGUAGE) -> list[Article]:
    query_tokens = tokens(query)
    results = []
    for article in for_models(models, language):
        value = score(article, query_tokens)
        if value:
            specific = 1 if article.models else 0  # an article for your own model ranks above a general one
            results.append((value, specific, article))
    results.sort(key=lambda r: (r[0], r[1]), reverse=True)
    if not results:
        return []
    best = results[0][0]
    return [article for value, _, article in results if value >= best * RELATIVE_CUTOFF]


def suggestions(models: set[str] | None = None, language: str = DEFAULT_LANGUAGE, limit: int = 3) -> list[Article]:
    """Shown when nothing was found: the most useful articles for these devices."""
    items = for_models(models, language)
    items.sort(key=lambda a: (bool(a.models), a.type in ("Video", "Handleiding")), reverse=True)
    return items[:limit]
