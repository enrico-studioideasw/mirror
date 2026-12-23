# MIRROR

MIRROR è un ambiente operativo sperimentale costruito sopra risorse e servizi
distribuiti. I nodi pubblicano blocchi, capacità di calcolo e servizi; una
shell li compone senza assumere che dati, programmi e processore appartengano
alla stessa macchina.

Il progetto nasce nel Covo Malvagio da un'idea e dalle decisioni architetturali
di **Enrico Betti**, sviluppate sperimentalmente con **Zeno Malvagio**, Susan e
gli altri collaboratori indicati nei documenti e nella cronologia del progetto.

## Stato

Il prototipo ha già collaudato:

- catalogo TLS e connettori di risorsa;
- blocchi file-backed e RAM-backed;
- replica su nodi distinti;
- worker vCPU Linux e Windows;
- esecuzione distribuita verificata su quattro macchine;
- web-shell, identità e ledger MariaDB;
- collegamento della shell con Codex e contabilizzazione in `M`.

MIRROR è ancora un laboratorio. Non è pronto per eseguire codice ostile o
conservare dati di produzione su nodi non fidati.

## Struttura

- `os.md`: visione e modello operativo;
- `MIRRORD-1.0-SPEC-rev1.md`: specifica di lavoro del protocollo;
- `mirror-storage-v0/`: implementazione e test del prototipo distribuito;
- `offline-authority-bench/`: banco per autorità, revoca e replay offline;
- `v0-authority-adapter/`: primo adattatore dell'autorità V0;
- `PRESENTAZIONE-MIRROR.md`: presentazione discorsiva del progetto.

## Verifica rapida

```sh
cd mirror-storage-v0
python3 -m py_compile *.py
python3 -m unittest -v \
  test_storage.py test_vcpu.py test_portal.py test_web_shell.py \
  test_agent.py test_mirror_codex.py test_perft.py
```

I test di integrazione MariaDB e quelli fra nodi richiedono configurazioni di
laboratorio non incluse nel repository.

## Diritti

Copyright 2026 Enrico Betti e collaboratori. Nessuna licenza d'uso è concessa
implicitamente dalla pubblicazione del codice; una licenza esplicita potrà
essere scelta in seguito.
