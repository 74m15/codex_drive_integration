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
