# Desktop web pacfs

Il desktop è un esempio di integrazione tra un VFS condiviso e un'applicazione
in iframe. Una pagina principale avvia il worker VFS, gestisce le impostazioni
e apre le finestre PyTerm in WinBox. Prima di mostrare il prompt, il worker
Python di ogni terminale proietta sotto `/virtual` l'export assegnato dalla
pagina padre. [PyTerm](https://github.com/74m15/pyscript-python-terminal) · [WinBox](https://nextapps-de.github.io/winbox/)

- [Preparazione e avvio](#preparazione-e-avvio)
- [Uso del desktop](#uso-del-desktop)
- [Configurazione del VFS](#configurazione-del-vfs)
- [Google Drive e OneDrive](#google-drive-e-onedrive)
- [Struttura dell'esempio](#struttura-dellesempio)
- [Risoluzione dei problemi](#risoluzione-dei-problemi)
- [Aggiungere icone e programmi](estensione.md)

## Preparazione e avvio

Servono Python con `pip`, Git e un browser con supporto JSPI per il profilo
HTTP statico. Per il primo avvio, la preparazione deve poter raggiungere
GitHub e jsDelivr. Il browser carica Pyodide 314.0.7 da jsDelivr per
impostazione predefinita.

Dalla radice del repository:

```sh
python -m examples.desktop.prepare
python -m http.server 8766 --bind 127.0.0.1
```

Apri `http://127.0.0.1:8766/examples/desktop/`. Mantieni l'origine esatta
usata dal browser, soprattutto se configuri OAuth o vuoi ritrovare le
preferenze e i dati IndexedDB. Cambiare porta oppure passare da
`127.0.0.1` a `localhost` cambia l'origine.

[prepare.py](prepare.py) scarica una revisione fissata di PyTerm e applica
l'adattamento per il desktop alla copia generata in `dist/desktop/pyterm/`.
Scarica inoltre WinBox, Tailwind e Lucide in `dist/desktop/vendor/`,
verificando i checksum dichiarati nello script. Puoi riusare un checkout
locale pulito alla stessa revisione con
`python -m examples.desktop.prepare --terminal-checkout /percorso/PyTerm`.
Lo stesso comando costruisce e verifica la wheel di `pacfs` in `dist/`.
Il desktop ne legge il nome da `dist/desktop/build.json`. Tieni le
personalizzazioni in `examples/desktop/`, perché la preparazione può
riscrivere i file generati.

| Query della pagina desktop | Uso |
| --- | --- |
| `?pyodide=/percorso/pyodide.mjs` | Carica una distribuzione Pyodide ospitata da te. Mantieni i file del runtime e il catalogo dei pacchetti della stessa versione. |
| `?wheel=/percorso/pacfs-0.1.0-py3-none-any.whl` | Carica una wheel alternativa di `pacfs`. Usa moduli JavaScript compatibili con quella wheel. |

### Profili browser

| Profilo | Avvio | Accesso a `/virtual` |
| --- | --- | --- |
| Server HTTP statico | `python -m http.server 8766 --bind 127.0.0.1` | Adapter Python con JSPI su `MessagePort`. |
| Server con isolamento cross-origin | `python -m examples.service.serve --isolated` | Mount Emscripten quando il worker può usare memoria condivisa. |

`pacfs` sceglie la modalità in base alle capacità del worker. Usa il
profilo statico come punto di partenza per il login con popup. Le policy
di isolamento possono influire sulla comunicazione con la finestra OAuth.
La [guida al servizio VFS](../../docs/servizio-vfs.md#worker-pyodide-con-mount-trasparente)
descrive requisiti e limiti delle due modalità.

## Uso del desktop

Le icone **Terminale** e **Impostazioni** si aprono con un clic o un tocco.
Restano fisse e seguono l'ordine verticale per colonna. Ogni clic su
**Terminale** apre una nuova finestra numerata. **Impostazioni** porta in
primo piano la propria finestra se è già aperta.

### Sfondo

Apri **Impostazioni → Sfondo** e scegli **Tramonto sul mare**, **Alba sulla
costa**, un URL HTTP(S) oppure **Solo colore**. La palette offre 16 colori.
Quando usi un'immagine, il colore rimane visibile nelle aree che l'immagine
non copre.

| Adattamento | Risultato |
| --- | --- |
| Dimensioni originali | Mostra l'immagine centrata alla scala originale. |
| Copri il desktop | Riempie tutta l'area, con possibile ritaglio. |
| Mostra tutta l’immagine | Adatta l'immagine all'area preservando tutta l'inquadratura. |
| Ripeti | Ripete l'immagine alla scala originale. |

Una modifica allo sfondo si applica subito. Il browser deve poter caricare
l'URL personalizzato, anche secondo le policy del profilo scelto.

### Terminale

Per provare l'accesso al VFS, apri **Terminale** e scrivi un file sul mount
IndexedDB predefinito.

```python
import os
from pathlib import Path

os.chdir("/virtual/documenti")
path = Path("prova.txt")
path.write_text("Ciao dal desktop", encoding="utf-8")
path.read_text(encoding="utf-8")
```

Apri un secondo terminale e leggi `/virtual/documenti/prova.txt`. Ogni
finestra ha il proprio interprete e la propria directory corrente. Le
finestre accedono al VFS condiviso tramite i rispettivi export.

Il codice può continuare a usare i percorsi interni di PyTerm, come
`/storage/browser`. I percorsi sotto `/virtual` passano invece al servizio
del desktop. Dopo `os.chdir()` i percorsi relativi usano la directory
scelta. Per vedere dove ti trovi usa `os.getcwd()`.

## Configurazione del VFS

Apri **Impostazioni → Servizio VFS**. All'avvio sono configurati `/work`
in memoria e `/documenti` su IndexedDB pubblico. Da qui puoi avviare o
arrestare il servizio, vedere i mount, aggiungerne uno o rimuoverlo. Per
un nuovo mount scegli un backend e un percorso assoluto come `/archivio`.
L'opzione **Sola lettura** vale per quel mount.

| Backend | Dato da fornire | Persistenza |
| --- | --- | --- |
| Memoria del worker | Il percorso VFS | I contenuti vivono fino all'arresto del worker. |
| IndexedDB pubblico | Nome database facoltativo | Stessa origine e partizione di storage. |
| IndexedDB privato | Nome database facoltativo | Namespace legato al tab. Il desktop usa Web Locks, dove disponibili, per separare schede aperte che ereditano lo stesso ID. |
| Cartella del PC | Cartella selezionata tramite il browser | I dati restano sul PC. Dopo il reload occorre selezionare di nuovo la cartella. |
| Google Drive o OneDrive | ID cartella facoltativo e login SSO | I dati vivono presso il provider. Senza ID si monta la radice dell'utente. |

Per limitare il terminale a un sottoalbero, imposta **Accesso del terminale**
prima di aprire la finestra. Per esempio, con radice `/documenti`, il file
del primo esempio si vede come `/virtual/prova.txt`. Con **Sola lettura**
attivo, anche i mount scrivibili sono esposti al terminale in lettura.
Le modifiche all'accesso si applicano alle nuove connessioni. Per applicarle
a una finestra aperta, chiudila e riaprila.

Chiudere una finestra rilascia la sua connessione dati e il suo export.
Arrestare il servizio chiude tutti i terminali e interrompe l'accesso ai
mount. Puoi riavviare il VFS dalle impostazioni o aprendo un terminale.
Uno smontaggio può fallire con `EBUSY` se un'operazione o un file aperto
usa il mount. La documentazione del servizio descrive la visibilità delle
scritture e il commit alla chiusura del file. [Gestione del servizio](../../docs/servizio-vfs.md#gestione-del-servizio)

Il desktop salva sfondo, mount configurati e accesso del terminale nelle
preferenze della stessa origine. Salva il nome del database IndexedDB,
non i contenuti. Gli handle delle cartelle del PC durano nell'istanza
corrente del desktop.

## Google Drive e OneDrive

Modifica [sso.json](sso.json) con gli ID client OAuth pubblici. I valori vuoti
lasciano il provider da configurare. Per Google registra l'origine esatta,
per esempio `http://127.0.0.1:8766`. Per Microsoft configura una piattaforma
**Single-page application (SPA)** con questo redirect, oppure imposta
`microsoft.redirect_uri`:

```text
http://127.0.0.1:8766/dist/desktop/pyterm/auth/redirect.html
```

Nelle impostazioni seleziona il provider e indica il percorso VFS e, se
serve, l'ID della cartella. Per un mount in sola lettura il desktop richiede
gli scope `drive.readonly` o `Files.Read`. Per la scrittura richiede
`drive` o `Files.ReadWrite`. Il login inizia durante l'aggiunta del mount.
Per un mount ripristinato dal browser può iniziare al primo accesso.

Il desktop riusa gli handler JavaScript di PyTerm nella pagina padre e
chiama `pyterm.sso.aaccess_token()` da un worker di autenticazione separato.
Anche `pyterm.sso` nel REPL usa la stessa sessione. Il provider può così
rispondere mentre il worker del terminale attende un'I/O del VFS. I token
vengono gestiti dal flusso SSO del provider e restano fuori dalle preferenze
del desktop. [Guida SSO di PyTerm](https://github.com/74m15/pyscript-python-terminal/blob/f6f6949e7665f4198a5aa9d9e8107b506afbd11e/doc/sso.md)

## Struttura dell'esempio

| File | Responsabilità |
| --- | --- |
| [index.html](index.html) | Icone, schede di configurazione e dialogo OAuth. |
| [desktop.css](desktop.css) | Aspetto del desktop, griglia delle icone e stile delle finestre. |
| [desktop.mjs](desktop.mjs) | Avvio del servizio, preferenze, mount, finestre e connessione con l'iframe. |
| [terminal-bridge.mjs](terminal-bridge.mjs) | Richiede al desktop una porta dati e una porta SSO quando PyTerm avvia o riavvia Python. |
| [auth.mjs](auth.mjs) e [auth-worker.mjs](auth-worker.mjs) | Sessione OAuth della pagina e accesso ai token da `pyterm.sso`. |
| [prepare.py](prepare.py) | Prepara la copia integrata di PyTerm e gli asset di terze parti. |

Il padre convalida l'origine e la finestra che richiede la connessione.
L'iframe riceve solo le porte del proprio export e del servizio SSO. La
porta di amministrazione resta nella pagina padre. [Estendere il desktop](estensione.md)

## Risoluzione dei problemi

| Sintomo | Verifica |
| --- | --- |
| Il desktop chiede di preparare gli asset | Esegui `python -m examples.desktop.prepare` prima di caricare la pagina. |
| La risposta della wheel è HTML o il download risponde 404 | Controlla il percorso indicato nel messaggio. Servi `dist/` come file statici dalla radice del repository e, se presente, verifica il parametro `?wheel=`. Un server con fallback verso `index.html` deve escludere i percorsi degli asset. |
| La wheel è corrotta | Riesegui `python -m examples.desktop.prepare` e ricarica la pagina. Per una wheel personalizzata ricostruisci e sostituisci il file servito. |
| L'indicatore rimane su avvio o il terminale segnala un errore di inizializzazione | Controlla che il server parta dalla radice del repository e che wheel, runtime e worker siano raggiungibili. |
| Il terminale segnala che l'I/O proiettato richiede JSPI | Usa un browser compatibile o il profilo isolato con un worker che possa usare memoria condivisa. |
| Un URL di sfondo non si carica | Verifica che restituisca un'immagine HTTP(S) raggiungibile dal browser. Se usi il profilo isolato, verifica anche le policy della risorsa. |
| Il selettore della cartella PC non si apre | Usa un browser che esponga `showDirectoryPicker()` su localhost o HTTPS. |
| Google o Microsoft risultano non configurati | Controlla il relativo `client_id` in `examples/desktop/sso.json`. |
| Il provider rifiuta il popup o il redirect | Controlla origine, URI registrata, autorizzazione ai popup e profilo d'isolamento. |
| Il terminale vede ancora la radice precedente | Apri una nuova finestra per ottenere un nuovo export. |
