"""Benchmark the PacOS /virtual projection from PyTerm."""
import argparse
import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import stat
import sys
import time
from uuid import uuid4

try:
    from pyterm_host import set_cooperative_interrupt
except ImportError:
    set_cooperative_interrupt = None


ROOTS = (Path("/virtual/work"), Path("/virtual/documenti"))
SAMPLES = (
    ("piccolo", 4_000, "4 kB"),
    ("medio", 40_000, "40 kB"),
    ("grande", 400_000, "400 kB"),
    ("molto-grande", 4_000_000, "4 MB"),
    ("enorme", 40_000_000, "40 MB"),
)
BLOCK_SIZE = 128 * 1024
PAYLOAD = bytes([0xA5]) * BLOCK_SIZE
CSI = "\x1b["


@dataclass
class Branch:
    path: Path
    total: int
    completed: int = 0
    reads: int = 0
    writes: int = 0
    fraction: float = 0
    started: float | None = None
    ended: float | None = None

    @property
    def progress(self):
        return self.completed + self.fraction

    def rates(self, now):
        elapsed = (self.ended or now) - self.started if self.started is not None else 0
        counts = (self.reads, self.writes, self.completed)
        return tuple(count / elapsed if elapsed > 0 else 0 for count in counts)


class Dashboard:
    def __init__(self, branches, iterations):
        self.branches = branches
        self.iterations = iterations
        self.ansi = "pyterm" in sys.modules or sys.stdout.isatty()
        self.status = "Preparazione dei rami VFS…"
        self.last_draw = float("-inf")

    def __enter__(self):
        if self.ansi:
            print(CSI + "?1049h" + CSI + "?25l", end="", flush=True)
        if set_cooperative_interrupt is not None:
            self.previous_interrupt = set_cooperative_interrupt(True)
        return self

    def __exit__(self, *exc):
        try:
            if self.ansi:
                print(CSI + "0m" + CSI + "?1049l" + CSI + "?25h", end="", flush=True)
        finally:
            if set_cooperative_interrupt is not None:
                set_cooperative_interrupt(self.previous_interrupt)

    def lines(self, columns, now):
        def progress(label, value, total):
            ratio = value / total
            percentage = f"{ratio * 100:6.2f}%"
            width = max(1, min(27, columns - len(label) - len(percentage) - 5))
            filled = int(width * ratio)
            return f"{label} [{'#' * filled}{'-' * (width - filled)}] {percentage}"

        total = sum(branch.total for branch in self.branches)
        completed = sum(branch.progress for branch in self.branches)
        yield f"VFS Speed · {self.iterations} ripetizioni per ramo"
        yield progress("Totale", completed, total)
        for branch in self.branches:
            read, write, operations = branch.rates(now)
            yield progress("/" + branch.path.name, branch.progress, branch.total)
            yield f"  Letture/s {read:.1f}  Scritture/s {write:.1f}"
            yield f"  Operazioni/s {operations:.1f}"
        yield self.status

    def draw(self, *, force=False, yield_to_terminal=True):
        now = time.perf_counter()
        if not self.ansi or (not force and now - self.last_draw < 0.2):
            return
        self.last_draw = now
        columns = max(1, shutil.get_terminal_size((64, 24)).columns - 1)
        frame = "\n".join(line[:columns] for line in self.lines(columns, now))
        print(CSI + "H" + CSI + "2J" + frame, end="", flush=True)
        if yield_to_terminal:
            # PyTerm's sleep lets the terminal draw and process Stop or Ctrl+C.
            time.sleep(0)

    @contextmanager
    def measure(self, branch, label, kind=None):
        self.status = label
        branch.fraction = 0
        self.draw()
        yield
        branch.completed += 1
        branch.reads += kind == "read"
        branch.writes += kind == "write"
        branch.fraction = 0

    def transfer(self, branch, done, size):
        branch.fraction = min(done / size, 0.99)
        self.draw()


@contextmanager
def remember(samples, path, remove):
    # A running request can commit before an interruption reaches Python.
    samples[path] = remove
    try:
        yield
    except FileExistsError:
        del samples[path]
        raise


