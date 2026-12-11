"""Install the add-on's local runtime into a dedicated user virtual environment."""

import os
from pathlib import Path
import subprocess
import sys
import venv


def main():
    if sys.version_info < (3, 10):
        raise SystemExit("请使用 Python 3.10 或更高版本运行此脚本。")
    root = Path.home() / ".local" / "share" / "anki-card-maker"
    environment = root / "venv"
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        venv.EnvBuilder(with_pip=True).create(environment)
    subprocess.run(
        [str(python), "-m", "pip", "install", "PyJWT[crypto]>=2.10,<3"],
        check=True,
    )
    print(f"ChatGPT 登录验证组件已安装：{python}", flush=True)
    subprocess.run(
        [str(python), "-m", "pip", "install", "piper-tts>=1.9,<2", "imageio-ffmpeg>=0.6,<1"],
        check=True,
    )
    subprocess.run(
        [str(python), "-m", "piper_tts.download_voices", "--data-dir", str(root / "voices"),
         "en_US-lessac-medium"],
        check=True,
    )
    print(f"本地运行组件已安装到 {root}")


if __name__ == "__main__":
    main()
