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

## Slå sammen videoer av samme tank på tvers av dager (Build 52)

Knappen «Slå sammen ferdige videoer av samme tank…» leser en mappe med ferdige tankvideoer (`<tank>_<dato>…_klipp.mp4`, både felles mappe og undermapper) og lager én video per tank i undermappen `Samlet per tank`, eldste kamp først. Originalene slettes ikke. Like innstillinger gir sammenslåing uten ny koding (sekunder); ulike innstillinger (f.eks. ulik videokoder mellom kjøringer) kodes på nytt. «Ukjent tank» slås ikke sammen.
