# Tutorial

## Shell interattiva

Dalla radice del progetto avvia `python -m examples.shell`. La shell legge
da `input()` e crea i mount temporanei `/work` e `/archive`. Parte da
`/work`. Il prompt mostra la directory virtuale corrente.

```text
help
mkdir -p "progetto demo/input"
write "progetto demo/input/nota.txt" "ciao dal VFS"
ls -l "progetto demo/input"
cp -r "progetto demo" /archive
cd "/archive/progetto demo"
find . -name "*.txt"
du .
stat input/nota.txt
mv input/nota.txt input/nota-finale.txt
cat input/nota-finale.txt
exit
```

Per usare directory persistenti, puoi ripetere `--mount` all’avvio. Le
directory host devono esistere.

```sh
python -m examples.shell --mount /lavoro ./examples --mount /manuale ./docs
```

| Operazione | Comandi |
| --- | --- |
| Navigare ed esaminare file | `pwd`, `cd`, `ls -l`, `stat`, `cat` |
| Creare e scrivere | `mkdir -p`, `touch`, `write FILE TESTO` |
| Copiare e spostare | `cp`, `cp -r` per directory, `mv` all’interno dello stesso mount |
| Eliminare | `rm` per file, `rmdir` per directory vuote |
| Visitare e misurare | `find [PATH] -name PATTERN`, `du [PATH]` |
| Trasferire file locali | `put FILE_HOST DEST_VFS`, `get FILE_VFS DEST_HOST` |
| Gestire mount | `mount`, `mount PATH DIRECTORY --read-only`, `umount PATH` |

`cp`, `get` e `put` richiedono `-f` per sovrascrivere un file esistente.
`write` sostituisce direttamente il contenuto e `touch` lascia intatti i file
esistenti. `get` e `put` usano stream per il trasferimento. La shell riconosce
virgolette, percorsi assoluti o relativi, `.` e `..`. I pattern per `find`
si passano tra virgolette. La shell esegue un comando VFS per riga.
Usa `help COMANDO` per la sintassi e `exit` o EOF per uscire.

## Shell amministrativa nel browser

La [guida al servizio VFS](servizio-vfs.md) descrive l'avvio del worker
proprietario, la configurazione dei client e l'applicazione browser che
esegue la stessa shell Python.

## Worker, IndexedDB e directory del PC

Dalla radice del progetto crea la wheel e avvia un server locale.

```sh
python -m pip wheel --no-deps . -w dist
python -m http.server 8000 --bind 127.0.0.1
```

Apri `http://127.0.0.1:8000/examples/browser/`. L'esempio scarica Pyodide 314.0.7
da jsDelivr e installa la wheel dal server locale. Premi **Avvia worker**
e **Prova i mount**. Il secondo worker scrive in `/shared` e il main thread
legge l'output. Due tab aperti allo stesso indirizzo usano lo stesso IndexedDB
pubblico e si notificano le modifiche con `BroadcastChannel`. Usa
**Monta cartella del PC** in un browser con Directory Picker per esporre
la directory scelta su `/pc`, quindi modifica un file da un editor esterno
e rileggilo con **Leggi come testo** per osservare la modifica.

## Relay per browser e processi esterni

Installa il trasporto opzionale con `python -m pip install '.[websocket]'`.
Genera due valori diversi per `PACFS_OWNER_TOKEN` e `PACFS_CLIENT_TOKEN` e
impostali nell'ambiente dei terminali a cui servono. Il relay usa entrambi,
il proprietario usa solo il primo e il client solo il secondo.

```sh
# Terminale 1
python -m examples.relay relay

# Terminale 2, per esporre una directory del PC in sola lettura
python -m examples.relay owner --directory ./docs --read-only

# Terminale 3
python -m examples.relay client --path /
```

In alternativa al proprietario Python, usa **Pubblica export sul relay**
nell'esempio del browser. Quel pulsante pubblica solo `/shared`. Usa
`python -m examples.relay client --path /shared` per leggerne l'elenco. Il
relay dimostrativo ascolta su loopback. Per host distinti, pubblicalo dietro
un proxy TLS con upgrade WebSocket ed esegui i client con un URL `wss://`.
Il relay e il proprietario possono avere un ciclo di vita indipendente.

## MicroPython

Si importa solo il piccolo [client MicroPython](../pacfs/rpc/micropython.py).
Copialo nel port scelto come `pacfs_rpc.py` e fornisci una funzione
asincrona `exchange(request)` che passa un dizionario JSON-RPC al broker e
restituisce il dizionario della risposta. Nel browser l’host può usare il
ponte JavaScript del port per chiamare `Peer.exchangeJSON`. Fuori dal browser
può usare il WebSocket del port oppure un adapter in un processo host.
Il [programma di esempio](../examples/micropython_client.py) usa questo
contratto. Il modulo richiede `binascii` e il supporto ad `async def`.

Per il [port WebAssembly ufficiale](https://github.com/micropython/micropython/tree/master/ports/webassembly),
metti `micropython.mjs` e `micropython.wasm` della stessa build in
`dist/micropython/`, avvia il broker nell'esempio browser e scegli
**Prova il worker MicroPython**. Il worker importa il runtime, registra il
ponte JavaScript e legge e scrive su `/shared` usando il client MicroPython.

Puoi procurarti la build browser usata per l'esempio dal pacchetto ufficiale
`@micropython/micropython-webassembly-browser@1.30.0-preview.323`.

```sh
npm install --prefix dist/micropython-build --ignore-scripts @micropython/micropython-webassembly-browser@1.30.0-preview.323
mkdir -p dist/micropython
cp dist/micropython-build/node_modules/@micropython/micropython-webassembly-browser/micropython.{mjs,wasm} dist/micropython/
```
