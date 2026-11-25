# Codex Drive Integration

Libreria asincrona pure Python per Google Drive v3 e Microsoft Graph OneDrive, senza
dipendenze runtime. Usa Python 3.10+ su CPython e `pyodide.http.pyfetch` in Pyodide,
anche dentro un Web Worker. I client ricevono access token già emessi e non
gestiscono OAuth o il rinnovo dei token.

## Installazione

```sh
python -m pip install .
```

Per Pyodide, genera una wheel con `python -m pip wheel --no-deps . -w dist` e
pubblicala su un URL HTTPS accessibile al worker. Dopo aver avviato Pyodide
nel worker, esegui questo codice con `runPythonAsync`:

```python
import micropip
await micropip.install("https://app.example/codex_drive_integration-0.1.0-py3-none-any.whl")
from drive_integration import GoogleDrive, OneDrive
```

Carica prima il pacchetto `micropip` con `await pyodide.loadPackage("micropip")`.
Il browser deve poter raggiungere sia gli endpoint API sia gli host degli URL
temporanei emessi da OneDrive. Anche questi endpoint devono consentire le
richieste CORS dall'origine del worker. Per l'upload Google sopra 5 MiB il browser
deve poter leggere l'header `Location` restituito dal servizio.

## API

Entrambi i client usano `"root"` come identificatore della cartella radice.
`GoogleDrive` accede a Drive v3. `OneDrive` usa il drive predefinito dell'utente
connesso tramite `/me/drive`.

| Metodo | Risultato |
| --- | --- |
| `await create_folder(name, parent_id="root")` | Metadati della nuova cartella |
| `await create_file(name, source, parent_id="root", content_type=...)` | Metadati del nuovo file |
| `await read_file(item_id, destination=None)` | Byte del file se la destinazione è omessa |
| `await delete_file(item_id)` | Eliminazione definitiva in Google Drive, cestino in OneDrive |
| `await move(item_id, parent_id)` | Metadati aggiornati del file o della cartella |
| `search(text, parent_id=None)` | Iteratore asincrono sui risultati, con paginazione |
| `list_children(parent_id="root")` | Iteratore asincrono sui figli diretti, con paginazione |
| `await get_metadata(item_id)` | Dizionario dei metadati del provider |
| `await update_metadata(item_id, changes)` | Metadati dopo la modifica parziale |

I campi e la ricerca seguono le API native. Per esempio, entrambi accettano
`{"name": "nuovo.txt"}` per rinominare un file. Google cerca con `fullText contains`
e, con `parent_id`, filtra sui figli diretti. OneDrive usa la ricerca nativa
dell'albero a partire dalla cartella indicata. Le operazioni su OneDrive restano
nello stesso drive. I metodi di creazione OneDrive accettano
`conflict_behavior` (`fail` di default, oppure `rename` o `replace`, quando
supportato dal provider). Google consente omonimi. `GoogleDrive.read_file`
accetta `export_mime_type` per esportare documenti nativi in un formato compatibile.

```python
from io import BytesIO
from pathlib import Path

from drive_integration import GoogleDrive, OneDrive

async def example(google_token, onedrive_token):
    google = GoogleDrive(google_token)
    one = OneDrive(onedrive_token)

    folder = await google.create_folder("Scambio")
    item = await google.create_file(
        "testo.txt", BytesIO(b"ciao"), folder["id"], content_type="text/plain"
    )
    stream = BytesIO()
    await google.read_file(item["id"], stream)
    stream.seek(0)
    copy = await one.create_file("testo.txt", stream, content_type="text/plain")
    await one.update_metadata(copy["id"], {"name": "copia.txt"})
    await one.read_file(copy["id"], Path("copia.txt"))

    async for match in one.search("copia"):
        print(match["id"], match["name"])
```

Le sorgenti possono essere byte, percorsi o stream binari aperti. Gli stream
vengono letti o scritti dalla posizione corrente e restano aperti. I percorsi
usano il filesystem del runtime (quello virtuale nel worker, se non è stato
montato un filesystem persistente). I dati del singolo file vengono bufferizzati
in memoria anche quando si usa un percorso. OneDrive usa una sessione di upload
a blocchi sopra 10 MiB e Google usa una sessione di upload sopra 5 MiB. La
libreria non riprende automaticamente trasferimenti interrotti.

## Copia My Drive in OneDrive

Imposta nell'ambiente `GOOGLE_DRIVE_ACCESS_TOKEN` e `ONEDRIVE_ACCESS_TOKEN` con i
token forniti dai tuoi servizi, quindi dalla radice del repository esegui:

```sh
python -m examples.transfer_my_drive
```

Per copiare tutto My Drive, il token Google deve avere accesso in lettura ai
contenuti, ad esempio con lo scope `https://www.googleapis.com/auth/drive.readonly`.
Per le operazioni di scrittura Google serve uno scope adeguato, ad esempio
`https://www.googleapis.com/auth/drive`. Per OneDrive l'esempio usa un token
delegato Microsoft Graph con `Files.ReadWrite`.

L'esempio crea o riusa `Google` nella radice di OneDrive, copia sottocartelle
anche vuote e carica un file alla volta. Adatta i nomi incompatibili e richiede a
OneDrive di rinominare gli omonimi. Una nuova esecuzione può creare copie
aggiuntive. Docs, Sheets, Slides, Disegni e Apps Script sono esportati nei
formati indicati nel codice. Le scorciatoie, i tipi nativi senza formato
configurato e gli export oltre il limite di Google (10 MB) vengono riportati come
errori. La copia riguarda contenuti e struttura delle cartelle. Permessi,
commenti, cronologia e metadati originali non vengono trasferiti.

Il programma termina con codice 0 se la copia riesce, 1 se ci sono errori di
trasferimento e 2 se mancano i token. Da Pyodide puoi chiamare direttamente
`await transfer(GoogleDrive(token_google), OneDrive(token_microsoft))` dal modulo
di esempio, dopo aver reso disponibile al worker anche il file dell'esempio.

## Test

```sh
python -m unittest discover -s tests -v
```
