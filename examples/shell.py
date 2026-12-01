"""Interactive shell for a pacfs forest. Run with python -m examples.shell."""

import argparse
import asyncio
import codecs
from fnmatch import fnmatchcase
import json
from pathlib import Path
import shlex
import sys
from tempfile import TemporaryDirectory

from pacfs.backends.local import LocalBackend
from pacfs.drive import DriveError
from pacfs.paths import absolute, segments, within
from pacfs.service import VFSService
from pacfs.service.browser import Admin


class CommandParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


class Shell:
    def __init__(self, fs=None, *, cwd="/", admin=None, read_line=None):
        self.service = VFSService() if fs is None else None
        self.fs = self.service.vfs if self.service is not None else fs
        self.admin = Admin(self.service) if self.service is not None else admin
        self.read_line = read_line
        self.cwd = "/"
        self.cwd = self.path(cwd)
        self.mounts = {}
        self.parser = self._commands()

    def path(self, value):
        """Resolve shell paths lexically inside the VFS root."""
        parts = [] if value.startswith("/") else list(segments(self.cwd))
        for part in value.split("/"):
            if part == "..":
                if parts:
                    parts.pop()
            elif part and part != ".":
                parts.append(part)
        path = absolute(parts)
        segments(path)
        return path

    def mount_local(self, path, directory, *, read_only=False):
        path = self.path(path)
        backend = LocalBackend(directory)
        if self.service is None:
            self.fs.mount(path, backend, read_only=read_only)
        else:
            name = "local:" + path
            self.service.register_backend(name, backend)
            try:
                self.service.mount(path, name, read_only=read_only)
            except Exception:
                self.service.unregister_backend(name)
                raise
        self.mounts[path] = (Path(directory).resolve(), read_only)

    def _commands(self):
        parser = CommandParser(prog="pacfs", add_help=False)
        commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

        def add(name, description, *arguments):
            command = commands.add_parser(name, help=description, description=description, add_help=False)
            command.set_defaults(handler=getattr(self, "do_" + name.replace("-", "_")))
            for argument in arguments:
                command.add_argument(argument)
            return command

        add("help", "Show available commands or syntax for one command").add_argument("topic", nargs="?")
        add("exit", "Close the shell")
        add("pwd", "Print the virtual working directory")
        add("cd", "Change the virtual working directory").add_argument("path", nargs="?", default="/")
        ls = add("ls", "List a directory or show a file")
        ls.add_argument("-l", "--long", action="store_true")
        ls.add_argument("path", nargs="?", default=".")
        add("stat", "Show metadata", "path")
        add("cat", "Write the contents of a file to stdout", "path")
        mkdir = add("mkdir", "Create a directory", "path")
        mkdir.add_argument("-p", "--parents", action="store_true")
        add("touch", "Create an empty file if it does not exist", "path")
        add("write", "Write UTF-8 text to a file, replacing existing contents", "path", "text")
        add("rm", "Remove a file", "path")
        add("rmdir", "Remove an empty directory", "path")
        cp = add("cp", "Copy a file or directory across mounts", "source", "target")
        cp.add_argument("-r", "-R", "--recursive", action="store_true")
        cp.add_argument("-f", "--force", action="store_true", help="replace an existing file")
        add("mv", "Rename or move an item within its mount", "source", "target")
        find = add("find", "List descendants within a mount")
        find.add_argument("path", nargs="?", default=".")
        find.add_argument("-name", "--name", default="*", metavar="PATTERN")
        add("du", "Sum known file sizes within a mount").add_argument("path", nargs="?", default=".")
        get = add("get", "Download a VFS file to the host filesystem", "source", "local")
        get.add_argument("-f", "--force", action="store_true", help="replace an existing local file")
        put = add("put", "Upload a local file to the VFS", "local", "target")
        put.add_argument("-f", "--force", action="store_true", help="replace an existing VFS file")
        mount = add("mount", "List local mounts or mount a local directory")
        mount.add_argument("path", nargs="?")
        mount.add_argument("local", nargs="?")
        mount.add_argument("--read-only", action="store_true")
        add("umount", "Unmount a virtual path", "path")
        if self.admin:
            add("status", "Show backends, mounts, exports and active operations")
            backend = add("backend", "Register a backend", "name")
            backend.add_argument("kind", choices=("local", "indexeddb"))
            backend.add_argument("source", nargs="?", help="local directory or database name")
            backend.add_argument("--scope", choices=("public", "private"), default="public")
            backend.add_argument("--tab-id")
            add("backend-remove", "Remove an unmounted backend", "name")
            export = add("export", "Create a scoped export", "name")
            export.add_argument("root", nargs="?", default="/")
            export.add_argument("--read-only", action="store_true")
            add("revoke", "Revoke an export and close its handles", "name")
            add("shutdown", "Stop the shared VFS service")
        self.command_parsers = commands.choices
        return parser

    async def run(self):
        """Read commands using input() until exit or EOF."""
        while True:
            try:
                prompt = f"pacfs:{self.cwd}$ "
                line = input(prompt) if self.read_line is None else await self.read_line(prompt)
                if line is None:
                    return
            except EOFError:
                print()
                return
            try:
                tokens = shlex.split(line, comments=True)
                if not tokens:
                    continue
                args = self.parser.parse_args(tokens)
                if await args.handler(args) is False:
                    return
            except (OSError, ValueError, KeyError, DriveError, RuntimeError) as error:
                print(f"pacfs: {error or type(error).__name__}", file=sys.stderr)

    async def do_help(self, args):
        if args.topic is None:
            parser = self.parser
        else:
            try:
                parser = self.command_parsers[args.topic]
            except KeyError:
                raise ValueError(f"Unknown command: {args.topic!r}") from None
        print(parser.format_help(), end="")

    async def do_exit(self, args):
        return False

    async def do_pwd(self, args):
        print(self.cwd)

    async def do_cd(self, args):
        path = self.path(args.path)
        if (await self.fs.stat(path))["kind"] != "directory":
            raise NotADirectoryError(path)
        self.cwd = path

    async def do_ls(self, args):
        path = self.path(args.path)
        entry = await self.fs.stat(path)
        entries = await self.fs.list(path) if entry["kind"] == "directory" else [entry]
        for item in sorted(entries, key=lambda value: value["name"]):
            directory = item["kind"] == "directory"
            name = item["name"] + ("/" if directory else "")
            if args.long:
                size = item["size"] if item["size"] is not None else "-"
                print(f"{'d' if directory else '-'} {size!s:>10}  {name}")
            else:
                print(name)

    async def do_stat(self, args):
        print(json.dumps(await self.fs.stat(self.path(args.path)), ensure_ascii=False, indent=2))

    async def do_cat(self, args):
        path = self.path(args.path)
        output = getattr(sys.stdout, "buffer", None)
        if output is not None:
            await self.fs.read_into(path, output)
            output.flush()
        else:
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            async for chunk in self.fs.iter_read(path):
                print(decoder.decode(chunk), end="")
            print(decoder.decode(b"", final=True), end="")

    async def do_mkdir(self, args):
        path = self.path(args.path)
        if not args.parents:
            await self.fs.mkdir(path)
            return
        parts = segments(path)
        for length in range(1, len(parts) + 1):
            component = absolute(parts[:length])
            try:
                entry = await self.fs.stat(component)
            except FileNotFoundError:
                await self.fs.mkdir(component)
            else:
                if entry["kind"] != "directory":
                    raise NotADirectoryError(component)

    async def do_touch(self, args):
        path = self.path(args.path)
        try:
            await self.fs.write(path, b"", create_only=True)
        except FileExistsError:
            if (await self.fs.stat(path))["kind"] != "file":
                raise IsADirectoryError(path)

    async def do_write(self, args):
        await self.fs.write(self.path(args.path), args.text.encode("utf-8"))

    async def _remove(self, path, *, directory):
        kind = (await self.fs.stat(path))["kind"]
        if directory and kind != "directory":
            raise NotADirectoryError(path)
        if not directory and kind == "directory":
            raise IsADirectoryError(path)
        await self.fs.remove(path)

    async def do_rm(self, args):
        await self._remove(self.path(args.path), directory=False)

    async def do_rmdir(self, args):
        path = self.path(args.path)
        if within(segments(self.cwd), segments(path)):
            raise ValueError("Cannot remove the current working directory or an ancestor")
        await self._remove(path, directory=True)

    async def _destination(self, source_name, target):
        path = self.path(target)
        try:
            entry = await self.fs.stat(path)
        except FileNotFoundError:
            return path
        if entry["kind"] == "directory":
            return absolute((*segments(path), source_name))
        return path

    async def do_cp(self, args):
        source = self.path(args.source)
        if source == "/":
            raise ValueError("Choose a source inside the VFS")
        entry = await self.fs.stat(source)
        target = await self._destination(segments(source)[-1], args.target)
        if source == target:
            raise ValueError("Source and destination are the same")
        if entry["kind"] == "directory":
            if not args.recursive:
                raise ValueError("Use cp -r to copy a directory")
            await self.fs.copy_tree(source, target)
        else:
            await self.fs.copy_file(source, target, create_only=not args.force)

    async def do_mv(self, args):
        source = self.path(args.source)
        if source == "/":
            raise ValueError("Choose a source inside the VFS")
        target = await self._destination(segments(source)[-1], args.target)
        if source == target:
            return
        await self.fs.rename(source, target)
        current, original = segments(self.cwd), segments(source)
        if within(current, original):
            self.cwd = absolute(segments(target) + current[len(original):])

    async def _walk(self, path):
        entry = await self.fs.stat(path)
        yield path, entry
        if entry["kind"] != "directory":
            return
        started = False
        try:
            async for child in self.fs.walk(path):
                started = True
                yield child
        except FileNotFoundError:
            if started:
                raise
            # A virtual directory can contain mounts without backing storage.
            for child in await self.fs.list(path):
                child_path = absolute((*segments(path), child["name"]))
                async for item in self._walk(child_path):
                    yield item

    async def do_find(self, args):
        async for path, entry in self._walk(self.path(args.path)):
            if fnmatchcase(entry["name"] or "/", args.name):
                print(path)

    async def do_du(self, args):
        path = self.path(args.path)
        size, unknown = 0, 0
        async for _, entry in self._walk(path):
            if entry["kind"] == "file":
                if entry["size"] is None:
                    unknown += 1
                else:
                    size += entry["size"]
        suffix = f" ({unknown} file sizes unknown)" if unknown else ""
        print(f"{size}\t{path}{suffix}")

    async def do_get(self, args):
        source = self.path(args.source)
        target = Path(args.local)
        if (await self.fs.stat(source))["kind"] != "file":
            raise IsADirectoryError(source)
        if target.is_dir():
            target /= segments(source)[-1]
        if not args.force and (target.exists() or target.is_symlink()):
            raise FileExistsError(target)
        transferred = await self.fs.read_into(source, target)
        print(f"{transferred} bytes")

    async def do_put(self, args):
        source = Path(args.local)
        target = await self._destination(source.name, args.target)
        entry = await self.fs.write_from(target, source, create_only=not args.force)
        print(f"{entry['size']} bytes")

    async def do_mount(self, args):
        if args.path is None and args.local is None and not args.read_only:
            if self.admin:
                status = await self.admin.request("status")
                for path, mount in sorted(status["mounts"].items()):
                    print(f"{path} <- {mount['backend']} ({'ro' if mount['read_only'] else 'rw'})")
            else:
                for path, (directory, read_only) in sorted(self.mounts.items()):
                    print(f"{path} <- {directory} ({'ro' if read_only else 'rw'})")
            return
        if args.path is None or args.local is None:
            raise ValueError("Usage: mount VFS_PATH BACKEND_OR_LOCAL_DIRECTORY [--read-only]")
        if self.admin:
            status = await self.admin.request("status")
            if args.local in status["backends"] or self.service is None:
                await self.admin.request("mount", path=self.path(args.path), name=args.local,
                                         read_only=args.read_only)
                return
        self.mount_local(args.path, args.local, read_only=args.read_only)

    async def do_umount(self, args):
        path = self.path(args.path)
        if within(segments(self.cwd), segments(path)):
            raise ValueError("Leave the mount before unmounting it")
        if self.admin:
            await self.admin.request("unmount", path=path)
            if path in self.mounts and self.service is not None:
                await self.admin.request("unregister_backend", name="local:" + path)
        else:
            self.fs.unmount(path)
        self.mounts.pop(path, None)

    async def do_status(self, args):
        print(json.dumps(await self.admin.request("status"), indent=2))

    async def do_backend(self, args):
        if args.kind == "local":
            if args.source is None:
                raise ValueError("Specify the local directory")
            await self.admin.request("register_local", name=args.name, directory=args.source)
        else:
            await self.admin.request("register_indexeddb", name=args.name, database=args.source,
                                     scope=args.scope, tab_id=args.tab_id)

    async def do_backend_remove(self, args):
        await self.admin.request("unregister_backend", name=args.name)

    async def do_export(self, args):
        await self.admin.request("create_export", name=args.name, root=self.path(args.root),
                                 read_only=args.read_only)

    async def do_revoke(self, args):
        await self.admin.request("revoke", name=args.name)

    async def do_shutdown(self, args):
        await self.admin.request("stop")
        return False


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mount", nargs=2, action="append", default=[], metavar=("PATH", "DIRECTORY"),
                        help="mount a host directory, repeat for multiple mounts")
    options = parser.parse_args()

    shell = Shell()
    try:
        if options.mount:
            for path, directory in options.mount:
                shell.mount_local(path, directory)
            await shell.run()
        else:
            with TemporaryDirectory(prefix="pacfs-work-") as work, TemporaryDirectory(
                prefix="pacfs-archive-"
            ) as archive:
                shell.mount_local("/work", work)
                shell.mount_local("/archive", archive)
                shell.cwd = "/work"
                print("Temporary mounts: /work and /archive. Type help to list commands.")
                await shell.run()
    except (OSError, ValueError) as error:
        parser.exit(1, f"pacfs: {error}\n")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(130)
