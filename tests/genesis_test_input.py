"""Run a GENESIS CLI on a test JSON file portable to Windows and POSIX."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

def invoke(module, payload, *args, check=False):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "input.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return subprocess.run([sys.executable, "-m", module, str(path), *args],
                              check=check, capture_output=True, text=True, encoding="utf-8")
