"""Reject accidental sockets in trusted offline tests, including their Python children.
This guard is not a security sandbox for untrusted Python code.
"""
import os
from pathlib import Path
import subprocess
import sys

BLOCK = {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr",
         "socket.sendto", "socket.sendmsg", "os.system", "os.exec"}
HERE = str(Path(__file__).resolve().parent)
PYTHON = Path(sys.executable).resolve()


def guard(event, args):
    if event in BLOCK or (event in {"subprocess.Popen", "os.posix_spawn"} and
                          Path(os.fsdecode(args[0])).resolve() != PYTHON):
        raise RuntimeError("Offline CI test attempted external I/O: " + event)


class GuardedPopen(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        if kwargs.get("env") is not None:
            env = dict(kwargs["env"])
            original = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = HERE + (os.pathsep + original if original else "")
            kwargs["env"] = env
        super().__init__(*args, **kwargs)


sys.addaudithook(guard)
subprocess.Popen = GuardedPopen
