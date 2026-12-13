"""After-sales business rules, kept free of Flask so they are easy to test.

Device Health Score, maintenance prediction and tips (Wearable Lifecycle Coach),
automatic diagnosis, trade-in value, proactive notifications and the rule-based
support chatbot. All numbers are indicative demo rules, not real battery models.
"""
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select

from .extensions import db
from .models import Device, Notification, Product, SupportTicket, User

LATEST_SOFTWARE = "3.3"

# Battery health below this percentage counts as "aan vervanging toe".
BATTERY_REPLACE_AT = 70
# Indicative wear: battery health lost per month of normal use.
BATTERY_LOSS_PER_MONTH = 1.5

# Indicative impact of one repair / refurbish instead of a new device.
CO2_KG_PER_REPAIR = 8.5
EWASTE_G_PER_REPAIR = 45


# --------------------------------------------------------------------------- #
# Device Health Score (US-29)
# --------------------------------------------------------------------------- #
def _version(text: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in text.split("."))
    except ValueError:
        return (0,)


def software_up_to_date(device: Device) -> bool:
    return _version(device.software_version) >= _version(LATEST_SOFTWARE)


def software_points(device: Device) -> int:
    behind = round((_version(LATEST_SOFTWARE)[-1] - _version(device.software_version)[-1]))
    if software_up_to_date(device):
        return 100
    return 60 if behind <= 1 else 30


@dataclass
class HealthScore:
    score: int
    label: str
    tone: str  # good / ok / bad
    battery: int
    sensors: int
    software: int


def battery_points(battery_health: int) -> int:
    """A battery at 50% capacity or less is worn out: 100% -> 100 points, 50% -> 0."""
    return max(0, min(100, (battery_health - 50) * 2))


def health_score(device: Device) -> HealthScore:
    """Weighted score: battery 50%, sensors 25%, software 25%."""
    battery = battery_points(device.battery_health)
    sensors = 100 if device.sensors_ok else 0
    software = software_points(device)
    score = round(battery * 0.5 + sensors * 0.25 + software * 0.25)
    if score >= 80:
        label, tone = "Goed", "good"
    elif score >= 60:
        label, tone = "Let op", "ok"
    else:
        label, tone = "Actie nodig", "bad"
    return HealthScore(score, label, tone, battery, sensors, software)


# --------------------------------------------------------------------------- #
# Prediction and tips (US-30)
# --------------------------------------------------------------------------- #
@dataclass
class Prediction:
    months_left: int
    text: str
    certainty: str


