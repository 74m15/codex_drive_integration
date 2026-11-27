# Codex Drive Integration

Libreria asincrona pure Python per Google Drive v3 e Microsoft Graph OneDrive, senza
dipendenze runtime. Usa Python 3.10+ su CPython e `pyodide.http.pyfetch` in Pyodide,
anche dentro un Web Worker. I client ricevono nel costruttore una funzione esterna
che restituisce un access token già emesso.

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

## Token, retry e avanzamento

Passa `get_token(provider)` al costruttore. Può essere sincrona o asincrona.
Google passa `"google"`, OneDrive passa `"microsoft"`. La funzione è invocata
prima di ogni richiesta autenticata, anche per nuove pagine e tentativi
successivi. Gli URL preautenticati di OneDrive usano la propria autorizzazione
temporanea.

`max_retries=4` consente quattro retry dopo il primo tentativo. Usa `0` per
disabilitarli. Si riprovano errori di connessione e timeout, HTTP 401, 408, 429
e 5xx. Le attese sono di 1, 2, 4 e 8 secondi, poi rimangono a 8 secondi. Ogni
richiesta ha una propria sequenza, anche quando più operazioni sono in corso.
Una creazione ritentata dopo una risposta persa può produrre un duplicato
se il provider ha già elaborato la prima richiesta.

Passa un callback asincrono `on_progress` a `create_file`, `write_file`,
`read_file`, `list_children`, `read_folder` o `search`. Riceve un oggetto
`Progress` con `operation` (`upload`, `download` o `list`), `completed`
e `total` (byte o elementi, con `None` quando il totale è ignoto). I download
con il trasporto predefinito notificano i blocchi ricevuti. `attempt` parte
da 1 e aumenta se il download riparte. Gli upload notificano inizio e
completamento, con aggiornamenti intermedi per i blocchi OneDrive. Le liste
notificano una volta per pagina. Eventuali eccezioni del callback vengono
propagate al chiamante.

## API

Entrambi i client usano `"root"` come identificatore della cartella radice.
`GoogleDrive` accede a Drive v3. `OneDrive` usa il drive predefinito dell'utente
connesso tramite `/me/drive`.

| Metodo | Risultato |
| --- | --- |
| `await create_folder(name, parent_id="root")` | Metadati della nuova cartella |
| `await create_file(name, source, parent_id="root", content_type=...)` | Metadati del nuovo file |
| `await read_file(item_id, destination=None)` | Byte del file se la destinazione è omessa |
| `await write_file(item_id, source, content_type=...)` | Metadati dopo la sostituzione del contenuto del file esistente |
| `await delete_file(item_id)` | Eliminazione definitiva in Google Drive, cestino in OneDrive |
| `await delete_folder(folder_id)` | Elimina la cartella e il suo contenuto secondo le regole del provider |
| `await move(item_id, parent_id)` | Metadati aggiornati del file o della cartella |
| `search(text=None, parent_id=None, item_type=None, ...)` | Iteratore asincrono sui risultati, con paginazione |
| `read_folder(folder_id="root")` o `list_children(parent_id="root")` | Iteratore asincrono sui figli diretti, con paginazione |
| `await get_metadata(item_id)` | Dizionario dei metadati del provider |
| `await update_metadata(item_id, changes)` | Metadati dopo la modifica parziale |

I campi e la ricerca seguono le API native. Per esempio, entrambi accettano
`{"name": "nuovo.txt"}` per rinominare un file. Google cerca con `fullText contains`
e, con `parent_id`, filtra sui figli diretti. OneDrive usa la ricerca nativa
dell'albero a partire dalla cartella indicata. Usa `item_type="file"` o
`item_type="folder"` per filtrare i risultati. Le cartelle si modificano con
`update_metadata` o `move` e si popolano passando il loro ID a `create_file`
o `create_folder`. `write_file` sostituisce i byte conservando l'ID del file
e si applica ai file binari. Le operazioni su OneDrive restano
nello stesso drive. I metodi di creazione OneDrive accettano
`conflict_behavior` (`fail` di default, oppure `rename` o `replace`, quando
supportato dal provider). Google consente omonimi. `GoogleDrive.read_file`
accetta `export_mime_type` per esportare documenti nativi in un formato compatibile.

