"""Build the Anki add-on with a self-contained Windows x64 Python and voice."""

import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
WINDOWS_BUNDLE = Path("bundle", "windows-x64")
PYTHON_VERSION = "3.14.11"
PYTHON_ARCHIVE = f"python-{PYTHON_VERSION}-embed-amd64.zip"
VOICE = "en_US-ljspeech-medium.onnx"
VOICE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ljspeech/medium/"
INPUTS = {
    PYTHON_ARCHIVE: (
        f"https://www.python.org/ftp/python/{PYTHON_VERSION}/{PYTHON_ARCHIVE}",
        "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964",
    ),
    VOICE: (VOICE_URL + VOICE, "6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22"),
    VOICE + ".json": (VOICE_URL + VOICE + ".json", "141d612cc0a95ed7efc1ca936b845c2364967f2e9217c5dbfcf69fc4d6c65860"),
    "MODEL_CARD": (
        VOICE_URL.replace("/resolve/", "/raw/") + "MODEL_CARD",
        "fbee1529c89d36b3fe76d7e9f3f832dce17f44900a52d76a9bda735654766b4d",
    ),
}
WINDOWS_PACKAGES = (
    "cffi==2.1.1",
    "cryptography==51.0.1",
    "flatbuffers==25.12.19",
    "lameenc==1.9.0",
    "numpy==2.5.5",
    "onnxruntime==1.32.0",
    "packaging==26.4",
    "pathvalidate==3.3.1",
    "piper-tts==1.9.0",
    "protobuf==7.37.0",
    "pycparser==3.12",
    "PyJWT[crypto]==2.15.1",
)
NOTICES = """# Windows runtime components

The original Python and wheel license files are included next to these components.

- CPython 3.14.11: https://www.python.org/downloads/release/python-31411/
- Piper 1.9.0 (GPL-3.0-or-later), including source archive:
  https://pypi.org/project/piper-tts/1.9.0/#files
- LAME encoder bindings 1.9.0 (LGPL-3.0-or-later), including source archive:
  https://pypi.org/project/lameenc/1.9.0/#files
- ONNX Runtime 1.32.0: https://pypi.org/project/onnxruntime/1.32.0/#files
- Piper LJSpeech medium U.S. English voice (Piper voices repository, MIT).
  The voice model card is included in the voices directory.
  https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/ljspeech/medium
"""


def checksum(path):
    digest = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def cached_input(cache, name, offline):
    url, expected = INPUTS[name]
    path = cache / name
    if path.is_file() and checksum(path) == expected:
        return path
    if offline:
        raise ValueError(f"Missing or invalid build input in the offline cache: {name}")
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as download:
        temporary = Path(download.name)
    try:
        with urlopen(url, timeout=120) as source, temporary.open("wb") as target:
            shutil.copyfileobj(source, target)
        if checksum(temporary) != expected:
            raise ValueError(f"SHA-256 mismatch for {name}")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def prepare_runtime(staging, cache, offline):
    runtime = staging / WINDOWS_BUNDLE
    python = runtime / "python"
    voices = runtime / "voices"
    voices.mkdir(parents=True)
    with ZipFile(cached_input(cache, PYTHON_ARCHIVE, offline)) as source:
        source.extractall(python)
    # _pth opts into isolated Windows path handling. List only the bundled libraries.
    (python / "python314._pth").write_text("python314.zip\n.\nLib\\site-packages\n", encoding="ascii")
    command = ["uv", "--cache-dir", str(cache / "uv"), "pip", "install",
               "--no-python-downloads", "--only-binary=:all:", "--no-deps",
               "--python-platform", "x86_64-pc-windows-msvc", "--python-version", "3.14",
               "--target", str(python / "Lib" / "site-packages")]
    if offline:
        command.append("--offline")
    subprocess.run([*command, *WINDOWS_PACKAGES], check=True)

    for name in (VOICE, VOICE + ".json", "MODEL_CARD"):
        shutil.copyfile(cached_input(cache, name, offline), voices / name)
    (runtime / "THIRD_PARTY.md").write_text(NOTICES, encoding="utf-8")


def archive_addon(staging, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    sources = ROOT / "anki_card_maker"
    files = [*sources.glob("*.py"), *sources.glob("*.json"), ROOT / "anki-common-editorial-paper.css"]
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with ZipFile(temporary, "w", ZIP_DEFLATED, compresslevel=5) as archive:
            for path in sorted(files):
                archive.write(path, path.name)
            if staging:
                for path in sorted(staging.rglob("*")):
                    relative = path.relative_to(staging)
                    if path.is_file() and not {"__pycache__", "bin", "Scripts"}.intersection(relative.parts):
                        archive.write(path, relative.as_posix())
        temporary.chmod(0o644)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, help="Build cache for Python, voice and wheels")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--slim", action="store_true", help="Build only the add-on and stylesheet")
    parser.add_argument("--offline", action="store_true", help="Use only cached build inputs and wheels")
    args = parser.parse_args()
    if args.slim:
        output = (args.output or ROOT / "anki-card-maker.ankiaddon").resolve()
        archive_addon(None, output)
        print(f"Slim add-on: {output}")
        return
    output = (args.output or ROOT / "anki-card-maker-windows-x64.ankiaddon").resolve()
    with tempfile.TemporaryDirectory(prefix="anki-card-maker-build-") as directory:
        temp = Path(directory)
        cache = args.cache.resolve() if args.cache else temp / "cache"
        cache.mkdir(parents=True, exist_ok=True)
        staging = temp / "staging"
        prepare_runtime(staging, cache, args.offline)
        archive_addon(staging, output)
    print(f"Windows x64 add-on: {output}")


if __name__ == "__main__":
    main()
