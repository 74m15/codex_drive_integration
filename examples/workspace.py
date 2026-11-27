"""Run with python -m examples.workspace."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from pacfs import VFS
from pacfs.backends.local import LocalBackend
from pacfs.workspace import Workspace


async def main():
    with TemporaryDirectory() as source, TemporaryDirectory() as staged:
        forest = VFS()
        forest.mount("/pc", LocalBackend(source))
        await forest.write("/pc/notes.txt", b"contents\n", create_only=True)
        workspace = await Workspace.checkout(forest, "/pc", staged)

        # Ordinary Python filesystem code can operate on the staged directory.
        with (Path(staged) / "notes.txt").open("a", encoding="utf-8") as output:
            output.write("edited locally\n")
        print(await workspace.publish())
        print((await forest.read("/pc/notes.txt")).decode(), end="")


if __name__ == "__main__":
    asyncio.run(main())
