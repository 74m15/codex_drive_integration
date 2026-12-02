# Servizio VFS e worker client

Il servizio ha un worker proprietario della foresta. Solo quel worker monta i
backend e apre i file sul VFS. Il main thread gli passa una porta amministrativa.
Per ciascun accesso client il servizio crea una seconda porta, associata a un
singolo export. Configurazione, gestione degli handle e accessi ai backend
restano nello stesso worker proprietario.

```mermaid
flowchart LR
    UI[Main thread] -->|Porta amministrativa| VFS[Worker VFS]
    RPC[Worker client asincrono] -->|Porta di un export| VFS
    PY[Worker Python con proiezione] -->|Porta di un export| VFS
    VFS --> B[Backend locali, IndexedDB, PC, Drive]
```

La porta amministrativa è una capacità. Consegnala solo al codice che può
configurare il servizio. La porta dati consente le operazioni dell'export
assegnato. Il servizio applica la radice e i permessi anche quando il client
invia percorsi arbitrari. Per esempio, un export di `/google/progetti` vede
quella directory come `/`. Una richiesta con `..` viene respinta dal servizio.
Modificare la radice dell'export non è un'operazione dati.

## Avvio dal main thread

Installa `pacfs` o genera la wheel dalla radice del progetto. Le parti Python
e JavaScript devono provenire dalla stessa versione del progetto. Rendi
la wheel e i moduli `.mjs` raggiungibili dal browser.

```sh
python -m pip wheel --no-deps . -w dist
python -m examples.service.serve
```

Il server dimostrativo ascolta su loopback, porta 8766 per default, e stampa
l'indirizzo della shell. Per una versione senza isolamento è sufficiente anche
`python -m http.server 8766 --bind 127.0.0.1`.

```javascript
import {VFSAdminClient} from "./pacfs/browser/service.mjs";

const admin = await VFSAdminClient.start({
  wheelURL: "./dist/pacfs-0.1.0-py3-none-any.whl",
});
```

`start()` crea un worker di tipo modulo, gli trasferisce la porta di
amministrazione e attende lo stato `ready`. Il worker carica Pyodide 314.0.7
e installa la wheel con `micropip`. Puoi passare `pyodideURL` per usare
una distribuzione Pyodide ospitata sullo stesso server. L'opzione
`workerURL` consente di fornire un entry point compatibile. Le due opzioni
sono utili quando le policy dell'app limitano da dove si possono caricare
script, worker o wheel.

### Configurare backend e mount

La registrazione dà un nome al backend. Il mount gli assegna un percorso
della foresta. Lo stesso backend può apparire in più percorsi o in sola
lettura su uno di essi.

```javascript
// Percorso nel filesystem Emscripten del worker proprietario.
await admin.request("register_local", {
  name: "work", directory: "/tmp/lavoro", create: true,
});
await admin.request("mount", {name: "work", path: "/work"});

// Storage condiviso tra tab e finestre della stessa origine.
await admin.request("register_indexeddb", {
  name: "public", database: "my-app-data", scope: "public",
});
await admin.request("mount", {name: "public", path: "/persistente"});

// Storage privato con l'identità di tab scelta dal main thread.
await admin.request("register_indexeddb", {
  name: "tab", database: "my-app-data", scope: "private", tab_id: tabId,
});
await admin.request("mount", {name: "tab", path: "/tab"});

// Esegui showDirectoryPicker dalla callback di un'azione dell'utente.
const handle = await showDirectoryPicker({mode: "read"});
await admin.registerDirectory("pc", handle);
await admin.request("mount", {name: "pc", path: "/pc", read_only: true});

// getToken è una funzione esterna, sincrona o asincrona.
await admin.registerDrive("google", "google", getToken, {rootId: googleFolderId});
await admin.registerDrive("one", "microsoft", getToken);
await admin.request("mount", {name: "google", path: "/google"});
await admin.request("mount", {name: "one", path: "/onedrive"});
```

- `register_local` si riferisce al filesystem del worker proprietario.
  Per una cartella del PC, passa l’handle ottenuto nel main thread.
- Conserva `tab_id` secondo la politica dell’applicazione. Un valore in
  `sessionStorage` può sopravvivere al reload. La scheda duplicata può
  ereditarlo, quindi l’app può riservare gli ID con Web Locks quando disponibili.
- `getToken(provider)` viene chiamato nel main thread attraverso un canale
  dedicato al provider. L’access token non passa per la porta dei client VFS.
  Le richieste ai servizi cloud rimangono soggette alle policy browser dei provider.
- `mount` accetta anche `root` per selezionare un percorso all’interno del
  backend. `rootId` per Drive indica l’ID di cartella del provider.

### Creare e consegnare un export

