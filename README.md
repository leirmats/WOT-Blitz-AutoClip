# WoT Blitz AutoClip

Første ordentlige Windows-build av den enkle arbeidsflyten:

1. Dra inn en video eller velg den via Utforsker.
2. Velg tankgjenkjenning:
   - **Automatisk** (standard): programmet leser tanknavnet fra garasjekarusellen rett før hver kamp (OCR med Tesseract), og lager én video per tank. Kamper der navnet ikke kan leses sikkert havner i «Ukjent tank», og bildene OCR-en så lagres i `_tankgjenkjenning` i lagringsmappen.
   - **Manuell**: velg én tank i søkelisten; alle kamper lagres som den tanken, med valgfritt filnavn.
3. Endre filnavn ved behov (kun manuell modus).
4. Velg lagringsmappe.
5. Trykk START REDIGERING.
6. Programmet finner WoT-kampsekvensene, beholder ca. 1 sekund før kampstart og ca. 10 sekunder etter siste kamp-HUD, og klipper med FFmpeg stream copy.

Programmet skal ikke analysere eller starte videobehandling før START REDIGERING.

Windows-builden pakker FFmpeg, Tesseract OCR og drag/drop-støtte inn i EXE-en. Favoritter og nylig brukte tanker vektes litt høyere når OCR er usikker.
