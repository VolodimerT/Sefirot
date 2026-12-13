"""Run archived host checks without live provider access."""
import sitecustomize
from pathlib import Path
import unittest


if __name__ == "__main__":
    if Path(sitecustomize.__file__).resolve() != Path(__file__).with_name("offline") / "sitecustomize.py":
        raise RuntimeError("Offline guard not loaded")
    # Both directories have direct-import test modules. Reuse no discovery loader state.
    for directory, minimum_tests in (("android", 74), ("android/intelligence_lab_tests", 20)):
        suite = unittest.TestLoader().discover(directory, pattern="test_*.py")
        if suite.countTestCases() < minimum_tests:
            raise SystemExit(f"Too few tests discovered at {directory}: {suite.countTestCases()}")
        if not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful():
            raise SystemExit(1)
