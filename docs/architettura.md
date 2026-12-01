# Architettura

| Modulo | Responsabilità |
| --- | --- |
| `pacfs.vfs` | Risolve percorsi, mount annidati e accesso in sola lettura. |
| `pacfs.backends` | Definisce il contratto e gli adattatori per directory locali e Drive. |
| `pacfs.drive` | Client Google Drive e OneDrive con token esterni, retry e avanzamento. |
| `pacfs.rpc` | Esporta una foresta o un backend tramite JSON-RPC. |
| `pacfs.browser` | Moduli JavaScript per canali browser, IndexedDB e handle delle directory. |
| `pacfs.workspace` | Copia locale per programmi Python che usano le API standard dei file. |

## Confini dei mount

La risoluzione usa il prefisso di mount più lungo. I punti di montaggio e i loro
antenati virtuali sono protetti da modifiche. Un mount annidato nasconde la voce
omonima del backend padre. `walk` e `copy_tree` restano nel mount di partenza
e saltano i mount annidati. Le copie tra backend possono riuscire parzialmente.
`rename` opera nello stesso mount. Per trasferire tra mount, copia e poi
rimuovi la sorgente dopo aver verificato la destinazione.

Esporta directory concrete come `/tmp/workspace` nel runtime proprietario.
Mantieni la vista virtuale fuori dalle directory esportate. Il backend locale
rifiuta link simbolici. Montare una vista VFS direttamente è vietato e i cicli
tramite export in-process noti vengono rifiutati alla registrazione.
Gli export RPC hanno ID univoci per l'intera topologia. Gli inoltri conservano
gli ID visitati e il server rifiuta un ID ripetuto o più di 16 passaggi.

## Backend e consistenza

| Backend | Ambito e consistenza |
| --- | --- |
| Emscripten locale | `LocalBackend` nel runtime Pyodide che possiede la directory. Il mount può essere usato direttamente dal proprietario. |
| Emscripten condiviso | Lo stesso adattatore serve altri contesti tramite RPC. Le istanze WASM restano separate. |
| PC tramite CPython | `LocalBackend` su directory fidate. Legge il disco a ogni richiesta. Il confronto del contenuto rileva modifiche esterne, ma il controllo e la sostituzione non sono atomici rispetto a processi esterni. Il controllo dei link non protegge da sostituzioni concorrenti ostili delle directory. |
| PC tramite browser | `DirectoryHandleBackend` usa un handle concesso dall’utente. Legge un nuovo snapshot di ogni file. Le modifiche diventano visibili alla richiesta successiva, senza watcher. Il confronto della versione è best effort se altri processi scrivono. Il rename portabile non è esposto. |
| IndexedDB pubblico | Stesso namespace per origine, profilo e partizione di storage. Dati e controllo della versione sono aggiornati nella stessa transazione. Persistenza e capienza seguono le politiche di quota del browser. |
| IndexedDB privato | Namespace scelto dal chiamante con `tabId`. L’esempio salva l’ID in `sessionStorage` per i reload. L’esempio usa Web Locks, quando disponibili, per separare due tab aperti che hanno ereditato lo stesso ID. La separazione è logica e i dati restano nello storage fino alla rimozione. |
| Google Drive e OneDrive | `mount` adatta i client Drive alla radice dell’utente. Per selezionare una cartella tramite ID si usa `DriveBackend` esplicitamente. Gli omonimi Google rendono ambiguo un percorso. Scritture condizionali e rename atomici non sono disponibili tramite l’adattatore. I documenti nativi Google si esportano con il client Drive. |

Si usano richieste asincrone. `Workspace` permette di eseguire codice
sincrono preesistente su una copia locale. Il mount trasparente in Emscripten
o nel VFS di MicroPython richiederebbe un adattatore per runtime e un
meccanismo di attesa sincrono in un contesto separato dal broker.

Il browser può servire dati mentre il contesto proprietario è attivo.
Se viene chiuso o sospeso, il relay continua a ricevere connessioni ma
la foresta del browser può diventare indisponibile. Per l'accesso a browser
chiuso usa un proprietario esterno attivo o un backend replicato.
