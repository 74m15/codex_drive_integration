# Estendere il desktop pacfs

Un'**icona del desktop** apre una finestra. Un **programma PyTerm** è uno
script Python eseguito dentro la finestra del terminale. Puoi aggiungere
programmi senza modificare le icone, usare un'icona per aprire un programma
specifico o aprire una finestra indipendente.

I passaggi seguenti si applicano ai sorgenti in `examples/desktop/`.
I file generati in `dist/desktop/` vengono ricreati da
`python -m examples.desktop.prepare`. [Avviare il desktop](README.md#preparazione-e-avvio)

## 1. Creare un programma Python con accesso al VFS

Crea `examples/desktop/programmi/note.py`. Questo programma usa
`pyterm.App` per il prompt e `pathlib` per scrivere nel mount IndexedDB
predefinito. Il comando `salva` crea o sostituisce la nota, mentre
`leggi` la mostra.

```python
from pathlib import Path

import pyterm

note = Path("/virtual/documenti/nota.txt")
app = pyterm.App("note", intro="Usa salva, leggi ed exit.")


@app.command
def salva(*parole):
    "Salva il testo nella nota."
    if not parole:
        return "Uso: salva TESTO"
    try:
        note.write_text(" ".join(parole), encoding="utf-8")
    except OSError as error:
        return f"Impossibile salvare la nota: {error}"
    return "Nota salvata."


@app.command
def leggi():
    "Mostra il testo della nota."
    try:
        return note.read_text(encoding="utf-8")
    except FileNotFoundError:
        return "La nota non esiste ancora."


app.run()
```

L'esempio presume che il terminale esponga la radice della foresta. Se
l'export ha radice `/documenti`, usa `/virtual/nota.txt`. Con un export
in sola lettura, `leggi` funziona per i file esistenti e `salva` riporta
il rifiuto della scrittura.

## 2. Pubblicare il programma nel catalogo PyTerm

Crea `examples/desktop/programmi/index.json` accanto a `note.py`:

```json
{
  "programs": [
    {
      "id": "note",
      "file": "note.py",
      "title": "Note VFS",
      "description": "Legge e salva una nota nel VFS del desktop.",
      "onexit": "continue"
    }
  ]
}
```

Usa un `id` univoco. `file` è relativo alla directory dell'indice.
`requires` può indicare i pacchetti PyPI da installare prima
dell'esecuzione, purché compatibili con Pyodide. Per esempio,
`"requires": ["pyfiglet"]`. Le librerie Python contenute nel catalogo si
dichiarano con `libraries` nell'indice e `uses` nel programma.
`"onexit": "continue"` riporta al REPL. `"onexit": "stop"` arresta Python
e lascia disponibile il riavvio. [Riferimento ai cataloghi PyTerm](https://github.com/74m15/pyscript-python-terminal/blob/f6f6949e7665f4198a5aa9d9e8107b506afbd11e/doc/custom-programs.md#adding-a-program-to-the-programs-menu)

Nel terminale apri **Programs → Load programs from URL…** e inserisci
`http://127.0.0.1:8766/examples/desktop/programmi/index.json`. Poi scegli
**Note VFS** dal menu o esegui `run("note")`. Puoi anche caricare il catalogo
dal prompt:

```python
from pyterm import programs

programs.load("http://127.0.0.1:8766/examples/desktop/programmi/index.json")
run("note")
```

Caricare un catalogo seleziona quell'elenco al posto del catalogo corrente.
Per mantenere più programmi nello stesso menu, aggiungili allo stesso
`index.json`. PyTerm supporta anche `run("/virtual/documenti/script.py")`
per uno script già presente nel VFS, senza passare dal catalogo.

Prova `salva acquista il pane`, poi `leggi` e `exit`. Chiudi e riapri
la finestra, ricarica il catalogo e verifica che la nota sia ancora
leggibile da IndexedDB. Un catalogo caricato da un'altra origine richiede
CORS e PyTerm può chiedere conferma prima di avviarne automaticamente un
programma.

## 3. Aggiungere un'icona che avvia Note VFS

In [index.html](index.html), dentro `<nav class="launchers">`, aggiungi un
pulsante dopo le icone esistenti. Usa le classi del desktop per mantenere
dimensioni, ordine e comportamento da tastiera e touch.

```html
<button class="launcher" id="open-notes" type="button">
  <span class="app-icon terminal-icon" aria-hidden="true">N</span>
  <span class="app-name">Note VFS</span>
</button>
```

La griglia in [desktop.css](desktop.css) assegna le righe fisse della
colonna. Il nuovo pulsante apre la colonna seguente quando la prima è piena.

In [desktop.mjs](desktop.mjs), estendi la firma di `terminal()` in modo
che accetti un catalogo, un programma, una didascalia e il pulsante da
usare per l'icona nella barra. All'inizio della funzione usa:

```javascript
function terminal({
  catalog,
  program,
  title = "Terminale",
  launcher = terminalLauncher,
} = {}) {
  // Mantieni qui la creazione dell'iframe, di view e di WinBox.
}
```

Usa `title + " " + number` come primo argomento di `windowOptions()` e
passa `launcher` a `taskbar.open()`. Alla fine di `terminal()`,
sostituisci l'assegnazione a `frame.src` con:

```javascript
const url = new URL("index.html", terminalURL);
url.searchParams.set("pacfs", "1");
if (catalog) url.searchParams.set("programs", catalog);
if (program) url.searchParams.set("program", program);
frame.src = url.href;
```

Nel ramo finale che registra i click quando WinBox è disponibile, usa:

```javascript
taskbar.bindLauncher(terminalLauncher, () => terminal());

const notes = document.querySelector("#open-notes");
taskbar.bindLauncher(notes, () => terminal({
  catalog: new URL("./programmi/index.json", import.meta.url).href,
  program: "note",
  title: "Note VFS",
  launcher: notes,
}));
```

Il parametro `pacfs=1` attiva il collegamento al desktop. `programs`
indica l'elenco, mentre `program` indica quale voce avviare quando Python è
pronto. PyTerm mostra quindi il prompt `note>` già collegato a
`/virtual`.

L'icona apre una nuova finestra PyTerm per Note VFS. Puoi anche lanciarlo
dal menu **Programs** di una finestra esistente.

## 4. Aprire una finestra indipendente

Per aggiungere un'app senza Python, usa lo stesso schema del pulsante
`launcher` e registralo con `taskbar.bindLauncher()`. La registrazione
aggiunge l'icona e il nome al menu PacOS. Apri la finestra con
`taskbar.open()` per ottenere il pulsante della finestra nella barra e
ripristinare il focus quando viene selezionato:

```javascript
let aboutWindow;

function openAbout(launcher) {
  if (aboutWindow) { aboutWindow.focus(); return; }
  const panel = document.createElement("section");
  panel.className = "settings";
  panel.tabIndex = -1;
  const text = document.createElement("p");
  text.textContent = "Questo desktop usa pacfs per condividere i file.";
  panel.append(text);

  aboutWindow = taskbar.open(windowOptions("Informazioni", panel, 420, 230), {
    launcher,
    focus() { panel.focus(); },
    onclose() {
      aboutWindow = null;
    },
  });
}
```

Se il nuovo pulsante ha ID `open-about`, aggiungi queste righe allo
stesso ramo di inizializzazione usato da **Terminale** e **Impostazioni**:

```javascript
const about = document.querySelector("#open-about");
taskbar.bindLauncher(about, () => openAbout(about));
```

Per una pagina web usa un iframe con un `title` descrittivo e passalo come
nodo a `windowOptions()`. Mantieni una variabile e una callback di
chiusura separate per ogni applicazione. Le finestre che lavorano soltanto
con il DOM possono usare questa integrazione direttamente.

### Connettere una nuova app al VFS

Per un'app che deve accedere ai file, il desktop crea un export con una
radice e permessi minimi, quindi ottiene una nuova porta con
`admin.connect(nomeExport)`. Invia la porta dati all'iframe tramite
`postMessage` con origine esatta, dopo aver verificato origine e
`contentWindow` del mittente. Nella pagina o nel suo worker usa `Peer`
per l'I/O asincrono oppure proietta la porta in Pyodide dalla stessa
origine con `mountProjection()`. Alla chiusura chiama
`admin.disconnect(connection.id)` e revoca l'export se è dedicato
all'app. La porta amministrativa rimane nella pagina padre.
[Configurare gli export e i worker client](../../docs/servizio-vfs.md#creare-e-consegnare-un-export)

Il desktop registra ogni terminale per `contentWindow`. Il listener
seleziona la finestra dal mittente, verifica l'origine e associa l'export
alla sessione di quella finestra. [Bridge di PyTerm](terminal-bridge.mjs)
