"""packaging/linux/1install.sh and 1pack.sh, copied into scratch folders with made-up tools: nothing is installed,
downloaded or changed outside them."""
import libpath
import os
import shutil
import socket
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

LINUX = libpath.ROOT / "packaging" / "linux"


@unittest.skipUnless(os.name == "posix" and shutil.which("sh"), "Linux only")
class ScriptsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.app = self.dir / "uavmap"
        (self.app / "packaging" / "linux").mkdir(parents=True)
        for name in ("1install.sh", "1pack.sh"):
            shutil.copy(LINUX / name, self.app / "packaging" / "linux" / name)
        (self.app / "app.py").write_text("")
        self.log = self.dir / "asked.txt"
        self.tools = self.dir / "tools"
        self.tools.mkdir()
        # python3 -m venv makes a .venv whose python writes down what it is asked; the building import stops the
        # script there (exit 3)
        self.tool("python3", f"""if [ "$1 $2" = "-m venv" ]; then mkdir -p "$3/bin"; cat > "$3/bin/python" <<'EOF'
#!/bin/sh
echo "$@" >> "{self.log}"
case "$1" in lib/build_city.py) exit 3;; -m) exit 0;; *) exit 1;; esac
EOF
chmod +x "$3/bin/python"; exit 0; fi
exec {shutil.which("python3")} "$@"
""")
        for name in ("sudo", "apt-get", "usermod"):
            self.tool(name, f'echo "{name} $*" >> "{self.log}"; exit 1\n')

    def tool(self, name, body):
        f = self.tools / name
        f.write_text("#!/bin/sh\n" + body)
        f.chmod(0o755)

    def run_it(self, script, *args, cwd=None):
        env = {**os.environ, "HOME": str(self.dir / "home"), "PATH": f"{self.tools}{os.pathsep}{os.environ['PATH']}",
               "SKIP_APT": "1", "SKIP_DIALOUT": "1", "SKIP_CITY": "1"}
        (self.dir / "home").mkdir(exist_ok=True)
        r = subprocess.run(["sh", str(self.app / "packaging" / "linux" / script), *args], cwd=cwd or self.dir, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout + r.stderr

    def asked(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_a_building_file_named_from_another_folder(self):
        here = self.dir / "Downloads"
        here.mkdir()
        (here / "tejido.zip").write_bytes(b"PK")
        code, out = self.run_it("1install.sh", "tejido.zip", cwd=here)
        self.assertEqual(code, 3, out)
        self.assertIn(f"lib/build_city.py {here / 'tejido.zip'}", self.asked())

    def test_a_building_file_that_is_not_there(self):
        code, out = self.run_it("1install.sh", "tejdo.zip")
        self.assertEqual(code, 1)
        self.assertIn("tejdo.zip: there is no such file", out)
        self.assertEqual((self.asked(), (self.app / ".venv").exists()), ([], False))   # before anything else

    def test_no_pack_while_uavmap_runs(self):
        out = self.dir / "home" / "uavmap_field.tar.gz"
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", 8766))
                s.listen()
            except OSError:   # a uavmap of this computer runs: the script refuses either way
                pass
            code, said = self.run_it("1pack.sh")
        self.assertEqual(code, 1, said)
        self.assertIn("uavmap is running", said)
        self.assertFalse(out.exists())

    def test_pack(self):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", 8766)) == 0:
                self.skipTest("uavmap runs on this computer")
        (self.app / "missions").mkdir()
        (self.app / "missions" / "a.check").write_bytes(b"checked")
        (self.app / ".venv").mkdir()
        code, said = self.run_it("1pack.sh")
        self.assertEqual(code, 0, said)
        out = self.dir / "home" / "uavmap_field.tar.gz"
        with tarfile.open(out) as t:
            names = t.getnames()
        self.assertIn("uavmap/missions/a.check", names)
        self.assertFalse(any(n.startswith("uavmap/.venv") for n in names))
        self.assertEqual(sorted(p.name for p in out.parent.iterdir()), ["uavmap_field.tar.gz"])   # no half file


if __name__ == "__main__":
    unittest.main()
