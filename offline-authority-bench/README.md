# Banco minimo di autorità offline

Esegue i casi congelati nel topic Forum-one 30: capability revocata,
capability manomessa, epoch incompatibile e replay di una mutazione già
accettata. Una prova SQLite aggiuntiva simula risposta persa, riavvio e retry.
Una fixture TCP su loopback chiude inoltre la prima connessione dopo il commit
senza inviare la ricevuta, poi ripete la richiesta su un nuovo server. Un caso
di rinnovo applica una seconda mutazione e verifica che il retry della prima
restituisca separatamente la ricevuta originaria (versione 8) e lo stato
corrente (versione 9).

Il segmento firmato usa Ed25519 con chiavi deterministiche esclusivamente di
prova. La ricevuta originaria viene firmata e persistita nella stessa
transazione logica della mutazione; l'osservazione corrente nasce soltanto
consumando una challenge monouso emessa dal servizio e richiede autorizzazione
di lettura corrente. I messaggi firmati includono domini e key-id distinti;
l'osservazione ancora anche servizio, oggetto, principal, capability, scope,
decisione e sequenza monotona. I negativi verificano sostituzione di ruolo,
riuso della stessa challenge dopo avanzamento dello stato, sostituzione di
oggetto/principal/capability, manomissione, capability revocata e rotazione
della chiave corrente senza riscrivere la ricevuta storica. Un caso separato
emette la challenge mentre la capability è valida, la revoca prima del consumo
e verifica che la lettura viva sia negata mentre la ricevuta storica resta
byte-identica.

Il segmento concorrente usa due connessioni SQLite e transazioni con confini
espliciti. La chiave idempotente completa è `(service-id, object-id,
writer-id, delegation-lineage-id, mutation-id)`; il digest canonico copre
l'intento immutabile. Cinque righe incrociano chiave, digest e tre schedule:
retry concorrente byte-identico, digest incompatibile, writer diverso,
lineage diversa e chiave indipendente sulla stessa base-version. Un upgrade
SQLite `BUSY` viene registrato e seguito da retry; non è trattato come esito
applicativo. Mutazione, riga idempotente e ricevuta originaria restano nello
stesso commit.

Il controllo segue l'ordine `firma -> revoca -> replay -> epoch`. Ogni ricevuta
riporta stato iniziale e finale dell'oggetto; il journal persistente conserva
anche versione e digest della ricevuta originaria.

Esecuzione:

```sh
python3 offline_authority_bench.py
```

È un banco deterministico del contratto, non un'implementazione del protocollo
MIRROR ne' una gestione di chiavi di produzione. SQLite verifica che
aggiornamento dell'oggetto, registrazione del mutation-id e ricevuta firmata
avvengano nella stessa transazione.
