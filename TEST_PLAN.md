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
- Sammenslåing: oversikten viser alle tanker og klipp; klikk fjerner/setter hake; «Ukjent tank» er uten hake.
- Sammenslåing: tank med 2+ valgte klipp gir én fil i `<mappe>\<tank>\`, i datorekkefølge, og klippene flyttes til `Brukt`.
- Sammenslåing: klipp uten hake og tanker med bare ett klipp blir liggende.
- Sammenslåing kjørt på nytt tar ikke med sammenslåtte videoer eller filer i `Brukt`.