def battery_prediction(device: Device) -> Prediction:
    margin = device.battery_health - BATTERY_REPLACE_AT
    # Heavy use (many charge cycles per month) wears the battery faster.
    months_owned = max(1, (date.today() - device.purchase_date).days // 30)
    cycles_per_month = device.charge_cycles / months_owned
    loss = BATTERY_LOSS_PER_MONTH * (1.3 if cycles_per_month > 25 else 1.0)
    months = max(0, int(margin / loss))
    certainty = "gemiddeld" if months_owned >= 6 else "laag (weinig gebruiksdata)"
    if months == 0:
        text = "De batterij is nu aan vervanging toe."
    elif months == 1:
        text = "De batterij is naar verwachting over ca. 1 maand aan vervanging toe."
    else:
        text = f"De batterij is naar verwachting over ca. {months} maanden aan vervanging toe."
    return Prediction(months, text, certainty)


def care_tips(device: Device) -> list[str]:
    tips = []
    if not software_up_to_date(device):
        tips.append(f"Update naar software v{LATEST_SOFTWARE}: dat verbetert het batterijbeheer.")
    tips.append("Laad op tussen 20% en 80%; volledig leeg laten lopen slijt de batterij sneller.")
    if device.battery_health < 85:
        tips.append("Zet het always-on display uit en verlaag de helderheid.")
    if not device.sensors_ok:
        tips.append("Maak de sensoren aan de achterkant schoon met een droge doek.")
    tips.append("Bewaar je wearable niet in de volle zon of in een hete auto.")
    return tips


# --------------------------------------------------------------------------- #
# Circular options and impact (US-31)
# --------------------------------------------------------------------------- #
def trade_in_value_cents(device: Device) -> int:
    """Indicative trade-in value: new price, minus age, scaled by the health score."""
    age_years = (date.today() - device.purchase_date).days / 365
    age_factor = max(0.15, 0.6 - 0.15 * age_years)
    value = device.product.price_cents * age_factor * (health_score(device).score / 100)
    return int(round(value / 500) * 500)  # round to whole 5 euros


@dataclass
class Impact:
    repairs: int
    co2_kg: float
    ewaste_g: int
    badge_steps: list[tuple[str, bool]] = field(default_factory=list)

    @property
    def badge_done(self) -> int:
        return sum(1 for _label, done in self.badge_steps if done)

    @property
    def has_badge(self) -> bool:
        return self.badge_done == len(self.badge_steps)


def impact_for(user: User) -> Impact:
    circular = [
        t for t in user.tickets
        if t.type in ("Reparatie", "Garantie", "Inruil") and t.status == "Afgerond"
    ]
    devices = user.devices
    steps = [
        ("Apparaat geregistreerd", bool(devices)),
        ("Software up-to-date", bool(devices) and all(software_up_to_date(d) for d in devices)),
        ("Gerepareerd of ingeruild in plaats van vervangen", bool(circular)),
    ]
    return Impact(
        repairs=len(circular),
        co2_kg=round(len(circular) * CO2_KG_PER_REPAIR, 1),
        ewaste_g=len(circular) * EWASTE_G_PER_REPAIR,
        badge_steps=steps,
    )


# --------------------------------------------------------------------------- #
# Automatic diagnosis (US-13)
# --------------------------------------------------------------------------- #
@dataclass
class Diagnosis:
    finding: str
    steps: list[str]
    serious: bool  # True: self-service is unlikely to fix it


def diagnose(device: Device, category: str) -> Diagnosis:
    if category == "Batterij":
        if device.battery_health < BATTERY_REPLACE_AT + 10:
            return Diagnosis(
                f"Batterijgezondheid {device.battery_health}%, onder de drempel van {BATTERY_REPLACE_AT + 10}%.",
                ["Zet het always-on display uit.", "Controleer welke apps veel energie gebruiken.",
                 "Helpt dit niet? Dan is een nieuwe batterij de beste oplossing."],
                serious=True,
            )
        return Diagnosis(
            f"Batterijgezondheid {device.battery_health}%: de batterij zelf is in orde.",
            ["Zet het always-on display uit.", "Schakel gps uit als je die niet gebruikt.",
             "Herstart het apparaat (houd de knop 10 seconden ingedrukt)."],
            serious=False,
        )
    if category == "Sensor":
        if not device.sensors_ok:
            return Diagnosis("Sensorfout gedetecteerd bij de laatste synchronisatie.",
                             ["Maak de sensoren schoon met een droge doek.", "Draag het horloge iets strakker.",
                              "Blijft de fout? Dan moet de sensor worden nagekeken."], serious=True)
        return Diagnosis("Geen sensorfouten gevonden.",
                         ["Maak de sensoren schoon.", "Draag het horloge een vinger breed boven je polsbot."],
                         serious=False)
    if category in ("Verbinding", "Synchronisatie"):
        if not software_up_to_date(device):
            return Diagnosis(f"Software v{device.software_version} is verouderd; v{LATEST_SOFTWARE} lost "
                             "bekende verbindingsproblemen op.",
                             ["Installeer de update via Apparaatdetails.", "Zet Bluetooth op je telefoon uit en aan."],
                             serious=False)
        return Diagnosis("Software is actueel; geen bekende storing.",
                         ["Zet Bluetooth op je telefoon uit en aan.", "Ontkoppel het apparaat en koppel opnieuw.",
                          "Herstart telefoon en horloge."], serious=False)
    return Diagnosis("Geen automatische diagnose voor deze categorie.",
                     ["Beschrijf het probleem zo precies mogelijk en voeg een foto of video toe."], serious=True)


def ticket_type_for(device: Device) -> str:
    return "Garantie" if device.under_warranty else "Reparatie"


# --------------------------------------------------------------------------- #
# Notifications (US-06 updates, US-07 maintenance/battery)
# --------------------------------------------------------------------------- #
def notify(user: User, kind: str, text: str, link: str = "", dedupe_key: str | None = None) -> Notification | None:
    """Add a notification, unless one with the same dedupe key already exists."""
    if dedupe_key and db.session.scalar(
        select(Notification.id).where(Notification.user_id == user.id, Notification.dedupe_key == dedupe_key)
    ):
        return None
    notification = Notification(user=user, kind=kind, text=text, link=link, dedupe_key=dedupe_key)
    db.session.add(notification)
    return notification


def refresh_device_notifications(user: User, link_for) -> None:
    """Proactive notices based on device status (update available, battery wear).

    link_for(device) returns the URL of the device page; passed in to keep Flask out.
    """
    for device in user.devices:
        if not software_up_to_date(device):
            notify(user, "update", f"Software-update v{LATEST_SOFTWARE} beschikbaar voor je {device.name}.",
                   link_for(device), dedupe_key=f"update:{device.id}:{LATEST_SOFTWARE}")
        prediction = battery_prediction(device)
        if prediction.months_left <= 6:
            notify(user, "batterij",
                   f"Batterij van je {device.name}: {prediction.text[0].lower()}{prediction.text[1:]}",
                   link_for(device), dedupe_key=f"batterij:{device.id}")


# --------------------------------------------------------------------------- #
# Recommendations (US-17, only with consent for personalisation)
# --------------------------------------------------------------------------- #
def recommendations(user: User, limit: int = 2) -> list[tuple[Product, str]]:
    if not user.has_consent("personalisatie") or not user.devices:
        return []
    accessories = db.session.scalars(
        select(Product).where(Product.is_active.is_(True), Product.category == "accessoire", Product.stock > 0)
        .order_by(Product.featured.desc(), Product.id)
    ).all()
    device = user.devices[0]
    result = []
    for product in accessories:
        name = product.name.lower()
        if "oplader" in name and "pulse" in device.name.lower():
            result.append((product, f"Past op je {device.name}."))
        elif "sportband" in name:
            result.append((product, f"Omdat je een {device.name} gebruikt en sport."))
    for product in accessories:  # fill up with other accessories
        if len(result) >= limit:
            break
        if all(product is not p for p, _ in result):
            result.append((product, "Populair bij andere Time Square-gebruikers."))
    return result[:limit]


# --------------------------------------------------------------------------- #
# Support chatbot (US-15, US-16)
# --------------------------------------------------------------------------- #
@dataclass
class BotReply:
    text: str
    actions: list[tuple[str, str]] = field(default_factory=list)  # (label, action key)
    understood: bool = True


INTENTS = [
    ("batterij", ("batterij", "accu", "leeg", "opladen", "laden", "battery")),
    ("update", ("update", "software", "firmware", "versie")),
    ("garantie", ("garantie", "warranty")),
    ("status", ("status", "reparatie", "ticket", "verzoek", "rp-")),
    ("verbinding", ("verbinding", "bluetooth", "koppel", "sync", "synchron")),
    ("registreren", ("registr", "toevoegen", "qr", "serienummer")),
    ("bestelling", ("bestelling", "bestellen", "levering", "verzending", "winkel")),
    ("privacy", ("privacy", "gegevens", "data", "avg", "verwijder")),
    ("mens", ("mens", "medewerker", "bellen", "persoon", "contact")),
    ("groet", ("hoi", "hallo", "hey", "goedemorgen", "goedemiddag", "goedenavond")),
]


def detect_intent(question: str) -> str | None:
    text = question.lower()
    for intent, words in INTENTS:
        if any(word in text for word in words):
            return intent
    return None


def focus_device(user: User) -> Device | None:
    """The device that needs attention most (lowest Health Score)."""
    return min(user.devices, key=lambda d: health_score(d).score, default=None)


def bot_reply(user: User, question: str) -> BotReply:
    intent = detect_intent(question)
    device = focus_device(user)

    if intent == "batterij":
        if device is None:
            return BotReply("Registreer eerst je apparaat, dan kan ik de batterij voor je controleren.",
                            [("Apparaat toevoegen", "registreren")])
        prediction = battery_prediction(device)
        text = f"Ik zie dat je {device.name} op {device.battery_health}% batterijgezondheid zit. "
        if device.battery_health < BATTERY_REPLACE_AT + 10:
            text += "Dat verklaart waarom hij sneller leeg is. "
        text += prediction.text + " Wil je tips of een vervangingsafspraak?"
        return BotReply(text, [("Tips", "tips"), ("Afspraak", "afspraak"), ("Mens spreken", "mens")])
    if intent == "update":
        if device and not software_up_to_date(device):
            return BotReply(f"Je {device.name} draait v{device.software_version}. Versie v{LATEST_SOFTWARE} staat "
                            "klaar; je installeert hem via Apparaatdetails.", [("Naar mijn apparaat", "apparaat")])
        return BotReply("Al je apparaten hebben de nieuwste software. Top!")
    if intent == "garantie":
        if device is None:
            return BotReply("Registreer je apparaat, dan zie je meteen tot wanneer de garantie loopt.",
                            [("Apparaat toevoegen", "registreren")])
        state = "loopt nog" if device.under_warranty else "is verlopen"
        return BotReply(f"De garantie op je {device.name} {state} (t/m {device.warranty_until:%d-%m-%Y}). "
                        "Een defect meld je via Probleem melden.", [("Probleem melden", "afspraak")])
    if intent == "status":
        open_tickets = [t for t in user.tickets if t.is_open]
        if not open_tickets:
            return BotReply("Je hebt geen openstaande verzoeken.", [("Probleem melden", "afspraak")])
        ticket = open_tickets[0]
        return BotReply(f"Verzoek {ticket.number} voor je {ticket.device.name} staat op '{ticket.status}'.",
                        [("Bekijk status", "verzoeken")])
    if intent == "verbinding":
        return BotReply("Zet Bluetooth op je telefoon uit en weer aan, en herstart je horloge. Werkt het daarna "
                        "nog niet? Dan doe ik een diagnose via Probleem melden.",
                        [("Probleem melden", "afspraak"), ("Mens spreken", "mens")])
    if intent == "registreren":
        return BotReply("Je voegt een apparaat toe met de QR-code op de verpakking, via Bluetooth/NFC of met het "
                        "serienummer.", [("Apparaat toevoegen", "registreren")])
    if intent == "bestelling":
        return BotReply("Je bestellingen en hun status vind je onder Meer > Mijn bestellingen.",
                        [("Mijn bestellingen", "bestellingen")])
    if intent == "privacy":
        return BotReply("Jij bepaalt wat we gebruiken. In Privacy zet je toestemmingen aan of uit, exporteer je je "
                        "gegevens of verwijder je je account.", [("Privacy-instellingen", "privacy")])
    if intent == "mens":
        return BotReply("Ik verbind je graag door. Kies live chat of laat je terugbellen; de medewerker ziet ons "
                        "gesprek, dus je hoeft niets te herhalen.", [("Mens spreken", "mens")])
    if intent == "groet":
        return BotReply(f"Hoi {user.first_name}! Waarmee kan ik helpen? Vraag bijvoorbeeld naar je batterij, "
                        "een update, garantie of de status van een reparatie.")
    return BotReply("Dat weet ik niet zeker. Ik help je het best met vragen over batterij, updates, garantie, "
                    "reparaties en bestellingen. Of wil je een medewerker spreken?",
                    [("Mens spreken", "mens")], understood=False)


def open_ticket_counts() -> dict[str, int]:
    from sqlalchemy import func

    return dict(db.session.execute(
        select(SupportTicket.status, func.count(SupportTicket.id)).group_by(SupportTicket.status)
    ).all())
