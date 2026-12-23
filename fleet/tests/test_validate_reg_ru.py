"""Локальные тесты безопасной распаковки артефакта REG.RU."""

from pathlib import Path
import stat
import sys
import tempfile
import unittest
from zipfile import BadZipFile, ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validate_reg_ru import digest, prepare


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.archive = self.root / "site.zip"
        self.output = self.root / "output"
        self.required = {"index.html", "CNAME", ".nojekyll"}

    def make_archive(self, extra=(), index="home"):
        with ZipFile(self.archive, "w") as archive:
            if index is not None:
                archive.writestr("index.html", index)
            archive.writestr("CNAME", "example.org\n")
            archive.writestr(".nojekyll", "")
            for name, body in extra:
                archive.writestr(name, body)

    def test_stage_and_manifest(self):
        self.make_archive([("assets/main.css", "body {}")])
        prepare(self.archive, self.output, self.required)
        public = self.output / "public"
        self.assertEqual(sorted(p.name for p in public.iterdir()), ["assets", "index.html"])
        expected = [
            f"{digest(public / name)}  {name}"
            for name in ("assets/main.css", "index.html")
        ]
        self.assertEqual((self.output / "SHA256SUMS").read_text().splitlines(), expected)

    def test_missing_or_empty_required_file(self):
        for index in (None, ""):
            with self.subTest(index=index):
                self.make_archive(index=index)
                with self.assertRaises(ValueError):
                    prepare(self.archive, self.output, self.required)
                self.assertFalse(self.output.exists())

    def test_reject_paths_and_non_public_files(self):
        for name in ("../escape", "/index.html", "assets/../escape.js",
                     "assets\\escape.js", "assets//main.css", "assets/shell.php"):
            with self.subTest(name=name):
                self.make_archive([(name, "sample")])
                with self.assertRaises(ValueError):
                    prepare(self.archive, self.output, self.required)
                self.assertFalse(self.output.exists())

    def test_reject_special_entries(self):
        for kind in (stat.S_IFLNK, stat.S_IFIFO):
            with self.subTest(kind=kind):
                entry = ZipInfo("assets/file.js")
                entry.create_system = 3
                entry.external_attr = (kind | 0o777) << 16
                self.make_archive([(entry, "sample")])
                with self.assertRaises(ValueError):
                    prepare(self.archive, self.output, self.required)

    def test_reject_duplicates_and_conflicting_paths(self):
        for names in (("assets/a.js", "assets/A.js"), ("assets/a.js", "assets/a.js/b.css")):
            with self.subTest(names=names):
                self.make_archive([(name, "sample") for name in names])
                with self.assertRaises(ValueError):
                    prepare(self.archive, self.output, self.required)

    def test_reject_corrupt_payload_without_output(self):
        self.make_archive()
        self.archive.write_bytes(self.archive.read_bytes().replace(b"home", b"fail", 1))
        with self.assertRaises(BadZipFile):
            prepare(self.archive, self.output, self.required)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
