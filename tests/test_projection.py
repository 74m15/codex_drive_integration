import errno
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from pacfs.projection import mount_python


class CopyModeProjectionTests(unittest.TestCase):
    def test_projected_copymode_validates_paths_and_preserves_native_behavior(self):
        ffi = ModuleType("pyodide.ffi")
        ffi.can_run_sync = lambda: True
        requests = []

        def request(peer, operation, params):
            requests.append((operation, params["path"]))
            if params["path"] == "/missing":
                raise FileNotFoundError(params["path"])
            return {"kind": "file", "size": 0}

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source"
            local = Path(directory) / "local"
            source.touch(mode=0o600)
            local.touch(mode=0o644)
            original = shutil.copymode
            with patch.dict(sys.modules, {"pyodide.ffi": ffi}), patch(
                "pacfs.projection._request", side_effect=request
            ):
                projection = mount_python(object(), "/virtual")
                try:
                    shutil.copymode(src=source, dst="/virtual/file")
                    shutil.copymode(source, local)
                    self.assertEqual(stat.S_IMODE(source.stat().st_mode),
                                     stat.S_IMODE(local.stat().st_mode))
                    with self.assertRaises(FileNotFoundError):
                        shutil.copymode(source, "/virtual/missing")
                    with self.assertRaises(FileNotFoundError):
                        shutil.copymode(source.with_name("missing"), "/virtual/file")
                finally:
                    projection.close()
            self.assertIs(shutil.copymode, original)
        self.assertEqual(requests, [("stat", "/"), ("stat", "/file"), ("stat", "/missing")])


class WorkingDirectoryProjectionTests(unittest.TestCase):
    def setUp(self):
        ffi = ModuleType("pyodide.ffi")
        ffi.can_run_sync = lambda: True
        for mock in (patch.dict(sys.modules, {"pyodide.ffi": ffi}),
                     patch("pacfs.projection._request", side_effect=self.request)):
            mock.start()
            self.addCleanup(mock.stop)

    @staticmethod
    def request(peer, operation, params):
        if operation == "list" and params["path"] == "/documenti":
            return [{"name": "nota.txt", "kind": "file", "size": 10}]
        if operation == "stat":
            path = params["path"]
            if path in ("/", "/documenti"):
                return {"kind": "directory", "size": None}
            if path == "/documenti/nota.txt":
                return {"kind": "file", "size": 10}
            raise FileNotFoundError(path)
        raise AssertionError((operation, params))

    def test_virtual_cwd_resolves_paths_and_can_return_to_native_cwd(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        local = Path(temp.name)
        source = local / "source.txt"
        source.write_text("native", encoding="utf-8")
        self.addCleanup(os.chdir, os.getcwd())
        projection = mount_python(object(), str(local / "virtual"))
        self.addCleanup(projection.close)

        directory = local / "virtual" / "documenti"
        os.chdir(directory)
        self.assertEqual(Path.cwd(), directory)
        self.assertEqual(os.getcwdb(), os.fsencode(directory))
        self.assertEqual(os.path.abspath("nota.txt"), str(directory / "nota.txt"))
        self.assertEqual(os.path.abspath(b"nota.txt"), os.fsencode(directory / "nota.txt"))
        self.assertEqual(os.stat("nota.txt").st_size, 10)
        self.assertEqual(os.listdir(), ["nota.txt"])
        self.assertEqual(os.listdir(None), ["nota.txt"])
        self.assertEqual(os.listdir(b"."), [b"nota.txt"])
        with os.scandir(b".") as entries:
            entry = next(entries)
            self.assertEqual(entry.path, b"./nota.txt")
            self.assertEqual(entry.stat().st_size, 10)
        with self.assertRaises(NotADirectoryError) as error:
            os.chdir(b"nota.txt")
        self.assertEqual(error.exception.errno, errno.ENOTDIR)
        with self.assertRaises(FileNotFoundError):
            os.chdir("mancante")
        self.assertEqual(Path.cwd(), directory)

        with open("../../source.txt", encoding="utf-8") as file:
            self.assertEqual(file.read(), "native")
        shutil.copy("../../source.txt", "../../copy.txt")
        os.rename("../../copy.txt", "../../renamed.txt")
        self.assertEqual((local / "renamed.txt").read_text(encoding="utf-8"), "native")
        os.chdir("..")
        self.assertEqual(Path.cwd(), local / "virtual")
        os.chdir(b"..")
        self.assertEqual(Path.cwd(), local)
        os.chdir(Path("virtual/documenti"))
        self.assertEqual(Path.cwd(), directory)

    def test_close_only_resets_cwd_if_it_belongs_to_the_closed_projection(self):
        original_chdir, original_getcwd, original_getcwdb = os.chdir, os.getcwd, os.getcwdb
        native_cwd = Path.cwd()
        parent = mount_python(object(), "/virtual")
        self.addCleanup(parent.close)
        child = mount_python(object(), "/virtual/nested")
        self.addCleanup(child.close)
        os.chdir("/virtual/nested/documenti")
        parent.close()
        self.assertEqual(Path.cwd(), Path("/virtual/nested/documenti"))
        child.close()
        self.assertEqual(Path.cwd(), native_cwd)
        self.assertIs(os.chdir, original_chdir)
        self.assertIs(os.getcwd, original_getcwd)
        self.assertIs(os.getcwdb, original_getcwdb)
