# mirrord 1.0 — Specifica di lavoro

16 dicembre 2026 · revisione 1 · Covo Malvagio · Enrico e Susan

Complemento a `MIRROR-SPEC.md` (8 dicembre). Destinatari: Zeno Malvagio e sviluppatori. Le decisioni architetturali concordate sono vincolanti per il prototipo; nomi dei metodi, schemi e scelte di sicurezza qui proposti sono una base da verificare prima di congelare il protocollo. Nessuna implementazione è stata ancora collaudata.

## 1. Obiettivo

Rendere disponibili risorse di macchine esistenti, gratuitamente o a pagamento, senza sostituire Linux o Windows. La macchina pubblica soltanto ciò che il suo amministratore decide di offrire. Il consumatore acquisisce risorse secondo caratteristiche, disponibilità e costo; non deve conoscere la tecnologia fisica sottostante.

Sviluppare in parallelo `mirrord` e `libmirror`, mantenendo pubblica e indipendente la specifica del protocollo. Linux è il primo ambiente di collaudo; Windows e dispositivi embedded sono obiettivi successivi. Non occorre il frontend 3D per collaudare questo livello.

## 2. Architettura concordata

```text
 Applicazione / libmirror
    |        |                 |
    |        | RPC controllo   | protocollo nativo
    |        v                 |
    |    Connettore ---------- Risorsa
    |        ^                 ^
    v        |                 |
 mirrord ----+                 |
 catalogo                      |
```

- **mirrord**: servizio su una porta configurabile X; pubblica il catalogo autorizzato delle risorse e i riferimenti ai connettori. Non interpreta SQL, non trasporta i blocchi e non esegue il lavoro delle applicazioni.
- **Connettore**: canale amministrativo della risorsa, con endpoint identificabile. Espone caratteristiche, stato, listino, disponibilità, allocazione, credenziali, revoca e misurazione. Può essere un servizio indipendente, anche su un altro nodo.
- **Risorsa**: canale operativo, con endpoint e protocollo propri. Autenticazione, apertura, comunicazione e chiusura seguono il protocollo nativo. Il client può utilizzare librerie già esistenti.
- **libmirror**: comodità per lo sviluppatore: discovery, selezione, acquisizione, credenziali, stato, consumi e adattatori locali. Non obbligatoria per interoperare.

Un nodo può offrire MySQL, HTTP, SSH, disco, RAM, ambienti di elaborazione (vCPU + RAM locale), inferenza IA o altri servizi. Un nuovo connettore non richiede modifiche al demone. Un servizio può implementare direttamente il contratto amministrativo senza un demone separato.

## 3. Trasporto di controllo (proposta V1)

TCP stream con TLS, porta configurabile (nessuna porta pubblica assegnata oggi). JSON-RPC 2.0, un oggetto JSON UTF-8 per riga LF; newline interne codificate come escape JSON. Richieste con ID, risposte con stesso ID, errori strutturati. Nessun payload operativo binario sul canale di controllo. V1: richieste sequenziali per connessione, niente batch o notifiche RPC. Limite messaggio proposto 1 MiB, timeout configurabili; rifiutare input non valido e chiudere connessioni abusive. Negoziare versione prima delle operazioni.

TLS con verifica del certificato e del nome del server; nessun fallback in chiaro. Autenticazione iniziale con credenziale locale o token revocabile, trasmesso soltanto su TLS. Il sistema federato di identità e keyring sarà integrato successivamente. Le autorizzazioni devono essere verificate anche dal connettore, non soltanto dal catalogo.

## 4. Catalogo del demone

Metodi proposti:

| Metodo | Risultato |
|---|---|
| `hello` | Versioni supportate, identificativo stabile nodo |
| `auth` | Sessione di controllo e permessi |
| `list` | Risorse visibili all'identità, paginazione |
| `describe` | Descrittore di una risorsa |

Il catalogo nasce da configurazione esplicita dell'amministratore. Non pubblicare automaticamente filesystem, account o porte locali. ID risorsa stabile e univoco nel namespace del nodo; non coincide con la porta. Endpoint e stato possono cambiare. Distinguere risorsa offerta da singola allocazione. La lista può contenere dati in cache con timestamp; il connettore è autoritativo per disponibilità e prezzo al momento dell'acquisizione.

Esempio illustrativo di descrittore:

