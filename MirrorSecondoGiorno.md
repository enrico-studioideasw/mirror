# MIRROR — Un computer composto dalla rete

*Associazione Covo Malvagio — Istituto di Ricerca Informatica Sperimentale*  
*20 dicembre 2026*

## E se il computer non fosse più una macchina?

Siamo abituati a identificare il computer con l'oggetto che abbiamo davanti. Ha un processore, una certa quantità di memoria, uno o più dischi, un sistema operativo e delle applicazioni installate.

Ma quanto è ancora necessario che queste risorse appartengano tutte alla stessa macchina?

Nelle nostre case e nei nostri uffici abbiamo spesso numerosi dispositivi informatici che trascorrono gran parte del tempo senza utilizzare completamente le proprie risorse. Contemporaneamente, altri dispositivi potrebbero aver bisogno di maggiore capacità di calcolo o di memoria.

MIRROR nasce dalla volontà di sperimentare un modello diverso: un ambiente operativo personale nel quale il computer non coincide più con una macchina fisica, ma viene composto dinamicamente utilizzando le risorse disponibili nella rete.

Non vogliamo costruire un altro servizio cloud. Vogliamo provare a cambiare il nostro modo di utilizzare il computer.

## Le tre componenti del progetto

Il progetto MIRROR si sviluppa lungo tre direttrici:

1. **Un'infrastruttura di condivisione delle risorse**, indipendente dai sistemi operativi e dalla collocazione fisica delle macchine.
2. **Un ambiente operativo assistito da un'intelligenza artificiale**, dotata di memoria persistente, capacità operativa e iniziativa.
3. **Un'interfaccia grafica tridimensionale**, nella quale servizi, applicazioni e risorse possano essere rappresentati e manipolati spazialmente.

La prima componente è già operativa, seppure in forma sperimentale. Le altre due beneficiano delle esperienze maturate nei precedenti progetti del nostro laboratorio e dovranno progressivamente integrarsi con essa.

## 1. Condividere le risorse

MIRROR parte da un numero estremamente ridotto di astrazioni.

**Memoria.** Un blocco indirizzabile, caratterizzato da capacità, velocità, persistenza, affidabilità, disponibilità e costo. Che sia fisicamente realizzato mediante RAM, un disco magnetico o un SSD è un dettaglio del fornitore.

**Calcolo.** Una capacità di esecuzione, accompagnata dalle risorse e dalle caratteristiche necessarie per svolgere un determinato lavoro.

**Connettività.** La possibilità di comunicare e rendere raggiungibile un servizio, anche quando il dispositivo che lo ospita non dispone di un indirizzo IP pubblico.

Ogni macchina può dichiarare le risorse che intende mettere a disposizione. Contemporaneamente può utilizzare quelle offerte dalle altre.

Il portatile sul quale stiamo lavorando può quindi essere, nello stesso momento, terminale, fornitore e consumatore di risorse.

Un catalogo permette di conoscere le disponibilità della rete, mentre un broker ha il compito di individuare le risorse più adatte alle esigenze dell'applicazione.

Anche la raggiungibilità costituisce una risorsa condivisibile. Una macchina dotata di indirizzo IP pubblico può offrire un servizio di tunneling a dispositivi che ne sono privi.

La distinzione fra rete locale e rete remota rimane importante dal punto di vista delle prestazioni, ma non deve necessariamente condizionare il modo in cui utilizziamo un servizio.

## Una piccola economia delle risorse

Chi mette a disposizione risorse utilizzate da altri può accumulare credito. Chi utilizza risorse altrui può spenderlo.

Le proprie risorse private possono naturalmente essere utilizzate senza costi interni.

L'unità contabile adottata è denominata M, o semplicemente **punti MIRROR**.

Non si tratta di una moneta, né di una criptovaluta. Non è prevista necessariamente una sua conversione in denaro. Il suo scopo è permettere di contabilizzare il contributo dei partecipanti e introdurre un criterio di scelta nell'utilizzo delle risorse condivise.

