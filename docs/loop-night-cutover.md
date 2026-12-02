# Nattbygg og overgang fra Railway (forslag, ikke aktivert)

## Første frist beholdes

| Felt | Verdi |
| --- | --- |
| Godkjent kode som ble bygget | Loop v3.14.13, `b6b0f0b74099b9000b398c6f5dff173f714f8f96` |
| Siste bekreftede opplasting | 14. november 2026 kl. 18:56:32 norsk tid (17:56:32 UTC) |
| 80-dagersfrist | 2. februar 2027 kl. 18:56:32 norsk tid (første planlagte natt: 3. februar kl. 03.15) |
| Kilde | [Bygg #3, direkte jobblogg](https://github.com/wikenelabs-jarvis/LoopWorkspace/actions/runs/43622435273/job/132531435395) |

GitHub-loggen viser både faktisk utsjekket commit og vellykket opplasting. [Bygg #4](https://github.com/wikenelabs-jarvis/LoopWorkspace/actions/runs/46884006539) ble avbrutt før bygg og flytter ikke fristen. Ved byttet kontrolleres historikken på nytt. Hvis Railway har lastet opp noe nyere, må grunnlaget oppdateres før aktivering. Første fornyelse validerer den importerte referansen på nytt. Etterpå regnes 80 dager fra sist verifiserte opplastingssteg, ikke byggstart eller dato for byttet.

## Bestillinger etter godkjent bytte

- **Bygg kommende natt:** Dot binder svaret til vist versjon, full commit-ID og nærmeste godkjente vindu, 02.00 inkludert til 05.00 ekskludert i `Europe/Oslo`. Et engangstidsur sendes for kl. 03.15 i vinduet, også ved overgang til sommer-/vintertid. Hvis det allerede er natt og det er for sent å trygt starte det avtalte vinduet, avklar datoen med eieren. Dot skal ikke skyve en uteblitt kjøring til neste natt uten ny godkjenning.
- Bestilling (bare etter godkjenning): `Loop: bygg nå vX.Y.Z <SHA> night <lokal dato YYYY-MM-DD>`. GitHub sjekker dato og vindu ved mottak og på nytt umiddelbart før Fastlane starter, også etter kø. «Bygg nå» og nattbestilling deler førstegangsreservasjon for samme SHA.
- **80-dagersfornyelse:** Etter avtalt bytte blir fornyelsen aktuell ved 80-dagersfristen. Dot foreslås å legge bestillingen til kl. 03.15 i første mulige nattvindu fra 02.00 til før 05.00: `Loop: bygg nå vX.Y.Z <samme SHA> renew <run-ID med bekreftet opplasting> night <lokal dato YYYY-MM-DD>`. Både bestillingen og selve Fastlane-starten må være innenfor det daterte nattvinduet. Et nytt forsøk på en fornyelse krever også et nytt godkjent nattvindu, med `retry <run-ID> night <dato>`. Før første fornyelse er ID-en 43622435273, forutsatt at den fortsatt er siste bekreftede opplasting. Etter en bekreftet ny opplasting beregnes neste engangsfrist; en nyere opplasting eller uavklart kjøring sperrer gammel bestilling. Nytt forsøk etter bekreftet feil krever fortsatt ny godkjenning.
- Hvis opprettelsen av en sak gir uklart svar, se etter den eksisterende saken, reservasjonen og GitHub-kjøringen først. Ikke post en ny sak for å «prøve igjen». Meld opplasting først etter vellykket `Fastlane upload to TestFlight`, og legg ved direkte jobblogg. Ved ukjent status, sjekk kjøringen og TestFlight før du gjør noe mer. Ingen installasjon fra Dot.

Denne PR-en legger til GitHub-kontrollene og dokumenterer hvordan tidsurene skal settes opp. Den registrerer ingen tidsur eller bestillinger nå.

## Bytte uten overlapp, først etter godkjenning

1. Sjekk og noter siste bekreftede opplasting samt alle uavklarte bestillinger. Hold Dot-planleggingen av. Hvis siste opplasting ikke lenger er bygg #3, oppdater grunnlaget og få det gjennomgått.
2. Pausér Railway som byggbestiller, inkludert ventende nattbestillinger og 80-dagersfornyelse. Ikke slett historikk. Avklar eventuelle Home Assistant-utløsere. Bekreft at det ikke kommer flere gamle bestillinger. Drener eller avklar alle pågående, ventende og uavklarte GitHub-kjøringer.
3. Etter avtalt bytte: sett først `LOOP_CHAT_BUILDS_ENABLED=true` på hovedflyten. Da kan den gamle manuelle starten og søndagsplanen ikke bygge. Hold `LOOP_CHAT_CUTOVER_VERIFIED` av mens dette kontrolleres; uten den kan heller ikke chatbestillinger bygge. Kontroller aktiviteten igjen før du setter verifikasjonsflagget. Avklar også de eksisterende sertifikatflaggene; chatbygg er sperret mens automatisk sertifikatsletting er slått på. Aktiver Build Loop om nødvendig, uten å starte et bygg.
4. Først etter dette: slå på Dot-planleggingen. GitHub blokkerer eldre kølagte/aktive bygg før det reserverer en chatbestilling, kjører godkjente bestillinger én om gangen og tillater bare én reservasjon per bestilling. Den importerte fristen blokkeres også ved nye, uavklarte legacy-kjøringer.
5. Ved tilbakerulling: stopp først Dot-planleggingen og slå av `LOOP_CHAT_CUTOVER_VERIFIED`. Avklar alle ordinære GitHub-kjøringer og opplastinger. Slå deretter av chatmodus før du eventuelt gjenopptar Railway. Ingen parallell drift i noen retning.

Lokalt: `python3 -m unittest discover -s tests`. Testene bruker simulerte GitHub-svar; ingen deploy, bygg eller TestFlight-opplasting.

En avsluttet søndagskjøring flytter eller sperrer ikke fristen når GitHub bekrefter at selve `Build`-jobben ble hoppet over. Nyere opplasting eller uavklart kjøring sperrer fortsatt.
