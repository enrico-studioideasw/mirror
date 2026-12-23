# MIRROR

## Un computer composto dalla rete

MIRROR è un ambiente operativo sperimentale nel quale disco, memoria, calcolo
e connettività non appartengono necessariamente alla macchina davanti
all'utente. I nodi della rete dichiarano ciò che possono offrire; il sistema
seleziona, combina e presenta queste risorse come parti di un solo computer.

L'obiettivo non è costruire un altro servizio cloud. È verificare se un
ambiente personale possa usare in modo trasparente risorse locali, domestiche
o remote, premiando chi contribuisce e continuando a funzionare quando i nodi
entrano ed escono dalla rete.

## Il modello

MIRROR parte da tre primitive:

- **blocco**: memoria indirizzabile con capacità, velocità, disponibilità,
  affidabilità e costo dichiarati; il supporto fisico può essere RAM, disco o
  altro;
- **vCPU**: uno slot di esecuzione con runtime e limiti espliciti;
- **servizio**: una capacità raggiungibile attraverso il catalogo della rete.

Il filesystem non è una necessità del nucleo. Un programma può vivere in un
blocco, essere identificato da un URL o da una capability ed essere eseguito da
una vCPU. Directory e file potranno essere aggiunti sopra questo modello come
interfaccia di compatibilità.

Ogni nodo esegue un piccolo demone, misura le risorse realmente disponibili e
le annuncia a un portale. Il portale gestisce identità, catalogo e credito;
il broker sceglie dove collocare dati e calcolo. Le risorse private dell'utente
possono avere precedenza e costo zero, quelle condivise possono avere una
tariffa in moneta locale `M`.

## Cosa funziona oggi

Il prototipo è operativo su Linux e Windows e comprende:

- demone portabile con identità persistente e heartbeat;
- catalogo delle risorse e connettori autorevoli;
- allocazione e rilascio di blocchi reali;
- blocchi sicuri composti da due repliche su nodi distinti;
- lettura, scrittura ed esecuzione Python;
- worker vCPU concorrenti con limiti di tempo;
- web-shell con autenticazione;
- account, ledger MariaDB e credito iniziale;
- tariffazione a tempo, espressa in milionesimi di `M`;
- nodi che diventano `stale` quando smettono di annunciare la propria presenza.

Il 19 dicembre 2026 MIRROR ha eseguito il primo programma distribuito
completando allocazione, trasferimento, esecuzione e rilascio. Nello stesso
giorno ha creato e distrutto correttamente il primo blocco replicato fra un
server Linux e un portatile Windows.

## Una prova distribuita riproducibile

Per verificare il calcolo è stato usato `perft`, un algoritmo scacchistico che
enumera tutte le posizioni legali fino a una profondità data. Il risultato è
noto in anticipo: un ramo perso o duplicato rende immediatamente errato il
totale.

La prova ha coinvolto quattro macchine eterogenee:

- cluster1: 2 slot MIRROR;
- cluster2: 1 slot MIRROR;
- cluster3: 6 slot MIRROR;
- portatile Windows: 4 slot MIRROR.

A profondità 6 il broker sperimentale ha distribuito 400 lavori dinamici e ha
ricomposto esattamente **119.060.324** posizioni in **203,54 secondi**. Nessun
ramo è stato perso o contato due volte. La velocità complessiva è stata circa
585.000 nodi al secondo, con un'accelerazione stimata di 7,4 volte rispetto al
processo singolo misurato.

La prova ha mostrato anche un risultato meno ovvio: aggiungere vCPU non basta.
Con lavori troppo grandi il nodo più lento determina il tempo totale; con
lavori troppo piccoli il costo di TLS, allocazione e avvio del runtime domina
il calcolo. La qualità del broker dipende quindi dalla capacità di scegliere
granularità e destinazione usando prestazioni osservate, non soltanto il numero
nominale di processori.

## Affidabilità e mobilità

Un portatile che lascia ordinatamente la rete può essere una buona risorsa. Il
demone può passare da `online` a `draining`, rifiutare nuove allocazioni e dare
al broker il tempo di migrare i blocchi prima dello spegnimento. Un nodo che
sparisce senza preavviso richiede invece repliche già disponibili.

`alloc_safe` restituisce un solo identificatore logico ma conserva copie su
domini distinti. Se una replica viene meno, il blocco diventa `degraded` e può
essere ricostruito. RAM e disco non cambiano la natura dell'oggetto: cambiano
le garanzie e il prezzo offerti.

## Economia locale

Chi usa una risorsa condivisa spende credito; chi offre risorse potrà riceverlo.
Il credito è oggi un numero interno, non acquistabile e non convertibile. Serve
per impedire che un client consumi indefinitamente il lavoro altrui e per dare
al broker un criterio economico oltre a velocità e affidabilità.

Quando il credito termina, la direzione scelta è `draining`, non cancellazione
immediata: il broker deve chiedere se ricaricare, migrare verso risorse private,
degradare una replica oppure rilasciare il blocco. Il provider sostiene soltanto
un breve margine tecnico determinato dall'intervallo di contabilizzazione.

## Cosa non promettiamo ancora

MIRROR è un laboratorio funzionante, non una piattaforma pronta per dati ostili
o produzione. Mancano ancora:

- isolamento forte dei programmi mediante namespace, cgroup e seccomp;
- federazione fra portali e trasferimento controllato dell'identità;
- relay generalizzato per nodi dietro NAT;
- migrazione automatica durante `draining`;
- fatturazione periodica e gestione completa del credito esaurito;
- broker adattivo capace di imparare granularità e collocazione migliori;
- protocolli e credenziali adatti a una rete non fidata.

Questi limiti sono dichiarati perché il risultato attuale sia interpretabile:
abbiamo dimostrato il ciclo operativo, non ancora la sicurezza industriale.

## Direzione

Il punto di accesso può essere una normale pagina web. La shell sperimentale
permette già di osservare e usare le risorse; in futuro lo stesso portale potrà
presentare un ambiente grafico, servizi HTTP e SFTP, database e agenti
intelligenti persistenti.

La macchina locale smette così di essere il confine del computer. Diventa un
nodo, eventualmente privilegiato perché vicino e gratuito, dentro una macchina
più grande costruita dalla rete.

MIRROR è ancora piccolo. Ma ha già allocato memoria su sistemi diversi,
eseguito programmi remoti, replicato dati e completato un calcolo verificabile
su quattro macchine. La domanda non è più se il modello possa funzionare.
La domanda è quanto possa diventare utile.
