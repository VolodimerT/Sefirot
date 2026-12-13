"""Unit checks for deterministic packaging and strict payload proof."""
import io
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

import package_apk as p


class PackagerTest(unittest.TestCase):
    def test_entry_sort_does_not_depend_on_input_insertion_order(self):
        first = p.archive({"z": b"1", "a": b"2"})
        second = p.archive({"a": b"2", "z": b"1"})
        self.assertEqual(first, second)
        with zipfile.ZipFile(io.BytesIO(first)) as z:
            self.assertEqual(list(p.entries(z)), ["a", "z"])
            self.assertTrue(all(i.date_time == p.FIXED_ZIP_DATE for i in z.infolist()))

    def test_reject_duplicate_and_parent_relative_entry(self):
        for names in (("same", "same"), ("../escape",)):
            data = io.BytesIO()
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                with zipfile.ZipFile(data, "w") as z:
                    for name in names:
                        z.writestr(name, b"test")
            with zipfile.ZipFile(data) as z, self.assertRaises(ValueError):
                p.entries(z)

    def test_python_payload_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            directory = base / "android/app/src/main/python"
            directory.mkdir(parents=True)
            files = {f"{idx}.py": str(idx).encode() for idx in range(133)}
            for key, content in files.items():
                (directory / key).write_bytes(content)
            files["1.py"] = b"substituted"
            apk = base / "wrong.apk"
            p.archive({"assets/chaquopy/app.imy": p.archive(files)}, apk)
            with self.assertRaisesRegex(ValueError, "embedded Python/data bytes mismatch: 1.py"):
                p.verify(base, apk)


if __name__ == "__main__":
    unittest.main()
