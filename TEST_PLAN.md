# Testplan

- Programmet åpner uten å analysere noe.
- Drag/drop registrerer bare videofilen.
- Utforsker fungerer som alternativ.
- Tankvalg låser ikke UI og starter ingen analyse.
- Filnavn og standardmappe oppdateres.
- START REDIGERING starter arbeid i bakgrunnstråd.
- Kampdetektor testes mot kjent 2-kamp-opptak.
- FFmpeg lager MP4 med video og lyd.
- Automatisk modus: opptak med 3+ kamper og minst 2 ulike tanker gir én MP4 per tank.
- To kamper med samme tank slås sammen til én fil (concat-listen må ha én linje per klipp).
- Kamp uten lesbart tanknavn havner i «Ukjent tank» og gir diagnosebilder i `_tankgjenkjenning`.
- Manuell modus oppfører seg som før: én tank, valgfritt filnavn.
- Sammenslåing: mappe med 2+ videoer av samme tank fra ulike dager gir én fil i «Samlet per tank», i datorekkefølge.
- Sammenslåing: tank med bare én video og «Ukjent tank» hoppes over med melding i loggen.
- Sammenslåing kjørt to ganger tar ikke med de samlede filene som kilder.
