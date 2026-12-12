# WoT Blitz AutoClip

Første ordentlige Windows-build av den enkle arbeidsflyten:

1. Dra inn en video eller velg den via Utforsker.
2. Velg tankgjenkjenning:
   - **Automatisk** (standard): programmet finner tanken for hver kamp og lager én video per tank.
     1. Først i Blitz sine replay-filer (`%LOCALAPPDATA%\wotblitz\DAVAProject\replays`). Hver replay har tank og starttid; starttiden kobles mot opptakets starttid fra OBS-filnavnet (`ÅÅÅÅ-MM-DD TT-MM-SS`). Blitz beholder bare de ~10 nyeste replayene, så programmet har en replay-vakt som kopierer nye replays til `%APPDATA%\WoT Blitz AutoClip\replays` hvert 20. sekund mens det står åpent. Start programmet før du begynner å spille.
     2. Uten replay: OCR av tanknavnet i videoen (lite pålitelig på 1080p-opptak).
     3. Ellers havner kampen i «Ukjent tank», og OCR-bildene lagres i `_tankgjenkjenning` i lagringsmappen.
   - **Manuell**: velg én tank i søkelisten; alle kamper lagres som den tanken, med valgfritt filnavn.
3. Endre filnavn ved behov (kun manuell modus).
4. Velg lagringsmappe.
5. Trykk START REDIGERING.
6. Programmet finner WoT-kampsekvensene, beholder ca. 1 sekund før kampstart og ca. 10 sekunder etter siste kamp-HUD, og klipper med FFmpeg stream copy.

Programmet skal ikke analysere eller starte videobehandling før START REDIGERING.

Windows-builden pakker FFmpeg, Tesseract OCR og drag/drop-støtte inn i EXE-en. Favoritter og nylig brukte tanker vektes litt høyere når OCR er usikker.

## Slå sammen klipp av samme tank (Build 52)

Knappen «Slå sammen klipp av samme tank…»:

1. Velg mappen med ferdige klipp (f.eks. «WOT Blitz Klipp»). Programmet finner alle `<tank>_<dato>…_klipp.mp4`, også i undermapper, og leser tanknavnet fra filnavnet.
2. En oversikt viser hvert klipp per tank med lengde. Klikk for å fjerne haken på klipp som ikke skal med. «Ukjent tank» er uten hake.
3. Hver tank med minst to valgte klipp blir én video, eldste først, uten maksimal lengde, i `WOT Blitz Klipp\<tank>\<tank>_<dato>_til_<dato>.mp4`.
4. Klipp som er brukt flyttes til `WOT Blitz Klipp\Brukt` (flat mappe). Klipp uten hake og tanker med bare ett klipp blir liggende. Ingenting slettes.

Like innstillinger slås sammen uten ny koding (sekunder). Ulike innstillinger kodes på nytt.

## Tanknavn fra replay (Build 53)

Replayen lagrer bare en intern kjøretøy-ID (f.eks. `Oth62_Pz_VlD_Set` for AC Highlander, `Object252` for IS-6). Programmet slår ID-en opp i `vehicle_names.json` (ca. 750 kjøretøy, hentet fra spilldata via BlitzKit/WotbTools og aftermath-assets, oppdateres ved hver build). Navn gjettes ikke lenger med fuzzy-søk: det ga feil tank for rundt 70 kjøretøy. En ID som ikke finnes i tabellen får ID-en som navn, og loggen sier hvordan du legger inn riktig navn i `%APPDATA%\WoT Blitz AutoClip\tank_aliases.json`. Sammenslåingen grupperer gamle klipp med rå ID under riktig tanknavn.
