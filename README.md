# WearCare by Time Square – demo-app

Werkend prototype van **WearCare**, de mobiele app uit de requirementsspecificatie, gebouwd met
vibe-coding. Klanten registreren hun horloge of wearable en zien op één plek garantie, batterij en
updates (met de unieke **Device Health Score / Lifecycle Coach**). Ze melden problemen met
automatische diagnose, volgen hun reparatie stap voor stap, praten met een assistent of een
medewerker, regelen hun privacy en bestellen accessoires in de winkel.

Gebouwd met Flask, SQLite/SQLAlchemy, Jinja2 en Tailwind CSS (CDN). De interface is mobile-first en
gedraagt zich als een app (tabbalk Home · Apparaten · Hulp · Winkel · Meer, installeerbaar op het
beginscherm). ERP, Bluetooth/NFC en de wearable zelf worden **gesimuleerd** met testdata.

## Installatie (Windows / PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Zet in `.env` een eigen `SECRET_KEY`. Een willekeurige sleutel maak je zo:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

Vul daarna de database met voorbeelddata (12 producten, testaccounts, 6 wearables en een lopende
reparatie) en start de app:

```powershell
python seed.py
python run.py
```

Open <http://127.0.0.1:5000>. Op macOS/Linux activeer je de omgeving met
`source .venv/bin/activate` en gebruik je `cp` in plaats van `Copy-Item`.

> `python seed.py` verwijdert de bestaande database en maakt hem opnieuw aan.
> Het script genereert ook alle placeholder-afbeeldingen in `app/static/img/`.

## Testaccounts (alleen lokaal)

| Rol      | E-mail              | Wachtwoord |
|----------|---------------------|------------|
| Beheerder| `admin@example.com` | `Admin123!`|
| Klant    | `klant@example.com` | `Klant123!`|

De testklant (Sanne) heeft na `python seed.py` twee geregistreerde wearables (Pulse S2 met
openstaande update, Pulse Active Tracker met versleten batterij), een lopende batterijreparatie
(RP-20401) en drie voorbeeldbestellingen. Vier wearables zijn nog niet geregistreerd, zodat je
registreren kunt demonstreren:

| Serienummer | Model | Bijzonderheid |
|---|---|---|
| `PS2-1004-5521` | Pulse S2 Smartwatch | Nieuw; ook vindbaar via Bluetooth/NFC |
| `PPT-2210-0087` | Pulse Pro Titanium | Ook vindbaar via Bluetooth/NFC; update beschikbaar |
| `SRG-3301-4410` | Stride Run GPS | 3 jaar oud: garantie verlopen, sensorfout |
| `PAT-5120-7781` | Pulse Active Tracker | 3 maanden oud |

De QR-codes van deze apparaten staan voor de beheerder op `/beheer/demo-qr` (scan ze met een
telefoon in Apparaat toevoegen > QR-code). De beheer- en servicepagina's staan onder `/beheer` en
zijn alleen bereikbaar voor gebruikers met de rol `admin`.

## Demoscenario (voor de video)

1. Log in als Sanne: het **dashboard** toont beide apparaten met Health Score, batterijwaarschuwing
   en "Update beschikbaar"; de bel toont proactieve meldingen.
2. **Apparaat toevoegen** via QR-code, Bluetooth/NFC (gesimuleerd) of serienummer, en bevestigen.
3. Open de Pulse S2: installeer de **update** en zie de Health Score stijgen.
4. Open de **Health Score** van de tracker: voorspelling, tips, impact en badge; vraag een
   **inruil** aan.
5. **Hulp > Probleem melden**: kies Batterij, zie de automatische diagnose, voeg een foto toe
   en verstuur. Of kies "Probleem opgelost" (selfservice, geen ticket).
6. **Assistent**: vraag "Mijn batterij is snel leeg", geef feedback en kies "Mens spreken"
   (terugbelverzoek met het chatgesprek als context).
7. **Privacy**: zet personalisatie uit en zie de aanbevelingen op het dashboard verdwijnen;
   bekijk of exporteer je gegevens.
8. Log in als beheerder: **Service** > RP-20401 op Afgerond zetten. Sanne krijgt een melding,
   de batterij is weer 100% en de badge Duurzame Wearable Expert komt dichterbij.
