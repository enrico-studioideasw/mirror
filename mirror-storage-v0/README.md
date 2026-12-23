# mirror-storage-v0

Primi tre servizi MIRROR concreti e distinti:

- `mirrord.py` è il catalogo: pubblica ID e descrittore della risorsa e dice a
  quale host e porta raggiungere il connettore;
- `storage_service.py` è il connettore della risorsa: descrive la capacità
  corrente e crea allocazioni file-backed realmente riservate.
- `vcpu_service.py` è il primo worker di calcolo: offre slot concorrenti ed
  esegue sorgenti Python tramite `chroot` come utente non privilegiato.

È un laboratorio locale, non un servizio pubblico. Il catalogo interroga il
connettore per non pubblicare disponibilità inventate, ma non alloca spazio e
non conosce il file restituito dall'allocazione.

`mirror_node.py` avvia da un solo `node.json` il catalogo e zero, una o due
risorse:

- `block`: risorsa pubblica unica; disco e RAM sono supporti interni del nodo.
- `vCPU`: slot di esecuzione Python con durata massima configurabile.

Se `MIRROR_PORTAL` è presente, il nodo invia all'URL un `POST` JSON all'avvio
e ogni `MIRROR_PORTAL_SECONDS`. Il messaggio contiene soltanto `node_id`, host
pubblico, porta e protocollo del catalogo. Un errore HTTP non ferma il nodo:
l'annuncio viene ritentato al giro successivo.

`web_shell.py` espone la prima interfaccia browser. La V0 comprende soltanto
`help` e `resources`; i risultati restano oggetti JSON, così la stessa
interfaccia potrà essere usata da una GUI o da un pianificatore automatico:

```sh
python3 web_shell.py --catalog-ca cert.pem --catalog-token TOKEN-CATALOGO \
  --node-config node.json --state shell.sqlite \
  --portal-db-config portal-db.json
```

`mirror_agent.py` è il primo nucleo portabile dell'agente locale. Genera un
`node_id` persistente e misura disco, RAM e vCPU usando soltanto Python
standard; `visibility` può essere `private` oppure `public`. Su Windows:

```bat
py mirror_agent.py --config windows-agent.json --dry-run
```

Senza `--dry-run` l'agente resta attivo e rinnova l'annuncio ogni
`MIRROR_PORTAL_SECONDS`; `--once` esegue un singolo annuncio. Il portale marca
come `stale` un nodo che non rinnova entro 90 secondi.

La V0 annuncia l'inventario ma non esporta ancora blocchi né esegue job su
Windows: questi richiedono gli adattatori specifici del sistema operativo.
Il primo adattatore disco Windows espone già allocazione, rilascio e accesso
BIOS mediante `write ID TESTO` e `read ID [BYTE]`; non è ancora un filesystem.
`run ID [ARGOMENTI]` usa uno slot vCPU locale, copia il contenuto scritto nel
blocco in un programma temporaneo e lo esegue con Python.

`portal_schema.sql` e `portal_db.py` introducono identità e moneta locale su
MariaDB. La valuta è `M`, memorizzata come milionesimi interi (`µM`); ogni
registrazione riceve una sola voce `trial_credit` da `1000 M`.

Per ciascuna risorsa `enabled` decide se esportarla ed `export_percent` fissa
il tetto percentuale sul totale fisico. L'offerta iniziale è comunque limitata
dallo spazio realmente disponibile; per RAM vale anche il limite del tmpfs.

Il catalogo mostra:

- identificativo e tipo della risorsa;
- protocollo dati e modalità di accesso;
- dimensione del blocco, persistenza, replica e garanzia di flush;
- capacità offerta, già allocata e disponibile;
- riserva amministrativa, tariffa e istante dell'osservazione.
- host, porta e protocollo del connettore autorevole.

`available_bytes` è il minimo fra quota ancora offerta e spazio libero reale
meno la riserva configurata. La V0 usa `posix_fallocate`: non promette spazio
che esiste soltanto come file sparso.

## Metodi

Il controllo è JSON-RPC 2.0 su TLS, un oggetto per riga. Il catalogo espone
`hello`, `auth`, `list`, `describe`; la risorsa espone `hello`, `auth`, `info`,
`quote`, `alloc`, `status`, `release`. `alloc` è idempotente; un retry
con la stessa chiave restituisce la stessa allocazione. `release` è esplicito
e distruttivo. SQLite conserva preventivi, allocazioni e stati.

Il worker vCPU espone `hello`, `auth`, `info`, `run`. In V0 un job occupa uno
slot, riceve un sorgente Python e una lista di argomenti, e restituisce exit
code, stdout, stderr e durata. Esempio:

```sh
python3 mirrorctl.py --port 7450 --ca cert.pem --token TOKEN-VCPU \
  run programma.py argomento --timeout 10
```

L'utente configurato deve poter attraversare tutti i componenti del percorso
fino a `job_root`; il worker imposta a `0755` soltanto la propria radice dei
job e non modifica i permessi delle directory amministrative superiori.

Il protocollo dati è NBD `fixed newstyle`. Un solo `nbdkit` serve la directory
delle allocazioni; ogni file è un export il cui nome coincide con
`<allocation-id>.img`. Il connettore restituisce host, porta, export name e URI.
La porta predefinita è quella assegnata a NBD, 10809.

## Prova locale

```sh
cp config.example.json config.json
openssl req -x509 -newkey rsa:2048 -nodes -days 1 \
  -keyout key.pem -out cert.pem -subj '/CN=127.0.0.1' \
  -addext 'subjectAltName=IP:127.0.0.1'
python3 storage_service.py --config config.json --database storage.sqlite \
  --certificate cert.pem --private-key key.pem
python3 mirrord.py --config catalog.json --certificate cert.pem \
  --private-key key.pem
```

Per avviare insieme catalogo, RAM e disco:

```sh
cp node.example.json node.json
python3 mirror_node.py --config node.json --state-root ./state \
  --certificate cert.pem --private-key key.pem
```

Da un altro terminale:

```sh
python3 mirrorctl.py --ca cert.pem --token TOKEN info
python3 mirrorctl.py --ca cert.pem --token TOKEN quote 1048576
python3 mirrorctl.py --ca cert.pem --token TOKEN alloc QUOTE_ID --key prova-1
python3 mirrorctl.py --ca cert.pem --token TOKEN status ALLOCATION_ID
python3 mirrorctl.py --ca cert.pem --token TOKEN release ALLOCATION_ID
```

Puntando la CLI alla porta 7443 e usando il token del catalogo, i comandi sono
`list` e `describe RESOURCE_ID`. Puntandola alla porta 7444 e usando il token
della risorsa, i comandi sono quelli di allocazione sopra elencati.

Test automatici:

```sh
python3 -m unittest -v test_storage.py
python3 -m unittest -v test_vcpu.py
python3 -m unittest -v test_portal.py
python3 -m unittest -v test_web_shell.py
python3 -m unittest -v test_agent.py
python3 integration_test.py
python3 node_integration_test.py
```

## Confini dichiarati

- un solo processo server e un solo nodo;
- nessuna scadenza automatica o rinnovo nella V0;
- nessuna replica e nessuna misura RTT ancora;
- NBD è limitato a loopback e non ha ancora TLS o autenticazione per export;
- il token è condiviso e adatto soltanto al laboratorio isolato.
- il `chroot` V0 non è una sandbox contro codice ostile: mancano ancora
  namespace, cgroup, seccomp e collegamento controllato dei volumi MIRROR;
- con `chroot_root: /` il prototipo prova il percorso operativo ma non nasconde
  il filesystem host. Per isolamento reale serve una root minimale dedicata.
