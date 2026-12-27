"""Opt-in local CPU inference on Linux x86_64. Only pinned artifacts are loaded."""

import hashlib
import logging
import os
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

SERVER = (
    "https://github.com/ggml-org/llama.cpp/releases/download/b13689/llama-b13689-bin-ubuntu-x64.tar.gz",
    "f84fd92b0566fde76df8951272fa713927506731fb66cfcd00d5c975467a668f",
)
MODEL = (
    "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf",
    "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db",
)


def fetch(path, artifact):
    url, expected = artifact
    if not path.exists():
        with (
            urllib.request.urlopen(url, timeout=90) as src,
            tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out,
        ):
            while chunk := src.read(1024 * 1024):
                out.write(chunk)
        os.replace(out.name, path)
    with path.open("rb") as src:
        if hashlib.file_digest(src, "sha256").hexdigest() != expected:
            raise ValueError("Incorrect model artifact checksum")
    return path


def start():
    try:
        cache = Path(os.environ.get("GENIE_CACHE", ".genie-model"))
        cache.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fetch(cache / "server.tar.gz", SERVER)) as archive:
            archive.extractall(cache, filter="data")
        path = fetch(cache / "qwen.gguf", MODEL)
        process = subprocess.Popen(
            [
                str(cache / "llama-b13689/llama-server"),
                "-m",
                str(path),
                "--host",
                "127.0.0.1",
                "--port",
                "3182",
                "-c",
                "1536",
                "-t",
                "2",
                "-np",
                "1",
                "--no-webui",
                "--log-disable",
                "--jinja",
            ],
            env={"PATH": os.defpath, "OMP_NUM_THREADS": "2"},
        )
        logging.warning("Started local Genie inference process")
        process.wait()
        logging.warning("Local model stopped. Using the built-in planner.")
    except Exception as err:
        logging.warning(
            "Local model unavailable (%s). Using the built-in planner.",
            f"{type(err).__name__} {getattr(err, 'code', '')}",
        )