9. **Winkel**: accessoire bestellen met winkelmand en (gesimuleerde) betaling.

## Bereikbaar maken vanaf een ander netwerk (tijdelijk)

1. Zet in `.env` `FLASK_DEBUG=0`. De debugger mag nooit vanaf internet bereikbaar zijn.
2. Geef de beheerder een nieuw wachtwoord, want de testwachtwoorden hierboven zijn openbaar:
   ```powershell
   python set_password.py admin@example.com
   ```
   Met `--random` wordt er een gegenereerd en opgeslagen in `instance/admin-wachtwoord.txt`.
   Let op: `python seed.py` zet de testwachtwoorden weer terug.
3. Start de app (`python run.py`) en open in een tweede venster een tunnel:
   ```powershell
   ssh -R 80:127.0.0.1:5000 nokey@localhost.run
   ```
   Je krijgt een https-link (`https://….lhr.life`) die overal werkt zolang beide vensters
   openstaan. De link verandert bij elke herstart.

## Automatische tests

```powershell
python -m unittest -v
```

De tests draaien op een tijdelijke in-memory database (39 tests):

- `tests/test_wearcare.py`: registreren (QR, Bluetooth, serienummer, al geregistreerd), dashboard
  en meldingen, Health Score en voorspelling, update, inruil, probleem melden met diagnose en
  bijlagen, garantie vs. betaalde reparatie, selfservice, statusupdates door de service, chatbot,
  feedback en doorverbinden, toestemmingen, data-export, account verwijderen en
  toegangsrechten.
- `tests/test_shop.py`: winkel, winkelmand, account, afrekenen, bestellingen en beheer.

## Pagina's

| URL | Pagina |
|-----|--------|
| `/` | Dashboard (ingelogd) of homepage |
| `/apparaten/`, `/apparaten/toevoegen` | Mijn apparaten, registreren (QR, Bluetooth/NFC, serienummer) |
| `/apparaten/<id>`, `/apparaten/<id>/health` | Apparaatdetails, Device Health Score / Lifecycle Coach |
| `/hulp/` | Hulp: assistent, probleem melden, mijn verzoeken, mens spreken, FAQ |
| `/meldingen` | Meldingen |
| `/account/privacy`, `/account/gegevens` | Privacy-instellingen, gegevens bekijken/exporteren |
| `/beheer/service`, `/beheer/contact` | Servicebalie: tickets en contactverzoeken (alleen admin) |
| `/producten` | Productoverzicht (`?categorie=`, `?prijs=`, `?sort=`, `?q=`) |
| `/product/<id>` | Productdetail |
| `/winkelmand` | Winkelmand |
| `/afrekenen` | Checkout (inloggen vereist) |
| `/registreren`, `/inloggen` | Account aanmaken / inloggen |
| `/account/`, `/account/bestellingen` | Mijn account en bestellingen |
| `/beheer/producten`, `/beheer/bestellingen` | Beheer (alleen admin) |

## Hoe werkt het

- **Apparaten** zijn ERP-records (serienummer, model, aankoopdatum) met de status die de wearable
  zou doorgeven (batterij, sensoren, software). Registreren koppelt het apparaat aan de klant;
  een apparaat van iemand anders kan niet worden overgenomen.
- **Device Health Score**: batterij 50% (100% capaciteit = 100 punten, 50% = 0), sensoren 25%,
  software 25%. De voorspelling rekent met 1,5% slijtage per maand (sneller bij veel
  laadcycli). Alle getallen zijn indicatieve demoregels (`app/wearcare.py`).
- **Garantie**: 2 jaar na aankoop; een melding binnen de garantie wordt een garantieticket,
  daarna een (betaalde) reparatie. Bijlagen: max. 5 bestanden van 10 MB (foto, video, log).
- **Assistent**: een regelgebaseerde chatbot die vragen herkent (batterij, update, garantie,
  status, ...) en antwoordt met de gegevens van het apparaat dat er het slechtst aan toe is.
  In productie wordt dit een AI-model; doorverbinden met een mens kan altijd.
- **Privacy**: alle toestemmingen staan standaard uit; aanbevelingen verschijnen alleen met
  toestemming voor personalisatie. Account verwijderen anonimiseert de klant (bestellingen blijven
  7 jaar bewaard zonder naam).