```python
from io import BytesIO
from pathlib import Path

from drive_integration import GoogleDrive, OneDrive

async def example(get_token):
    google = GoogleDrive(get_token)
    one = OneDrive(get_token, max_retries=4)

    async def progress(event):
        print(event.operation, event.completed, event.total)

    folder = await google.create_folder("Scambio")
    item = await google.create_file(
        "testo.txt", BytesIO(b"ciao"), folder["id"], content_type="text/plain"
    )
    stream = BytesIO()
    await google.read_file(item["id"], stream, on_progress=progress)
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
a blocchi sopra 10 MiB e Google usa una sessione di upload sopra 5 MiB. I retry ripetono la singola richiesta HTTP. Un download ritentato
riparte dall'inizio.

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
`await transfer(GoogleDrive(get_token), OneDrive(get_token))` dal modulo
di esempio, dopo aver reso disponibile al worker anche il file dell'esempio.

## Test

```sh
python -m unittest discover -s tests -v
```

## Ricerca avanzata e operazioni per una shell

`search` accetta solo parametri opzionali. Serve almeno un criterio tra
`text`, `parent_id`, `item_type`, `recursive`, un mapping `filters` non vuoto,
`expression` e `predicate`. Il callback `on_progress` da solo non basta.

```python
async for item in drive.search(
    parent_id=archive_id,
    recursive=True,
    item_type="file",
    filters={"name_suffix": ".pdf", "min_size": 1024},
    expression={"or": [
        {"field": "name", "op": "contains", "value": "2025"},
        {"field": "name", "op": "contains", "value": "2026"},
    ]},
):
    print(item["name"])
```

- `recursive=True` visita tutti i discendenti della cartella (la radice per
  default). `False` cerca tra i figli diretti. Con profondità esplicita il testo
  è una sottostringa del nome senza distinzione tra maiuscole e minuscole.
  Omettendo `recursive` si mantiene la ricerca testuale nativa del provider.
- I filtri semplici comprendono `name`, `name_prefix`, `name_suffix`, `mime_type`,
  `min_size`, `max_size`, `created_after`, `created_before`, `modified_after`
  e `modified_before`. Le date richiedono un fuso orario. L'espressione può
  combinare condizioni con `and`, `or`, `not` e leggere campi annidati come
  `appProperties.category`. Include gli alias portabili `created_at`,
  `modified_at`, `mime_type` e `size`. Gli operatori sono `eq`, `ne`, `gt`,
  `gte`, `lt`, `lte`, `contains`, `starts_with`, `ends_with` ed `exists`.
- `predicate(item)` può essere sincrono o asincrono. Filtri strutturati,
  espressioni e predicati sono applicati in Python ai metadati restituiti.
  Nelle ricerche native Google vengono inviati al server anche i filtri per
  nome esatto, tipo MIME e data di modifica. La valutazione locale
  può richiedere la lettura di più pagine. Google offre anche
  `search_native(query)` per inviare direttamente un'espressione Drive `q`.
  In quel caso anche l'eventuale esclusione del cestino fa parte della query.
- L'avanzamento delle ricerche con filtri locali conta i risultati selezionati.

| Operazione | API |
| --- | --- |
| Risolvere un percorso in metadati | `await resolve_path(path, start_id="root")` |
| Ricostruire il percorso assoluto da un ID | `await get_path(item_id)` |
| Creare le directory mancanti di un percorso | `await ensure_folder(path, start_id="root")` |
| Visitare i discendenti per `find`, `tree` e `du` | `walk(parent_id="root", max_depth=None, on_progress=None)` |
| Copiare nello stesso drive | `await copy_file(item_id, parent_id, name=...)` o `await copy_item(item_id, parent_id, name=...)` per file e cartelle |
| Copiare tra Google Drive e OneDrive | `await copy_between(source, item_id, destination, parent_id, name=..., on_progress=...)` |

I percorsi accettano `.` e `..`. Se un nome contiene `/` o `%`, rappresentalo
come `%2F` o `%25` nel percorso. Se un segmento corrisponde a più elementi di
Google Drive, la risoluzione solleva `AmbiguousPathError`. `walk` restituisce
metadati in ordine di visita per livelli, escludendo la cartella di partenza.
Con `max_depth=1` restituisce solo i figli diretti.

Le copie Google restituiscono i metadati del nuovo elemento. OneDrive avvia
una copia asincrona e restituisce l'URL da passare a `get_copy_status(url)`.
Google richiede più richieste per copiare una cartella. La copia tra provider
trasferisce contenuti e struttura e accetta `export_mime_type` per i file
nativi Google. Un errore durante la copia di un albero può lasciare elementi
già copiati nella destinazione. Il callback di copia conta gli elementi copiati.