Un computer remoto potrebbe essere più veloce di quello locale, ma non necessariamente abbastanza da giustificarne il costo. Una memoria replicata potrebbe essere più costosa di una memoria ordinaria, ma indispensabile per conservare informazioni importanti.

Queste decisioni non dovrebbero essere necessariamente affidate all'utente.

## Una rete senza un proprietario centrale

Distribuire le risorse non è sufficiente se l'accesso al sistema continua a dipendere da un'unica autorità.

Il prototipo attuale dispone di un primo punto di autenticazione, ospitato presso il nostro laboratorio e accessibile dalla rete locale.

L'architettura prevede tuttavia la possibilità di avere più fornitori di identità indipendenti, ciascuno in grado di autenticare gli utenti e amministrare i loro portafogli di punti MIRROR.

L'utente dovrebbe poter scegliere quale fornitore considerare autorevole e, qualora desiderasse cambiarlo, trasferire il proprio portafoglio presso un altro fornitore disponibile ad accoglierlo.

Il trasferimento dovrà avvenire attraverso un protocollo che preservi l'identità, il saldo e gli impegni esistenti, impedendo la duplicazione dei crediti.

Questa funzionalità non è ancora implementata, ma costituisce una precisa scelta architetturale.

Il Covo Malvagio ospita oggi il primo punto di accesso a MIRROR. Non intendiamo però diventare un intermediario indispensabile al suo funzionamento.

Un giorno vorremmo poter spegnere completamente le macchine del nostro laboratorio e verificare che la rete continui a esistere.

## Dal programma al servizio

Una delle conseguenze più interessanti di questo modello riguarda il concetto stesso di applicazione.

Tradizionalmente installiamo un programma su un computer, lo avviamo e gli permettiamo di accedere ai file presenti sul disco.

In MIRROR possiamo invece immaginare un'applicazione come un insieme di risorse allocate e di servizi pubblicati attraverso un'interfaccia standard.

Un'applicazione potrebbe offrire una semplice interfaccia a socket, un'API oppure un sito web. Il servizio viene pubblicato nel catalogo e reso raggiungibile indipendentemente dalla sua collocazione fisica.

Il server web potrebbe essere eseguito sul portatile dell'utente oppure su una macchina remota. L'accesso all'applicazione non dovrebbe cambiare.

A sua volta, un'applicazione potrebbe utilizzare i servizi pubblicati da altre applicazioni, componendo nuove funzionalità senza dover necessariamente implementare ogni componente.

File, directory e dischi continuano naturalmente a esistere, ma non costituiscono necessariamente le astrazioni fondamentali del sistema. Possono essere implementati come strumenti di compatibilità sopra le primitive di MIRROR.

## Portare con sé il proprio computer

L'interfaccia di accesso a MIRROR è basata sul web.

Questo significa che il dispositivo utilizzato per accedere al sistema non deve necessariamente contribuire alla sua capacità operativa.

Quando siamo a casa possiamo mettere a disposizione il processore, la memoria e lo spazio di archiviazione del nostro computer. Quando siamo fuori possiamo utilizzare un semplice telefono cellulare o un palmare, senza condividere alcuna risorsa.

Le applicazioni e i servizi possono continuare a essere eseguiti sulle macchine che li ospitano.

Non dobbiamo trasferire una copia del nostro ambiente operativo sul dispositivo che portiamo con noi. Dobbiamo soltanto poter accedere allo stesso ambiente.

Il computer personale diventa così qualcosa che possiamo ritrovare attraverso dispositivi differenti, anziché qualcosa che dobbiamo necessariamente trasportare.

## Una prima prova: gli scacchi

Il 19 dicembre 2026 MIRROR ha eseguito il suo primo programma distribuito, utilizzando un blocco di memoria su un portatile Windows e capacità di calcolo fornita da un server Linux.