- **Winkelmand** staat in de (ondertekende) sessiecookie, dus werkt ook zonder account en
  blijft bewaard na inloggen. Bij elk bezoek wordt de mand gecontroleerd tegen de actuele
  voorraad.
- **Verzendkosten**: gratis vanaf € 50 subtotaal, anders € 4,95 (instelbaar in `app/config.py`).
- **Bestellen**: de voorraad wordt in één databasetransactie verlaagd met een voorwaardelijke
  update (`WHERE voorraad >= aantal`), zodat het laatste exemplaar nooit twee keer verkocht wordt.
  De betaling is gesimuleerd.
- **Product verwijderen**: komt een product voor in bestellingen, dan wordt het verborgen in
  plaats van verwijderd, zodat de bestelgeschiedenis compleet blijft.
- **Beveiliging**: wachtwoorden gehasht (werkzeug), CSRF-bescherming op alle formulieren,
  `SECRET_KEY` uit `.env`, redirects na inloggen alleen naar eigen pagina's.

## Mappenstructuur

```
app/
  __init__.py      app factory, foutpagina's, service worker-route
  config.py        configuratie uit .env
  extensions.py    db, login manager, CSRF
  models.py        User, Product, Order, Device, SupportTicket, Notification, Consent, ...
  routes.py        blueprints van de winkel, account en beheer
  care_routes.py   WearCare: dashboard, apparaten, hulp, privacy en servicebalie
  wearcare.py      regels: Health Score, voorspelling, diagnose, inruil, meldingen, chatbot
  cart.py          winkelmand (sessie), verzendkosten, bestelling plaatsen
  forms.py         formulieren met Nederlandse validatiemeldingen
  utils.py         euro- en datumnotatie, template-helpers
  placeholders.py  genereert SVG-productfoto's en app-iconen
  templates/       Jinja2-templates (base, partials, shop, errors, ...)
  static/          css, afbeeldingen, manifest.json, sw.js
tests/             automatische tests (unittest)
seed.py            voorbeelddata
run.py             startpunt
```

Bedragen worden in de database als hele centen opgeslagen (geen afrondingsfouten) en in
de interface getoond als `€ 1.234,95`.

## Voortgang user stories

WearCare (nummering volgens de wireframes in `ontwerp.md` van de requirementsspecificatie):

- [x] US-01..03 Apparaat registreren via QR-code, Bluetooth/NFC (gesimuleerd) of serienummer
- [x] US-04 Dashboard met garantie, batterij en software
- [x] US-05 Proactieve meldingen (update, batterij, statuswijzigingen)
- [x] US-10, US-17 Winkel met aanbevelingen, winkelmand en afrekenen
- [x] US-12, US-13 Probleem melden met automatische diagnose en bijlagen
- [x] US-14 Status van reparatie/inruil volgen, berichten toevoegen
- [x] US-15, US-16 Assistent (chatbot), feedback en doorverbinden met live chat of terugbellen
- [x] US-24 Privacy: toestemmingen, gegevens bekijken/exporteren, account verwijderen
- [x] US-29..31 Device Health Score, voorspelling en tips, inruil/refurbish, impact en badge

Webshop (eerste MVP):

- [x] 1. Homepage met hero, uitgelichte producten en categorieën
- [x] 2. Productoverzicht met filter (categorie, prijs), sortering en zoeken
- [x] 3. Productdetailpagina met voorraadstatus
- [x] 4. Winkelmand met subtotaal, verzendkosten en totaal
- [x] 5. Account aanmaken en inloggen
- [x] 6. Bestelling afronden (gesimuleerde betaling, ordernummer, voorraad verlaagd)
- [x] 7. Mijn bestellingen met status
- [x] 8. Productbeheer (admin)
- [x] 9. Bestellingbeheer met statuswijziging (admin)

## Niet in dit prototype

Uit de scope van de specificatie zitten deze onderdelen nog niet in de demo: kennisbibliotheek
met handleidingen per apparaat, community en uitdagingen, winkel- en servicepuntzoeker,
evenementen, koppelingen met Apple Health / Health Connect / Strava, 2FA, meertaligheid,
zakelijke klanten (apparatenpark) en echte koppelingen met ERP, CRM en BI.
