# Protocollo RPC ed estensioni

Un `Server(backend, export_id)` espone le operazioni `fs.stat`, `fs.list`,
`fs.read`, `fs.write`, `fs.mkdir`, `fs.remove` e `fs.rename`. Il trasporto
invoca `dispatch(request)` e restituisce la risposta JSON-RPC. Sono
supportate richieste singole con ID stringa e parametri per nome.

```json
{"jsonrpc":"2.0","id":"1","method":"fs.write","params":{"path":"/shared/a.txt","data_b64":"Y2lhbw==","create_only":true,"mutation_id":"write-a-unique-id"}}
```

`fs.read` restituisce un oggetto `{"data_b64": "..."}`. `fs.write` restituisce
i metadati del file. La versione viaggia in `version`, i percorsi di rename
in `source` e `target`. Gli errori del filesystem trasportano un tipo in
`error.data.kind`. La proprietà `route` è riservata agli inoltri tra export.
Il percorso rapido accetta fino a 16 MiB per messaggio. I client passano
automaticamente ai blocchi per i file più grandi. I blocchi usano Base64
sugli stessi canali e hanno una dimensione negoziata, 1 MiB per default.
Il limite per i messaggi WebSocket resta separato.

## File grandi

```python
await fs.write_from("/shared/archivio.zip", "archivio.zip", create_only=True)
await fs.read_into("/shared/archivio.zip", "copia.zip")
```

`write_from` e `read_into` accettano percorsi o stream binari aperti. Gli
stream aperti restano a carico del chiamante. Se la destinazione è un
percorso, la copia locale viene sostituita solo dopo il download riuscito.
`on_progress` accetta un callback asincrono con `operation`, `completed` e
`total`. Il totale è disponibile a trasferimento terminato.

`read` e `write` continuano ad accettare o restituire byte in memoria.
`copy_file` usa i blocchi per i backend che li supportano. JavaScript espone
`Peer.readFile`, `Peer.writeFile` e l'iteratore asincrono `Peer.readChunks`.
Il client MicroPython espone anche `read_into` e `write_from` per stream aperti.

La sessione usa `open_read` e `read_chunk`, oppure `open_write`, `write_chunk`
e `finish_write`. Gli offset sono espressi in byte. Il backend pubblica il file
solo su `finish_write`. Il server Python usa file temporanei e verifica
dimensione e SHA-256 quando fornito. Il backend JavaScript usa Blob e verifica
dimensione e replay dei blocchi. I backend senza implementazione streaming, come
l'adattatore Drive, possono ancora assemblare il file intero. Il filesystem
Emscripten può mantenere anche i temporanei nella memoria del runtime.

Per riprendere un upload sullo stesso server Python, usa un nuovo collegamento
se serve e ripeti `RemoteBackend.write` con gli stessi byte e lo stesso
`mutation_id`, oppure `RemoteBackend.write_chunks` con lo stesso
`transfer_id` e la sorgente riaperta dall'inizio. Il client rilegge il prefisso
per il checksum e invia solo gli offset mancanti. Lo stesso ID permette di
recuperare l'esito di un completamento la cui risposta è andata persa,
finché la sessione è disponibile. Una nuova chiamata di download riparte
dall'inizio.

Il server Python configura la dimensione dei blocchi con `chunk_size`, il
limite di un upload a blocchi con `max_transfer_bytes` (1 GiB di default)
e le sessioni con `max_transfers` (32) e `transfer_ttl` (600 secondi).
Le sessioni scadute vengono rimosse alla richiesta successiva. Il relay non
conserva sessioni o contenuti dopo il riavvio del proprietario.

Per le mutazioni, il server Python accetta facoltativamente `mutation_id`.
Dopo una disconnessione, ripeti lo stesso metodo, parametri e chiave su un
nuovo collegamento allo stesso server. Le ultime 256 mutazioni per export
sono memorizzate in RAM, comprese quelle in corso. Una chiave riusata con
parametri diversi dà errore. Una richiesta oltre questa finestra o dopo un
riavvio richiede una verifica applicativa tramite `stat` o versione.
L’ID JSON-RPC correla una singola risposta. Il relay non ritenta automaticamente
le mutazioni e, in caso di perdita del proprietario, segnala esito sconosciuto.

### Trasporti

`RemoteBackend(exchange)` usa qualsiasi funzione asincrona che scambia
dizionari di richiesta e risposta. `remote_from_js(peer)` collega Pyodide
a un `Peer` su `MessagePort` o WebSocket. Il relay di esempio supporta un
proprietario e più client con token distinti per ruolo. Tutti i client
autenticati vedono lo stesso export. Crea export dedicati quando cambiano
i permessi. Il token del relay autorizza operazioni sulla foresta e va tenuto
distinto dagli access token Drive, che restano sul proprietario.

### Nuovo backend

Implementa il protocollo `pacfs.backends.Backend` e registra l’istanza con
`fs.mount("/destinazione", backend, root="/subtree")`. Il backend riceve
percorsi assoluti relativi al proprio namespace e deve impedire accessi
fuori dalla radice assegnata. Restituisce `Entry` e usa `ConflictError`
per versioni superate. Se una garanzia, per esempio pulizia atomica o scrittura
condizionale, non è disponibile, segnala `NotImplementedError` oppure esponi
il backend in sola lettura. Per WebDAV la verifica iniziale riguarderebbe
`PROPFIND`, trasferimenti HTTP e precondizioni su ETag del server scelto.