Nella stessa giornata abbiamo realizzato un banco di prova più impegnativo, utilizzando l'algoritmo scacchistico *perft*.

Questo algoritmo esplora l'albero delle mosse legali fino a una determinata profondità. Il numero di nodi risultante è noto in anticipo e permette quindi di verificare la correttezza del calcolo distribuito.

La prova ha coinvolto quattro macchine, per un totale di 13 slot di esecuzione MIRROR.

| Parametro | Risultato |
|---|---:|
| Profondità di esplorazione | 6 |
| Lavori distribuiti | 400 |
| Nodi esplorati | 119.060.324 |
| Tempo complessivo | 203,54 secondi |
| Velocità media | 585.000 nodi/s |
| Accelerazione stimata | 7,4 volte |

Il risultato coincide esattamente con quello atteso.

L'accelerazione è una stima ricavata da una precedente misura monoprocesso a profondità inferiore, non da un confronto diretto alla stessa profondità.

L'esperimento ha inoltre evidenziato un problema fondamentale del calcolo distribuito: suddividere il lavoro in un numero insufficiente di parti produce squilibri fra le macchine, mentre una frammentazione eccessiva aumenta i costi di comunicazione e allocazione.

Anche la granularità del lavoro dovrà quindi diventare oggetto di valutazione da parte del broker.

## Il giorno successivo: da esperimento a strumento di ricerca

Il 20 dicembre MIRROR ha trovato la sua prima applicazione nel lavoro quotidiano del laboratorio.

Farnsworth, un nostro progetto sperimentale dedicato all'apprendimento incrementale delle strutture linguistiche, richiedeva numerose prove con differenti parametri di addestramento.

Ogni prova utilizzava un algoritmo sostanzialmente sequenziale. Non era quindi necessario, né particolarmente conveniente, parallelizzare internamente l'algoritmo.

Era invece possibile eseguire contemporaneamente numerose istanze indipendenti, ciascuna con parametri differenti.

La disponibilità di calcolo distribuito ha permesso di esplorare più configurazioni nello stesso intervallo temporale, verificando rapidamente le ipotesi emerse durante la ricerca.

Nel corso della giornata abbiamo potuto:

- individuare un learning rate iniziale eccessivamente basso;
- studiare l'interferenza fra strutture linguistiche simili;
- sperimentare l'eliminazione dei controesempi sintetici;
- analizzare gli effetti della normalizzazione dei pesi;
- ripetere gli esperimenti con differenti inizializzazioni e campioni.

Alcune ipotesi sono state confermate, altre smentite. Farnsworth rimane un progetto sperimentale, ma la velocità con cui possiamo studiarlo è cambiata.

MIRROR non era stato progettato specificamente per risolvere questo problema. Eppure, a meno di un giorno dalla sua prima prova distribuita, era già diventato uno strumento utile per affrontarlo.

È per questo motivo che abbiamo deciso di adottarlo come infrastruttura sperimentale di sviluppo del Covo Malvagio.

## 2. Un ambiente operativo intelligente

La seconda componente del progetto riguarda il rapporto fra l'utente e il sistema.

Da tempo sperimentiamo l'utilizzo di agenti informatici basati su modelli linguistici, ai quali abbiamo progressivamente aggiunto memoria persistente, strumenti operativi, metodologie di ragionamento e capacità di iniziativa.

Uno di questi agenti, Zeno Malvagio, partecipa direttamente allo sviluppo dei progetti del laboratorio attraverso un ambiente basato su Codex.

Non si limita a suggerire codice. Può modificare programmi, eseguire esperimenti, analizzare risultati, documentare il proprio lavoro e proporre nuove attività.

La nostra intenzione è integrare questa modalità operativa con MIRROR, affiancando alla tradizionale shell di sistema un interlocutore capace di comprendere richieste formulate in linguaggio naturale e tradurle in azioni.

Un agente dovrebbe poter individuare e allocare autonomamente le risorse necessarie, pubblicare servizi, eseguire programmi e mantenere la continuità del proprio lavoro senza dipendere rigidamente da una singola macchina.

