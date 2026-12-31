# DEGIRO Dashboard

Lokaal portefeuille-dashboard voor DEGIRO-exports. De applicatie blijft eigenaar van het inlezen en normaliseren van DEGIRO-data. Andere lokale projecten, waaronder Tail Lab, gebruiken uitsluitend het versieerbare portfolio-snapshotcontract.

## Privacy

Bestanden in `portfolio_dashboard/uploads/`, gegenereerde snapshots in `portfolio_dashboard/exports/` en lokale caches in `portfolio_dashboard/data/` worden niet door Git gevolgd. Alle CSV-bestanden worden uit voorzorg genegeerd. Bewaar nooit echte rekening-, transactie- of portefeuillegegevens als testfixture.

Controleer voor iedere publicatie met `git status --ignored` dat persoonlijke exports alleen als genegeerde bestanden voorkomen. Let op: `.gitignore` verwijdert niets uit bestaande Git-geschiedenis. Als financiële gegevens ooit zijn gecommit, moet ook de geschiedenis worden opgeschoond voordat de repository openbaar wordt.

## Starten

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./run_dashboard.sh
```

Open daarna:

- `http://127.0.0.1:5055`
- `http://127.0.0.1:5055/options`

Gebruik eventueel een andere poort met:

```bash
PORT=5056 ./run_dashboard.sh
```

Als je Anaconda actief hebt, kun je de app ook zonder activatie starten met de project-Python:

```bash
.venv/bin/python -m portfolio_dashboard.app
```

De app luistert standaard alleen op `127.0.0.1`. Stel voor een vaste sessiesleutel lokaal de omgevingsvariabele `FLASK_SECRET_KEY` in; commit die waarde nooit.

Na het uploaden van een DEGIRO Portfolio-CSV is de genormaliseerde snapshot beschikbaar via:

- `GET /api/portfolio` — JSON voor lokale integraties;
- `GET /export/portfolio.json` — downloadbaar JSON-bestand.

Bedragen en aantallen staan als decimale strings in JSON om afrondingsverlies te voorkomen. `schema_version` verandert wanneer het contract incompatibel wijzigt.

## Welke bestanden tellen mee op het Dashboard

- **Portfolio**: de export met de nieuwste datum in de bestandsnaam. Een oudere export later uploaden verandert het Dashboard dus niet.
- **Account en Transactions**: alle geüploade bestanden samen. Regels die in meerdere exports staan, tellen één keer mee.
- **Opties**: gekochte en geschreven opties tellen mee in de totale waarde en het rendement.

Het Dashboard waarschuwt als je rekeninghistorie niet compleet lijkt. Upload voor een kloppend rendement het rekeningoverzicht vanaf je eerste storting. Het tabblad Opties gebruikt nog steeds de laatst geüploade bestanden.

## Tests

```bash
python -m unittest discover -s tests
```

## XSP hedge tool

De optiesectie bestaat uit drie tabs:

- `Overzicht`: bestaande portefeuille- en hedge-overzichtspagina.
- `Heatmap`: beslisview voor de vraag welke put het beste werkt onder een crashscenario.
- `Option Chains`: invoer- en controleview voor echte XSP-putchains.

Standaardwaarden voor de scenario- en heatmap-flow staan centraal bovenin `portfolio_dashboard/options_scenarios.py`. Pas daar bijvoorbeeld `DEFAULT_PORTFOLIO_VALUE`, `DEFAULT_MONTHLY_BUDGET_PERCENT`, `DEFAULT_STRESS_IV_PERCENT` en `DEFAULT_CRASH_DAY` aan. De Flask-routes gebruiken dezelfde constants, zodat defaults niet op twee plekken uit elkaar kunnen lopen.

### Option Chains

De Option Chains-tab legt het koopmoment vast. Daarom staan hier ook `Portefeuille`, `Budget p/m` en `XSP stand`.

Deze waarden zijn nodig om een geplakte chain te verrijken:

- `XSP stand`: bepaalt moneyness, OTM-percentage, theoretische IV en delta.
- `Portefeuille`: bepaalt het dollarverlies bij bijvoorbeeld `-25%` of `-30%`.
- `Budget p/m`: bepaalt hoeveel contracten per put gekocht kunnen worden.
- `Bid` en `ask`: worden omgezet naar `mid = (bid + ask) / 2`.
- `Expiratie`: wordt omgezet naar actuele DTE.

