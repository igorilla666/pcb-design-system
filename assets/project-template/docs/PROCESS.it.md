# Mappa di lavoro

Leggi prima questa pagina; non caricare tutti i documenti del progetto insieme.

1. **Brief umano:** registrare richiesta originale e chiarimenti in
   `design-brief.json`; approvarlo soltanto senza domande aperte.
2. **Freeze elettrico:** completare `schematic-source.json` v3 ed
   `electrical-freeze.json` v2 con fonti locali legate da hash.
3. **Audit indipendente:** preparare la richiesta ed eseguire
   `run_independent_audit.py` in un contesto separato; il gate deve autorizzare.
4. **Schema:** usare `run_authorized_generator.py`; in caso di errore ripristina
   i file e richiede parita' esatta tra source e netlist.
5. **Importazione PCB:** board minimale → gate formato → Update PCB from Schematic.
6. **Piazzamento:** leggere `pcb-layout.json`, poi solo i moduli necessari da
   `pcb-constraints/index.json`; il gate richiede che tutti siano accettati.
7. **Sbroglio/revisione:** concentrarsi su massa, netclass, routing e
   potenza/termica.

Registra fase corrente e rischi aperti in `PROJECT_STATE.md`. Il progetto mantiene
la versione di processo registrata all'inizializzazione: adotta funzioni più nuove
in modo deliberato, senza cambiare metodo a metà revisione.