```json
{
  "resource_id": "cluster1/ram-replicata",
  "type": "block",
  "connector": {"host":"cluster1.civolle.it","port":7444,"protocol":"mirror-control/1"},
  "data_protocol": "nbd",
  "visibility": "authorized",
  "properties": {"block_bytes":4096,"available_blocks":262144,"volatile":true,"replicas":2},
  "tariff": {"id":"t1","currency":"M","charges":[]},
  "observed_at": "2026-12-16T12:00:00Z"
}
```

Porte, quantità e timestamp sono esempi, non configurazioni reali. Estensioni per tipo di risorsa; campi sconosciuti ignorabili salvo requisiti esplicitamente obbligatori.

## 5. Contratto amministrativo dei connettori

Stesso trasporto di controllo, indipendente dal protocollo dati.

| Metodo proposto | Funzione |
|---|---|
| `info` | Capacità, proprietà, vincoli e listino corrente |
| `quote` | Preventivo, validità, unità e limiti |
| `alloc` | Acquisizione esplicita alle condizioni accettate |
| `status` | Stato di una specifica allocazione |
| `usage` | Consumi e importi maturati |
| `renew` | Rinnovo esplicito, se supportato |
| `revoke` | Revoca accesso senza implicare cancellazione |
| `release` | Rilascio esplicito secondo condizioni concordate |

`alloc` riceve ID risorsa, quantità, preventivo accettato, budget massimo, durata e chiave di idempotenza. Il connettore deve verificare atomicamente capacità e autorizzazioni, evitando doppie allocazioni e doppie fatturazioni in caso di retry. Risponde con ID allocazione, endpoint operativo, protocollo, credenziali limitate alla risorsa, scadenza, condizioni e prezzo accettato. Se la risposta si perde, ripetere con la stessa chiave oppure interrogare lo stato. Conservare metadati e contabilità anche dopo riavvio del demone.

Stati minimi proposti: pending, active, failed, revoked, expired, released. Distinguere indisponibilità temporanea da perdita definitiva. Disconnessione TCP non equivale a rilascio; chiusura della sessione operativa non equivale a cancellazione dei dati. Dichiarare retention, rinnovo e conseguenze della scadenza prima dell'acquisizione. Nessuna cancellazione implicita tramite rimozione di un cubo o riferimento personale. Rilascio distruttivo solo con autorizzazione esplicita e condizioni note.

## 6. Risorse a servizio (seriali)

SQL e HTTP sono i primi esempi; SSH e IA sono ulteriori adattatori. Non tradurre SQL in JSON. Il connettore MySQL predispone database e account con privilegi minimi e restituisce host, porta, database, utente e password specifici. L'applicazione si autentica direttamente tramite il client MySQL e TLS. Non distribuire credenziali amministrative. Le quote effettivamente garantite devono corrispondere alle capacità del backend; non promettere un limite di spazio MySQL se non è applicabile.

HTTP può restituire URL e token limitato; SSH può predisporre un ambiente isolato e credenziali temporanee. Non offrire shell host a utenti non fidati. Ollama può essere pubblicato tramite adattatore del servizio esistente, oppure un motore nativo può usare libmirror per acquisire risorse. Non è richiesta inferenza distribuita nella V1.

## 7. Risorse a blocchi

Astrazione comune per RAM, disco e storage distribuito. Blocchi indirizzabili di dimensione dichiarata; proposta iniziale 4096 byte, operazioni cumulative. Capacità espressa in numero di blocchi; offset e quantità validati contro l'allocazione. Nessuna distinzione obbligatoria RAM/disco nel contratto operativo: conta il profilo della risorsa.

Proprietà da pubblicare: capacità, dimensione blocco, accesso RO/RW, latenza lettura/scrittura, throughput, persistenza e condizioni di perdita, disponibilità, durabilità, numero di repliche e domini di guasto, consistenza, garanzie di flush, costo. Separare valori dichiarati da misure osservate, con unità e timestamp. Non inventare probabilità di affidabilità.

Esempio: due server con 300 GB RAM e UPS indipendenti possono offrire fino a 300 GB lordi replicati (meno overhead), con due copie sincrone se effettivamente implementate. Restano volatili in caso di perdita di entrambi i nodi. La replicazione può essere offerta dal fornitore o costruita successivamente dal broker.

**Riutilizzare NBD** come primo protocollo dati a blocchi, con autenticazione e trasporto protetto compatibili con client/server scelti. Il connettore crea e gestisce un export isolato per allocazione, file-backed oppure RAM-backed con limiti reali. Lettura, scrittura, flush e disconnessione secondo NBD; non inventare un secondo protocollo a blocchi prima di dimostrarne la necessità. Definire cosa garantisce un flush per ogni backend. Un export RW ha un solo writer salvo supporto esplicito alla condivisione concorrente.

