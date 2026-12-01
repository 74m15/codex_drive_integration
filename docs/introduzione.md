# Introduzione

Una foresta `VFS` collega percorsi virtuali assoluti a directory di backend
indipendenti. Per esempio `/pc/progetti` può indicare una cartella del computer,
`/google` una cartella identificata da un ID Drive e `/shared` un export
mantenuto dal worker che possiede il filesystem Emscripten.

```python
from pacfs import VFS
from pacfs.backends.local import LocalBackend

async def demo():
    fs = VFS()
    fs.mount("/pc", LocalBackend("/percorso/cartella"))
    await fs.mkdir("/pc/demo")
    metadata = await fs.write("/pc/demo/hello.txt", b"ciao", create_only=True)
    await fs.write("/pc/demo/hello.txt", b"ciao!", version=metadata["version"])
    print(await fs.list("/pc/demo"))
    print(await fs.read("/pc/demo/hello.txt"))
```

Le operazioni principali sono `stat`, `list`, `read`, `write`, `mkdir`,
`remove` (file o cartella vuota), `rename` (entro un mount), `walk`,
`copy_file` e `copy_tree`. `root` in `mount` sceglie la sottocartella
del backend da esporre. `read_only=True` impedisce le mutazioni tramite quel
mount. I metadati comuni contengono `name`, `kind`, `size` e `version`.
`write` accetta byte e può richiedere creazione esclusiva o la versione
attesa del file, secondo le capacità del backend. Per file grandi usa
`read_into` e `write_from` con percorsi o stream binari. Il trasferimento RPC
a blocchi è automatico anche con `read` e `write`. [Dettagli](rpc.md#file-grandi).

Puoi passare un client di `pacfs.drive` direttamente a `mount`. Il VFS usa
l'adattatore Drive e parte dalla radice dell'utente. Per montare una cartella
selezionata tramite ID, costruisci esplicitamente l'adattatore.

```python
from pacfs.backends.drive import DriveBackend
from pacfs.drive import GoogleDrive, OneDrive

google = GoogleDrive(get_token)
fs.mount("/google", google)
fs.mount("/onedrive", OneDrive(get_token))
fs.mount("/team", DriveBackend(google, root_id=google_folder_id))
```

Per gli altri backend il controllo dei metodi richiesti avviene al momento
di `mount`. [Contratto del backend](rpc.md#nuovo-backend)

Per codice esistente con `open`, `io`, `os`, `pathlib` o `shutil`,
`Workspace.checkout` materializza una copia in una directory locale vuota.
`Workspace.publish` invia i file nuovi e modificati. Per i file esistenti
richiede una versione di partenza e il supporto alla scrittura condizionale.
Un conflitto interrompe la pubblicazione e i file già pubblicati restano
aggiornati. Le cancellazioni vanno richieste esplicitamente via VFS.
[Prova l'esempio](../examples/workspace.py).