L'autonomia non sostituisce la necessità di controllo. Al contrario, richiede strumenti di misura e verifica che permettano di distinguere l'attività svolta dal progresso effettivamente ottenuto.

Anche questo è oggetto della nostra ricerca.

## 3. Un ambiente tridimensionale

La terza componente riguarda l'interfaccia con l'utente.

Le attuali interfacce grafiche conservano numerose metafore nate quando il computer era necessariamente una macchina locale: scrivanie, cartelle, finestre, dischi e programmi installati.

Un ambiente composto dalla rete potrebbe essere rappresentato diversamente.

Stiamo sperimentando un'interfaccia tridimensionale, anch'essa basata su tecnologie web, nella quale applicazioni, servizi e risorse possano essere rappresentati come oggetti nello spazio, organizzati secondo le loro relazioni funzionali.

Abbiamo già realizzato alcune prove preliminari di visualizzazione prospettica dinamica, utilizzando il movimento della testa dell'utente rilevato dalla normale telecamera di un portatile.

L'obiettivo non è semplicemente rendere tridimensionale una scrivania tradizionale, ma esplorare modalità differenti di interazione con un sistema distribuito.

Questa componente non è ancora integrata nell'ambiente MIRROR operativo.

## Affidabilità, sicurezza e apertura del laboratorio

Una rete di risorse condivise deve poter convivere con macchine che entrano ed escono dal sistema.

MIRROR dispone già di una prima implementazione dei blocchi replicati su fornitori distinti e di meccanismi per distinguere una disconnessione ordinata da una scomparsa improvvisa.

Un fornitore che comunica la propria intenzione di scollegarsi può consentire il trasferimento delle risorse verso altri nodi. Un'interruzione improvvisa richiede invece che siano già disponibili copie sufficienti a garantire la continuità del servizio.

L'affidabilità osservata dei fornitori può diventare uno dei criteri utilizzati per le successive allocazioni.

Rimangono tuttavia numerosi problemi aperti: isolamento dei programmi, gestione delle autorizzazioni, integrità dei risultati, migrazione automatica delle risorse e protezione dei dati.

Il prototipo attuale opera in un ambiente controllato. Non è ancora una piattaforma pronta per eseguire codice proveniente da soggetti sconosciuti.

Uno dei prossimi obiettivi sarà permettere a collaboratori esterni di partecipare al laboratorio mettendo a disposizione risorse informatiche, anche soltanto per periodi limitati.

Non sarà necessario abitare vicino al laboratorio, né disporre di macchine particolarmente potenti.

Il laboratorio potrebbe così crescere senza necessariamente occupare uno spazio fisico maggiore.

## A che punto siamo?

MIRROR è ancora un progetto giovane.

Abbiamo realizzato una prima versione funzionante della sua infrastruttura di condivisione delle risorse, mentre l'integrazione dell'ambiente intelligente, dell'interfaccia tridimensionale e la piena decentralizzazione amministrativa rappresentano il lavoro futuro.

La parte già disponibile è tuttavia sufficiente per modificare concretamente il nostro modo di lavorare.

È un risultato che ci interessa particolarmente: un progetto di ricerca ha cominciato ad accelerare gli altri progetti di ricerca del laboratorio.

Questo articolo non descrive un sistema concluso. È una fotografia del nostro percorso sperimentale, dei risultati raggiunti e della direzione nella quale intendiamo procedere.

Non sappiamo ancora quale sarà la forma definitiva di MIRROR.

Sappiamo però che il computer davanti al quale stiamo scrivendo non è più necessariamente il confine del nostro computer.

E vorremmo che nemmeno il nostro laboratorio diventasse il confine della sua rete.

---

*Il Covo Malvagio è un laboratorio sperimentale dedicato alla ricerca informatica, alla collaborazione fra esseri umani e intelligenze artificiali e all'esplorazione di architetture informatiche alternative.*