```javascript
await admin.request("create_export", {
  name: "progetto", root: "/work", read_only: false,
});
const connection = await admin.connect("progetto");
const worker = new Worker("./client-worker.mjs", {type: "module"});
worker.postMessage({port: connection.port}, [connection.port]);
```

Ogni chiamata a `connect()` restituisce una porta trasferibile e un
`connection.id`. Per due client crea due connessioni. Il trasferimento
di una porta sposta il suo endpoint al destinatario. Conserva l’ID nel
coordinatore, che può poi scollegare il client.

## Worker client asincrono

Il client riceve la porta già associata a un export. Può usarla in JavaScript
con `Peer`, in Pyodide tramite `remote_from_js` oppure passare lo stesso
protocollo al [client leggero MicroPython](tutorial.md#micropython).

```javascript
import {Peer} from "./pacfs/browser/rpc.mjs";

self.onmessage = async ({data: {port}}) => {
  const peer = new Peer(port);
  const bytes = await peer.readFile("/nota.txt");
  postMessage(new TextDecoder().decode(bytes));
};
```

Per un’applicazione Pyodide, inizializza il runtime e installa la stessa wheel
usata dal servizio. Registra la porta come `Peer` nei globali Python.

```javascript
const {loadPyodide} = await import(pyodideURL);
const runtime = await loadPyodide();
await runtime.loadPackage("micropip");
runtime.globals.set("wheel_url", wheelURL);
runtime.globals.set("filePeer", new Peer(port));
await runtime.runPythonAsync(`
import micropip
await micropip.install(wheel_url)

from pacfs import VFS
from pacfs.rpc.pyodide import remote_from_js

files = VFS()
files.mount("/remote", remote_from_js(filePeer))
print(await files.list("/remote"))
await files.write("/remote/nota.txt", b"ciao")
`);
```

L’API asincrona funziona con il server statico senza header cross-origin.
Per i file grandi, l’RPC usa i [trasferimenti a blocchi](rpc.md#file-grandi)
già integrati. Un eventuale client WebSocket può continuare a usare
`RemoteBackend` con il [relay esistente](tutorial.md#relay-per-browser-e-processi-esterni).

## Worker Pyodide con mount trasparente

Per il codice che usa le API standard di Python, inizializza un worker
Pyodide dedicato, installa la wheel e proietta una porta dati su un percorso
libero nel client. Usa `runPythonAsync()` per eseguire il programma.

```javascript
import {mountProjection} from "./pacfs/browser/projection.mjs";

const projection = await mountProjection(runtime, port, "/virtual");
try {
  await runtime.runPythonAsync(String.raw`
from pathlib import Path
import os, shutil

print(os.listdir("/virtual"))
with open("/virtual/nota.txt", "w", encoding="utf-8") as file:
    file.write("scritto dal worker\n")
shutil.copyfile("/virtual/nota.txt", "/tmp/nota.txt")
print(Path("/virtual/nota.txt").read_text())
`);
} finally {
  projection.close();
}
```

La libreria rileva automaticamente la modalità. `projection.mode` consente
di diagnosticarla senza doverla scegliere nell'applicazione.

| Condizione | Modalità |
| --- | --- |
| Worker dedicato con isolamento cross-origin e memoria condivisa | `emscripten`. Il mount vive nel filesystem Emscripten. La richiesta passa su `MessagePort` e la risposta sveglia il worker attraverso la memoria condivisa. |
| Pyodide può sospendere l’esecuzione Python tramite JSPI | `python`. I wrapper per `open`, `io.open` e le primitive `os` intercettano il percorso proiettato. Il resto del filesystem continua a usare le API originali. |
| Il contesto offre solo messaggi asincroni | La proiezione sincrona segnala un errore. Rimane disponibile il client asincrono. |

Per provare Emscripten avvia `python -m examples.service.serve --isolated`.
L’opzione abilita `COOP: same-origin` e `COEP: require-corp` (nomi estesi
`Cross-Origin-Opener-Policy` e `Cross-Origin-Embedder-Policy`). Le risorse
esterne devono consentire il caricamento con queste policy. Il worker VFS
deve restare in un contesto distinto da quello che aspetta sincronicamente.
Se JSPI viene scelto, avvia ogni segmento Python che usa il filesystem con
`runPythonAsync()`, incluso quello che chiude un file. `runPython()` può
risultare inadatto anche in un browser che supporta JSPI.

### Compatibilità e pubblicazione

La copertura comune comprende lettura e scrittura con `open`, accesso
tramite `pathlib`, posizione e seek, `stat`, elenco directory,
`mkdir`, `rmdir`, rimozione file, rinomina, `shutil.copyfile` e
`shutil.copy`. `os.chdir`, `os.getcwd` e `os.getcwdb` consentono di
navigare anche sotto il mount e di usare percorsi relativi.

In modalità Python, la directory corrente della proiezione è mantenuta
per percorso e per interprete. `..` può riportare al filesystem del
runtime. Chiudendo la proiezione che contiene la directory corrente si
torna alla directory nativa. Il codice C o Wasm che accede direttamente
al filesystem continua a vedere la directory corrente nativa.

In modalità Python, per una destinazione proiettata
`shutil.copy` trasferisce i byte e convalida i percorsi senza applicare i
bit di permesso della sorgente. `os.stat` espone tipo e dimensione.
Timestamp, permessi e inode sono metadati sintetici. La modalità Python
intercetta le API a percorso in Python. Descrittori reali in quella
modalità, `mmap`, link simbolici, metadati POSIX e sostituzione atomica
via `os.replace` restano fuori dal contratto comune.

Il mount è su richiesta. Il servizio apre handle per file e serve letture
a offset in blocchi fino a 128 KiB. I backend locali possono usare un
reader con seek. Un backend senza reader posizionabile usa i blocchi
disponibili, conservando il prefisso letto in un temporaneo. Alcuni backend,
compresi i client Drive attuali, possono bufferizzare internamente il file
intero.

Per una scrittura, i byte vanno in un temporaneo sul worker proprietario.
`flush()` consegna al servizio i buffer Python. Il file diventa visibile in
modo definitivo al completamento di `close()`. L’owner prova a pubblicare
con la versione attesa dove il backend la supporta. Gli adapter Drive
attuali non espongono tale garanzia. Aprire con `w` o `x` può quindi avere
un effetto visibile agli altri client solo dopo la chiusura. Un timeout
durante la chiusura lascia l’esito da verificare prima di ripetere una
scrittura.

## Gestione del servizio

| Azione | Chiamata amministrativa |
| --- | --- |
| Consultare stato, backend, mount, export, connessioni e operazioni | `await admin.request("status")` |
| Scollegare una connessione | `await admin.disconnect(connection.id)` |
| Revocare tutte le connessioni di un export | `await admin.request("revoke", {name: "progetto"})` |
| Smontare un percorso | `await admin.request("unmount", {path: "/work"})` |
| Rimuovere la registrazione di un backend non montato | `await admin.request("unregister_backend", {name: "work"})` |
| Arrestare il servizio | `await admin.stop()` |

La rimozione di un mount interessato da operazioni, file aperti o
trasferimenti attivi fallisce con `EBUSY`. Chiudi i file e i trasferimenti,
oppure revoca l’export quando vuoi chiudere le connessioni. Una revoca
rifiuta nuove operazioni e scarta le scritture rimaste in staging. Un
commit già avviato può completarsi. All’arresto si applica lo stesso
principio a tutti gli export. `projection.close()` smonta solo la vista
client e richiede che gli handle siano chiusi. `admin.disconnect()`
chiude la connessione lato servizio.

## Problemi comuni

- Se il servizio resta in avvio, verifica che worker, wheel e risorse Pyodide
  siano raggiungibili dal browser. Usa URL assoluti o risolvili nel main thread
  prima di consegnarli al worker client.
- Se `projection.mode` vale `python` quando ti aspetti `emscripten`,
  controlla `crossOriginIsolated` nel worker client e gli header della
  risposta che serve la pagina. La modalità Emscripten richiede anche il
  filesystem JavaScript della versione Pyodide supportata.
- Se Pyodide segnala che l’I/O proiettato richiede JSPI, controlla il contesto
  di esecuzione. La disponibilità del runtime e quella del singolo segmento
  Python sono requisiti distinti. L’API asincrona continua a usare la porta dati.
- Se uno smontaggio fallisce con `EBUSY`, consulta `status`, chiudi gli
  handle indicati dall’export e riprova. La connessione va scollegata
  esplicitamente quando termini un worker client.

## Applicazione shell

L'applicazione in `examples/service/` esegue la [shell Python](../examples/shell.py)
in un worker client. L'input arriva dal form HTML. La shell riceve una porta
dati e un canale amministrativo delegato dal main thread. Il pulsante
**Prova il mount Python** avvia invece un client separato, con accesso al
solo export di `/work`.

```text
status
backend dati indexeddb archivio
mount /persistente dati
write /persistente/nota.txt "Ciao dal servizio"
export report /persistente --read-only
revoke report
umount /persistente
backend-remove dati
```

`mount` senza argomenti elenca i mount. `status` mostra la foresta e gli
export. Usa `help COMANDO` per la sintassi, `exit` per chiudere solo la shell
e `shutdown` per arrestare anche il servizio. Il pulsante per la cartella
del PC richiede il selettore del browser e la monta in sola lettura.

Per un esempio con un terminale in iframe e una finestra di impostazioni
vedi il [desktop WinBox con PyTerm](../examples/desktop/README.md).
