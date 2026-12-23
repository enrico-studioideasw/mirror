# WEB_OS V0 — adattatore di autorità locale

Piccolo scenario visibile per consumare il contratto del banco offline su un
solo nodo autorevole. Usa SQLite locale; stato dell'oggetto, chiave idempotente
composita e ricevuta Ed25519 vengono salvati nella stessa transazione. La
chiave privata della demo viene creata accanto al database con permessi `0600`.

La pagina distingue:

- `Applicata`: prima mutazione e ricevuta persistente;
- `Già applicata`: stesso ID e stesso intento, ricevuta byte-identica;
- `Rifiutata: intento diverso`: stesso ID con contenuto diverso;
- `Rifiutata: versione superata`: nuova mutazione su una base vecchia.

La casella “Simula risposta persa” chiude la connessione HTTP dopo il commit.
La pagina conserva nella singola scheda ID, base e contenuto dell'intento ancora
senza esito, anche dopo un ricaricamento. Reinviandolo, l'agente vede il replay
senza seconda mutazione. Soltanto un esito autoritativo (`accepted`, `replay` o
uno dei due rifiuti motivati) chiude l'intento e fa generare alla pagina un
nuovo ID. Errori HTTP, risposte non interpretabili ed esiti sconosciuti lasciano
invece intatto l'intento per un retry sicuro. Una scheda aperta da zero ha uno
slot separato e non può sovrascrivere quello della prima. Una scheda duplicata
o aperta con un `opener` può invece ricevere una copia iniziale dello slot;
dopo la creazione, le copie evolvono separatamente. Il comportamento va quindi
provato dichiarando browser e metodo di apertura.
La ricevuta tecnica è disponibile in un riquadro espandibile, ma l'esito
principale resta espresso in linguaggio operativo.

Writer e lineage sono fissi (`admin-agent`, `local-v0`): i casi con writer o
lineage differenti restano coperti soltanto dal banco e non sono dichiarati
esercitati dalla V0. Il processo HTTP può ricevere richieste concorrenti, ma
questa non è una dimostrazione multi-nodo; l'atomicità deriva dalla transazione
SQLite e dal vincolo univoco sulla chiave.

Verifica:

```sh
python3 server.py --self-test
```

Banco manuale minimo, con browser e versione annotati. Prima di aprire altre
schede, nella sorgente selezionare “Simula risposta persa” e inviare: il server
applica la mutazione, mentre la scheda conserva mutation ID e base version
pendenti. Annotare questi valori e la nuova versione autorevole.

1. Aprire l'URL da zero: non deve importare il pendente della sorgente.
2. Duplicare la sorgente. Se il browser copia `sessionStorage`, il duplicato
   deve mostrare la stessa mutation ID e base version. Reinviare prima dalla
   sorgente: l'esito deve essere `replay` e deve cancellare soltanto il suo
   slot. Il duplicato deve conservare il pendente; reinviandolo deve ottenere
   a sua volta `replay`, senza incremento ulteriore della versione.
3. Ripetere con `window.open` o link, dichiarando presenza dell'`opener` e
   l'esito atteso per quel browser prima dell'apertura. Con `noopener` lo slot
   non deve essere copiato; con opener l'eventuale copia deve poi divergere
   come nel punto 2.

Se si vuole provare anche il pendente mai applicato, occorre impedirne l'invio
prima di duplicare. In quel caso il primo invio deve essere `accepted` e il
secondo `replay`: l'ordine cambia l'etichetta, non il vincolo di una sola
mutazione. Uno slot inizialmente vuoto non esercita la copia e non vale come
prova di isolamento.

Avvio locale:

```sh
python3 server.py --bind 127.0.0.1 --port 8787 --db v0-authority.sqlite
```
