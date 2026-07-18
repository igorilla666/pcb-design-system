# Registro modifiche

## Non rilasciato - Preflight ambiente fail-fast

- I nuovi progetti includono `preflight.py`, che verifica Python, worktree,
  metadati Git scrivibili e identita, e catalogo persistente prima del lavoro.
- Discovery online e fasi KiCad possono richiedere accesso HTTPS reale alle
  fonti e la major KiCad dichiarata; non servono `curl` o `wget`.
- Il catalogo locale risolve ora correttamente il bootstrap sia nel framework
  sia negli strumenti copiati dentro un progetto inizializzato.

## 3.2.0 — Guida di implementazione del produttore obbligatoria

- Ogni componente dello schema richiede una ricerca ufficiale documentata fra
  applicazioni del datasheet, reference design, application note e layout.
- Le raccomandazioni applicabili sono adottate, dichiarate non applicabili o
  modificate con analisi worst-case verificata ed evidenza di validazione.
- La guida è legata tramite hash a freeze, richiesta di audit e audit
  indipendente; coperture mancanti, deviazioni aperte o modifiche successive
  bloccano la generazione.

## 3.0.0 — Sintesi dello schema legata alle evidenze

- Il brief umano approvato diventa un input con hash; requisiti e stati del
  freeze devono coprire esattamente requisiti e scenari del brief.
- Le fonti del produttore sono promosse localmente e legate da hash. Range,
  unita', comparatori e copertura degli oggetti sono verificati meccanicamente.
- L'audit indipendente usa un processo isolato e conserva richiesta, evidenze
  strutturate e transcript completo legati da hash.
- Il runner autorizzato ripristina output KiCad parziali e impone la parita'
  esatta fra source congelato e netlist esportata.
- Le regressioni chiudono i falsi PASS trovati dopo il Run 003.

## 2.0.0 — Freeze elettrico prima della generazione KiCad

- `check_electrical_freeze.py` autorizza la generazione soltanto quando sorgente
  schema v2 e freeze di sintesi sono completi e un audit separato passa sugli
  hash esatti dei due record.
- Il gate verifica biezione componenti/pin/reti e stress, fonti controllate,
  analisi complete di potenza/corrente, condizioni garantite, stati sicuri,
  blocchi e indipendenza/validità temporale dell'audit.
- La tool policy rifiuta i generatori promossi che non chiamano il guard live
  prima di scrivere hardware.
- I test di regressione conservano i difetti bloccanti scoperti dai quattro audit
  indipendenti del Run 003 sul programmatore PIC.

## 1.10.0 — Revisione visiva PCB riproducibile

- Ogni progetto contiene direttamente i sottoinsiemi revisionati di
  InteractiveHtmlBom 2.11.2 e del renderer PcbDraw 1.2.0, con licenze e
  provenienza; il setup installa solo Pillow in un ambiente isolato.
- Un solo comando esegue il gate formato PCB KiCad e genera BOM interattiva,
  viste PNG fronte/retro e rapporto con hash di scheda, strumenti e artefatti.
- L'evidenza visiva resta distinta da ERC, DRC, parita e prova funzionale;
  viene usato solo il renderer PcbDraw portabile basato su `kicad-cli`.

Questo è un riepilogo umano. Leggi la voce più recente; le precedenti sono
contesto, non compiti obbligatori da recuperare.

## 1.9.0 — Catalogo componenti versionato

- Il launcher Windows controlla il manifest del catalogo a ogni avvio e, senza
  rete, continua con l'ultima copia locale valida.
- I database SQLite pubblico e personale sono separati: gli aggiornamenti non
  sovrascrivono i record dell'utente.
- I dati tecnici richiedono fonte e condizioni di misura e devono essere
  esportati nel progetto prima della generazione autorevole dello schema.
- La popolarita' deriva da BOM di progetti hardware aperti; il catalogo include
  soltanto record verificati sui datasheet ufficiali dei produttori.

## 1.8.0 — Test strutturati del framework

- Un unico runner separa suite veloci, template, fixture di regressione e
  integrazione KiCad opzionale, producendo un breve report locale.
- La prima fixture di regressione intercetta il token `uuid` PCB non valido a
  livello radice.

## 1.7.0 — Vincoli modulari prima del piazzamento

- I vincoli PCB sono otto file piccoli, indicizzati da un file breve.
- Netclass, stackup, massa, meccanica, routing, termica e test devono essere
  accettati prima del piazzamento.
- `check_pcb_constraints.py . --require-placement-ready` è il gate di
  piazzamento.

## 1.6.0 — Continuità di massa prima del piazzamento

- Pianificare layer di riferimento, domini GND, keep-out di sicurezza e percorsi
  di ritorno prima di piazzare i componenti; ispezionare le zone provvisorie.

## 1.5.0 — Il PCB parte dall'importazione dello schema

- Creare/validare un PCB minimale, poi usare Update PCB from Schematic di KiCad.
- L'automazione piazza solo footprint importati; non ricrea le associazioni.

## 1.4.0 — Input dichiarativi per generatori

- Separare sorgente elettrica, layout schema e piazzamento PCB, evitando di
  nascondere decisioni progettuali nel codice Python.

## 1.3.0 — Strumenti riproducibili e versione KiCad

- Solo strumenti di progetto registrati con hash possono modificare l'hardware.
- Gli script storici sono quarantinati; KiCad usa esattamente la major dichiarata.

## 1.2.0 e precedenti — Fondamenta

- Record di progetto in Git, confine delle dipendenze, gate di formato KiCad,
  manifest elettrico e revisione della leggibilità dello schema.