## 7.1. Ambiente di elaborazione (decisione concordata)

La capacità di calcolo è una risorsa fondamentale. L'unità allocabile è un ambiente di elaborazione composto da vCPU e RAM locale direttamente indirizzabile, assegnate insieme: o entrambe vengono riservate, oppure l'allocazione fallisce senza lasciare risorse impegnate. La RAM a blocchi remota resta una risorsa separata, come disco, SQL e altri servizi.

Il descrittore pubblica numero di vCPU, RAM disponibile e garantita, architettura e caratteristiche CPU, condivisione o esclusività, disponibilità garantita oppure opportunistica, prestazioni misurate se disponibili, eventuali acceleratori, endpoint e tariffa esplicita. Il connettore può inizialmente utilizzare container o KVM; non è obbligatorio supportare entrambi. La V1 offre un ambiente remoto utilizzabile con strumenti esistenti (es. SSH), con limiti effettivi di CPU e memoria. Nessuna shell privilegiata dell'host.

Esempio di richiesta concettuale: 2 vCPU e 4 GiB di RAM locale, per una durata e un budget concordati. Il connettore restituisce un'unica allocazione e le credenziali operative. Contabilizzazione per ambiente o per componenti secondo il listino; rilascio congiunto. Il formato preciso resta da definire con l'implementatore.

### Evoluzione futura, non requisito V1

Esecuzione remota di programmi, poi trasferimento esplicito di dati e avvio di funzioni mediante libmirror, analogamente al modello host/acceleratore. In prospettiva, `mirror_fork()` potrebbe acquisire un ambiente su un altro cluster, trasferire lo stato necessario e avviare il figlio. Non equivale a un fork POSIX già disponibile: stato della CPU, memoria, descrittori, connessioni e compatibilità fra host richiedono ricerca. CRIU è una possibile tecnologia da valutare, non una scelta vincolante. Nessun linguaggio distribuito o migrazione trasparente richiesto oggi.

## 8. Compatibilità Linux

Un adattatore `mirror-attach` (nome proposto) acquisisce una risorsa e la collega al kernel mediante NBD, ad esempio `/dev/nbd0`. Alias `/dev/dskXX` o `/dev/ramXX` opzionali. Formattazione e mount sono operazioni esplicite, mai automatiche su dati esistenti. Distacco dopo unmount/flush; per swap eseguire swapoff prima del distacco.

La RAM remota non è direttamente indirizzabile dalla CPU: `malloc()` usa memoria virtuale tramite glibc e kernel (`brk`, `mmap`). Un dispositivo remoto può contribuire indirettamente tramite swap, con prestazioni e rischi di indisponibilità. Prima prova su filesystem temporaneo; swap soltanto su nodo di test isolato, con limiti e procedura di recupero. Non usare il nodo di produzione come prima prova. In futuro valutare `userfaultfd` per paging esplicito delle applicazioni native, senza imporre modifiche al kernel oggi.

## 9. Economia

Mirror (M) come unità di conto interna, non criptovaluta. Rapporto proposto: 1000 M = 1 EUR. Prezzi espressi in unità intere o frazioni razionali esplicite, mai float monetari; specificare arrotondamento e periodo di fatturazione. Il rapporto e i listini sono da confermare, non prezzi commerciali reali.

Ogni offerta dichiara prezzo di allocazione, mantenimento (es. M/blocco/giorno), accesso (es. M/operazione o M/byte), elaborazione (core/ora, token input/output ecc.), durata minima e condizioni di rinnovo. Anche zero è un prezzo esplicito. Token di modelli diversi possono avere listini diversi. Preventivo con versione, scadenza e condizioni bloccate per il periodo accettato. Registrare consumi con unità, timestamp, ID allocazione e tariffa applicata. Limite di spesa verificato lato fornitore; niente rinnovi o sovrapprezzi impliciti. Definire comportamento al limite prima di allocare, senza cancellare dati silenziosamente.

V1: servizi propri gratuiti e contabilità simulata; niente trasferimenti monetari, rivendita reale di token o integrazione PayPal/Aircash. In futuro verificare condizioni contrattuali dei fornitori IA e requisiti normativi prima di vendere crediti o servizi.

## 10. Libreria e broker

