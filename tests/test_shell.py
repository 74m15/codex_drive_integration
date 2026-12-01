import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class ShellTests(unittest.TestCase):
    def test_session_navigates_and_transfers_between_mounts(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            first, second = directory / "first", directory / "second"
            first.mkdir()
            second.mkdir()
            source = directory / "input file"
            output = directory / "output file"
            payload = b"\x00\xff\n"
            source.write_bytes(payload)
            commands = [
                "# commento",
                'mkdir -p "/work/a b/dir"',
                'cd "/work/a b/dir"',
                "pwd",
                "write file.txt contenuto",
                "touch file.txt",
                "ls -l",
                "cat file.txt",
                f"put {shlex.quote(str(source))} binary",
                'cp -r "/work/a b" /archive',
                "cd /",
                'find / -name "*.txt"',
                'mv "/archive/a b/dir/file.txt" "/archive/a b/dir/final.txt"',
                f'get "/archive/a b/dir/binary" {shlex.quote(str(output))}',
                'rm "/archive/a b/dir/binary"',
                "help cp",
                "exit",
            ]
            result = subprocess.run(
                [sys.executable, "-m", "examples.shell",
                 "--mount", "/work", str(first), "--mount", "/archive", str(second)],
                input="\n".join(commands) + "\n", capture_output=True, text=True, check=True,
            )
            self.assertEqual(result.stderr, "")
            self.assertIn("/work/a b/dir/file.txt", result.stdout)
            self.assertIn("/archive/a b/dir/file.txt", result.stdout)
            self.assertIn("contenuto", result.stdout)
            self.assertIn("usage:", result.stdout)
            self.assertEqual(output.read_bytes(), payload)
            self.assertEqual((second / "a b" / "dir" / "final.txt").read_text(), "contenuto")
            self.assertFalse((second / "a b" / "dir" / "binary").exists())

    def test_shell_can_administer_a_service(self):
        with tempfile.TemporaryDirectory() as root:
            directory = shlex.quote(root)
            commands = [
                f"backend extra local {directory}",
                "mount /extra extra",
                "write /extra/note ciao",
                "export guest /extra --read-only",
                "status",
                "revoke guest",
                "umount /extra",
                "backend-remove extra",
                "shutdown",
            ]
            result = subprocess.run(
                [sys.executable, "-m", "examples.shell"],
                input="\n".join(commands) + "\n", capture_output=True, text=True, check=True,
            )
            self.assertEqual(result.stderr, "")
            self.assertIn('"guest"', result.stdout)
            self.assertEqual((Path(root) / "note").read_text(), "ciao")

    def test_errors_leave_shell_running_and_preserve_files(self):
        result = subprocess.run(
            [sys.executable, "-m", "examples.shell"],
            input="mkdir a\nwrite a/file ciao\nrm a\ncp a/file a/file\n"
                  "rmdir a\nmissing\nfind a -name file\npwd\n",
            capture_output=True, text=True, check=True,
        )
        self.assertIn("/work/a/file", result.stdout)
        self.assertIn("/work", result.stdout)
        self.assertGreaterEqual(result.stderr.count("pacfs:"), 4)
