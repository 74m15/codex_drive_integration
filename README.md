# pacfs

`pacfs` è un filesystem virtuale asincrono che riunisce directory locali,
storage del browser e cartelle cloud in una foresta di mount. Un export della
foresta può essere usato da altri worker o da nodi esterni tramite JSON-RPC.

```sh
python -m pip install .
python -m examples.workspace
```

```python
from pacfs import VFS
from pacfs.backends.local import LocalBackend

async def read_config(directory):
    fs = VFS()
    fs.mount("/pc", LocalBackend(directory), read_only=True)
    return await fs.read("/pc/config.json")
```

- [Introduzione e guida rapida](docs/introduzione.md)
- [Architettura, backend e concorrenza](docs/architettura.md)
- [Tutorial per browser, relay e MicroPython](docs/tutorial.md)
- [Contratto RPC e sviluppo di nuovi backend](docs/rpc.md)
- [Google Drive e OneDrive](docs/drive.md)
- [Esempi eseguibili](examples/README.md)

I client Drive sono disponibili in `pacfs.drive`. Gli import Python
`drive_integration` rimangono compatibili. Il nome della distribuzione è `pacfs`.

```sh
python -m unittest discover -s tests -v
```