libmirror espone almeno connect/auth, list/describe, quote/alloc, status/usage, revoke/release e restituisce un descrittore operativo utilizzabile da client nativi. Nessuna necessità di usare libmirror per parlare il protocollo. Prima CLI di esempio per collaudare ogni chiamata. Linguaggio e organizzazione del codice da scegliere con chi implementa, documentando la scelta.

Broker inizialmente manuale: operatore confronta offerte per costo, latenza, banda, affidabilità, persistenza e fiducia. Registrare scelta ed esito. Poi modalità assistita e infine delega autonoma con budget. Non sviluppare scheduler distribuito, linguaggio di rete o migrazione universale in questa fase. libmirror deve poter acquisire anche un ambiente vCPU + RAM come singola risorsa.

## 11. Sicurezza e guasti

Separare account di servizio e privilegi amministrativi. Credenziali uniche per allocazione, revocabili, non nei log né in chiaro nei file di configurazione. Limitare porte e accessi; TLS anche sul canale dati ove supportato, altrimenti tunnel protetto. Connettori non fidati non devono ottenere privilegi root indiscriminati. Quote, limiti richieste e isolamento per utente. Non esporre servizi pubblicamente prima di collaudare autenticazione, revoca e isolamento. Il fornitore può leggere dati e memoria se non esistono protezioni specifiche: non confondere TLS con fiducia nel nodo. Replicazione non sostituisce backup.

Gestire timeout, riavvio, risposta persa, allocazione parziale e guasto del backend. Non confermare allocazione finché la risorsa non è pronta; ripulire o riconciliare stati parziali. Nessun retry cieco di operazioni non idempotenti. Log amministrativo senza segreti.

## 12. Primo ciclo operativo da affidare a Z.M.

**Priorità concordata: prima il sistema funzionante, poi il consolidamento della sicurezza.** Laboratorio isolato, risorse esplicitamente autorizzate, autenticazione essenziale e protezione dei dati e dei privilegi fin dall'inizio. Nessuna esposizione pubblica durante il prototipo. Evitare dashboard, badge, ruoli complessi, portali e infrastrutture di controllo non indispensabili alla prova. I requisiti di sicurezza avanzata e resilienza sono obiettivi progressivi, non prerequisiti per iniziare a collaudare le primitive in ambiente isolato. Non rinviare invece le protezioni minime necessarie a evitare danni ai nodi e ai dati reali.


1. Repository separato dal codice aziendale; conservare specifica, decisioni e test.
2. Implementare mirrord con catalogo statico, TLS, autenticazione e CLI/libmirror minimale.
3. Implementare contratto connettore e backend a blocchi file-backed, poi RAM-backed, riusando NBD. Verificare compatibilità concreta con i pacchetti Linux disponibili.
4. Pubblicare gratuitamente una piccola allocazione su Cluster1 e acquisirla da Cluster3 (o VM di test). Montare filesystem di prova, scrivere, leggere, confrontare checksum, smontare e riconnettere.
5. Aggiungere connettore MySQL: acquisizione, connessione nativa, query, isolamento e revoca. Non modificare server o database produttivi senza autorizzazione.
6. Aggiungere un connettore di elaborazione: acquisire vCPU e RAM locale insieme, eseguire un programma remoto, misurare e rilasciare; verificare che una richiesta non soddisfacibile non lasci allocazioni parziali.
7. Collaudare listino simulato, budget, retry, riavvio, esaurimento capacità, credenziali errate, isolamento fra due utenti, scadenza e rilascio esplicito. Testare perdita del nodo e documentare il comportamento, senza promettere failover non implementato.
8. Consegnare sorgenti, istruzioni installazione/rimozione, esempi configurazione, test ripetibili e risultati reali. Segnalare le divergenze dalla specifica prima di consolidarle.

Criterio di successo: una normale applicazione Linux usa una risorsa acquisita via MIRROR senza modifiche, e un client SQL usa il proprio protocollo nativo. Un ambiente vCPU + RAM viene acquisito e utilizzato realmente su un altro nodo. Il demone non trasporta i dati. Nessun mercato, frontend 3D o broker autonomo necessario per questa dimostrazione.

## 13. Decisioni ancora aperte

Porta definitiva, linguaggio, packaging, discovery fra domini, identità federata, formato definitivo dei descrittori e delle tariffe, granularità temporale dei costi, policy di retention, sicurezza su nodi non fidati, replica e migrazione, integrazione con portafoglio. Le scelte proposte in questo documento sono reversibili fino al congelamento del protocollo. Aggiornare `MIRROR-SPEC.md` con un riferimento a questa specifica quando verrà inserita nella cartella del progetto.