def write_sample(path, size, progress):
    with path.open("xb", buffering=BLOCK_SIZE) as file:
        for offset in range(0, size, BLOCK_SIZE):
            block = PAYLOAD[:min(size - offset, BLOCK_SIZE)]
            file.write(block)
            progress(offset + len(block))


def read_sample(path, size, progress):
    received = 0
    with path.open("rb", buffering=BLOCK_SIZE) as file:
        while block := file.read(BLOCK_SIZE):
            received += len(block)
            progress(received)
    if received != size:
        raise OSError(f"Lettura incompleta di {path}")


def run_branch(dashboard, branch, root, samples):
    with remember(samples, root, root.rmdir):
        root.mkdir()
    folder = root / "campione"

    branch.started = time.perf_counter()
    try:
        for trial in range(1, dashboard.iterations + 1):
            label = f"/{branch.path.name} {trial}/{dashboard.iterations}"
            with dashboard.measure(branch, label + " · Creazione cartella"):
                with remember(samples, folder, folder.rmdir):
                    folder.mkdir()
            for name, size, size_label in SAMPLES:
                path = folder / (name + ".bin")

                def progress(done):
                    dashboard.transfer(branch, done, size)

                with dashboard.measure(branch, f"{label} · Scrittura {size_label}", "write"):
                    with remember(samples, path, path.unlink):
                        write_sample(path, size, progress)
                with dashboard.measure(branch, f"{label} · Metadati {size_label}"):
                    info = path.stat()
                    if not stat.S_ISREG(info.st_mode) or info.st_size != size:
                        raise OSError(f"Dimensione inattesa per {path}")
                with dashboard.measure(branch, f"{label} · Elenco {size_label}"):
                    if path.name not in os.listdir(folder):
                        raise OSError(f"File assente dall’elenco: {path}")
                with dashboard.measure(branch, f"{label} · Lettura {size_label}", "read"):
                    read_sample(path, size, progress)
                with dashboard.measure(branch, f"{label} · Cancellazione file"):
                    path.unlink()
                    del samples[path]
            with dashboard.measure(branch, label + " · Cancellazione cartella"):
                folder.rmdir()
                del samples[folder]
    finally:
        branch.ended = time.perf_counter()
        branch.fraction = 0


def benchmark(iterations):
    total = iterations * (2 + 5 * len(SAMPLES))
    branches = [Branch(root, total) for root in ROOTS]
    name = ".pacfs-speed-" + uuid4().hex
    dashboard = Dashboard(branches, iterations)
    samples = {}
    failed = []
    outcome, failure = "Completato", None
    with dashboard:
        try:
            dashboard.draw(force=True)
            for branch in branches:
                dashboard.status = f"Verifica di {branch.path}…"
                if not branch.path.is_dir():
                    raise OSError(f"{branch.path} non è disponibile. Controlla la radice dell’export.")
            for branch in branches:
                dashboard.status = f"Preparazione di {branch.path}…"
                run_branch(dashboard, branch, branch.path / name, samples)
        except (KeyboardInterrupt, asyncio.CancelledError):
            outcome = "Interrotto"
        except Exception as error:
            outcome = "Errore"
            failure = f"{dashboard.status} · {error}"
        finally:
            dashboard.status = "Rimozione delle cartelle del test…"
            dashboard.draw(force=True, yield_to_terminal=False)
            for path, remove in reversed(samples.items()):
                try:
                    remove()
                except FileNotFoundError:
                    pass
                except OSError:
                    failed.append(path)

    if failed:
        dashboard.status = "Pulizia incompleta · " + ", ".join(map(str, failed))
    else:
        dashboard.status = outcome + " · cartelle del test rimosse."
    print("\n".join(dashboard.lines(64, time.perf_counter())))
    if failure:
        print(failure, file=sys.stderr)
    return 1 if failed or failure else 130 if outcome == "Interrotto" else 0


def positive_integer(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("indica un numero intero positivo")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description="Misura i rami /virtual/work e /virtual/documenti.")
    parser.add_argument("-n", "--iterations", type=positive_integer, default=20, metavar="N",
                        help="ripetizioni per ramo (default: %(default)s)")
    return benchmark(parser.parse_args(argv).iterations)


if __name__ == "__main__":
    raise SystemExit(main())
