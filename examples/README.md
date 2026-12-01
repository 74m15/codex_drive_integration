# Esempi pacfs

| Scenario | Esempio |
| --- | --- |
| Gestire una foresta con una shell interattiva | `python -m examples.shell`, vedi il [tutorial](../docs/tutorial.md#shell-interattiva) |
| Amministrare il VFS dalla shell browser e provare il mount Pyodide | [App shell](service/index.html), avvio descritto nella [guida](../docs/servizio-vfs.md) |
| Usare PyTerm in un desktop con WinBox, sfondo configurabile e VFS condiviso | [Uso](desktop/README.md) · [Estensioni](desktop/estensione.md) |
| Usare `open` su uno snapshot locale e pubblicare le modifiche | `python -m examples.workspace` |
| Montare cartelle Google Drive e OneDrive | `python -m examples.drive_mounts` con i token descritti nella [guida Drive](../docs/drive.md) |
| Trasferire My Drive nella cartella Google di OneDrive | `python -m examples.transfer_my_drive` |
| Usare Emscripten, IndexedDB e PC con main thread e due worker | [Esempio browser](browser/index.html), da avviare come indicato nel [tutorial](../docs/tutorial.md) |
| Esporre una foresta a un altro browser o nodo | `python -m examples.relay`, vedi [tutorial](../docs/tutorial.md) |
| Collegare MicroPython a un adapter RPC | [Client MicroPython](micropython_client.py), vedi [tutorial](../docs/tutorial.md) |