De parser ondersteunt compacte regels zoals:

```text
XSP 525 21AUG26 0,36 0,27 0,35
```

En de gestapelde DEGIRO-selectie waarbij eerst contractseries en daarna `Laatst / Bied / Laat` waarden volgen.

De tab toont de geinterpreteerde input zodat handmatig gecontroleerd kan worden of de chain goed is gelezen. Ranking en kwaliteitsdetails staan bewust achter een diagnoseblok.

Ook Barchart volatility/greeks CSV-bestanden kunnen worden ingelezen. Daarbij worden alleen regels met `Type = Put` gebruikt; calls worden genegeerd. Omdat deze export geen bied/laat bevat, gebruikt het dashboard `Theor.` als modelprijs en neemt het `IV`, `Delta` en eventueel `DTE` direct uit de CSV over. Als de compacte Barchart-export geen `Exp Date` of `DTE` bevat, haalt het dashboard de expiratiedatum uit de bestandsnaam, bijvoorbeeld `exp-2026-08-21`. Je kunt meerdere Barchart CSV's tegelijk selecteren; de interface zet ze als losse `# filename:` blokken in de input en de parser voegt alle puts samen tot één chain. Grote CSV-invoer wordt server-side opgeslagen met een korte `chain_id`, zodat de Heatmap-tab geen enorme URL hoeft mee te dragen.

Als Barchart greeks meelevert, toont de diagnose `theta`, `vega` en `gamma` naast IV/delta. Die waarden zijn bedoeld om carry, IV-gevoeligheid en convexiteit te duiden. `Rho` wordt wel ingelezen, maar niet prominent getoond omdat rentegevoeligheid voor deze korte tail-hedges meestal ondergeschikt is.

### Heatmap

De Heatmap-tab gebruikt dezelfde chain en koopcontext, maar is bedoeld als beslisview.

De hoofdkaart is de scenario-resultaat map:

- Y-as: drawdown, standaard `-5%` tot en met `-40%`.
- X-as: DTE bij aankoop.
- Cel: beste put uit de ingeladen option chain voor die aankoop-DTE en drawdown, gewaardeerd na de ingestelde crashduur.

Belangrijk: de crashduur is een aparte aanname. Bij een contract met `60 DTE` en een crashduur van `21 dagen` waardeert de heatmap de optie alsof de crash na 21 dagen plaatsvindt, dus met ongeveer `39 DTE` resterend. Het contract zelf staat in de kolom van zijn DTE bij aankoop.

Per contract en scenario wordt berekend:

1. Scenario spot na drawdown.
2. Scenario IV via stress-IV en IV-stap.
3. Black-Scholes putwaarde bij resterende DTE na de ingestelde crashduur.
4. Hedgewaarde: scenario putwaarde x multiplier 100 x contracten.
5. Netto resultaat: hedgewaarde min betaalde premie.
6. Dekking: netto resultaat gedeeld door portefeuilleverlies.

### Scoredoel

`Scoredoel` bepaalt hoe de heatmap cellen kleurt en welke put per cel wint.

- `Compromis`: beloont nuttige dekking, maar straft extreme overdekking af. Dit is bedoeld als robuuste standaard.
- `Max payout`: beloont vooral de hoogste netto hedgewaarde. Dit is geschikt om te zien welke put de grootste dollarwinst oplevert.
- `Convexiteit`: beloont veel dekking per premie-dollar. Dit is geschikt om goedkope, sterk convex reagerende puts zichtbaar te maken.
- `Custom`: gebruikt eigen sliderwegingen voor dekking, netto payout, premie-efficientie, overhedge-straf en kwaliteitsstraf.

Delta-band en spreadkwaliteit zijn kwaliteitsstraffen, geen harde uitsluitingen. Een put buiten de delta-band of met brede spread kan dus nog steeds winnen als de payout/carry-verhouding sterk genoeg is. De waarschuwingen blijven zichtbaar in de diagnose.

### Aannames

De Heatmap toont de belangrijkste controls direct:

- portefeuille
- budget p/m
- XSP stand
- crashduur
- stress IV
- delta-band
- scoredoel

Minder vaak aangepaste modelaannames staan ingeklapt:

- IV stap
- rollmodus
- roll dagen
- roll DTE
- custom delta min/max

Rente en dividend worden als Black-Scholes aannames meegenomen vanuit de gedeelde request-state.
