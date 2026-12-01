# Introduzione a pacfs

`pacfs` permette a un’applicazione di usare la stessa API asincrona per
leggere, scrivere e copiare file conservati in posti diversi. Una foresta
`VFS` associa ciascun percorso virtuale a una directory di un backend.
Per esempio, `/pc/config.json` può essere un file del computer,
`/public/config.json` una voce in IndexedDB e `/google/config.json` un
file in una cartella Drive. Il programma sceglie il percorso e il VFS
indirizza la richiesta al backend corrispondente.

## Come scegliere la modalità d’uso

| Se devi… | Usa… |
| --- | --- |
| Accedere ai mount dallo stesso processo Python o worker Pyodide che li possiede | `VFS` e i suoi adattatori. [Guida rapida](introduzione.md) |
| Condividere un filesystem tra main thread, worker o tab | Un export RPC e i backend del browser. IndexedDB pubblico condivide i dati tra tab della stessa origine e partizione di storage. [Tutorial browser](tutorial.md#worker-indexeddb-e-directory-del-pc) |
| Collegare un processo esterno o un altro browser | Un export RPC raggiungibile tramite il relay WebSocket. [Tutorial relay](tutorial.md#relay-per-browser-e-processi-esterni) |
| Collegare un worker MicroPython | Il client leggero RPC tramite il ponte del runtime. [Tutorial MicroPython](tutorial.md#micropython) |
| Eseguire codice esistente che usa `open`, `os` o `shutil` | `Workspace.checkout` per preparare uno snapshot locale, poi `Workspace.publish` per inviare file nuovi e modificati. [Esempio workspace](../examples/workspace.py) |
| Accedere direttamente alle API Google Drive o OneDrive | I client di `pacfs.drive`, che ricevono una funzione esterna per ottenere i token. [Guida Drive](drive.md) |

## Primo esempio con due mount

Dalla radice del repository installa il pacchetto con `python -m pip install .`.
Questo esempio crea due directory temporanee, le monta in uno stesso VFS
e copia un file da un mount all’altro.

```python
import asyncio
from tempfile import TemporaryDirectory

from pacfs import VFS
from pacfs.backends.local import LocalBackend


async def main():
    with TemporaryDirectory() as incoming, TemporaryDirectory() as archive:
        fs = VFS()
        fs.mount("/ingresso", LocalBackend(incoming))
        fs.mount("/archivio", LocalBackend(archive))

        await fs.write("/ingresso/nota.txt", b"ciao", create_only=True)
        await fs.copy_file("/ingresso/nota.txt", "/archivio/nota.txt")
        print((await fs.read("/archivio/nota.txt")).decode())


asyncio.run(main())
```

Lo stesso codice di copia può lavorare tra backend diversi. Ogni mount può
esporre un sottoalbero o essere montato in sola lettura. I backend
mantengono le proprie regole su permessi, versioni e operazioni supportate.
[Architettura e consistenza dei backend](architettura.md)

## File in memoria e trasferimenti a blocchi

`read` e `write` restituiscono o ricevono byte in memoria. Per file grandi,
`read_into` e `write_from` lavorano con percorsi o stream binari. Il client
RPC suddivide automaticamente i file che superano il limite di una singola
richiesta. L’uso di memoria lato proprietario dipende anche dalle capacità
del backend. [Trasferimenti a blocchi e ripresa degli upload](rpc.md#file-grandi)

## Approfondimenti

- [VFS, metadati e operazioni comuni](introduzione.md)
- [Confini dei mount, concorrenza e persistenza](architettura.md)
- [Configurare il servizio VFS e proiettarne i mount in Pyodide](servizio-vfs.md)
- [Protocollo RPC e implementazione di un nuovo backend](rpc.md)
- [Shell interattiva per navigare e copiare tra mount](tutorial.md#shell-interattiva)
- [Esempi eseguibili per Python e browser](../examples/README.md)
- [README principale del progetto](../README.md)
