import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from .draft import UserError

RUNTIME = Path.home() / ".local" / "share" / "anki-card-maker"
BUNDLED_RUNTIME = Path(__file__).with_name("bundle") / "windows-x64"
BUNDLED_VOICE = "en_US-ljspeech-medium.onnx"


def bundled_runtime():
    if os.name == "nt" and BUNDLED_RUNTIME.is_dir():
        return BUNDLED_RUNTIME
    return None


def anki_dll_directories():
    """Let the isolated helper use the same C++ runtime that ships with Anki's Qt."""
    candidates = [Path(sys.executable).parent]
    try:
        from PyQt6.QtCore import QLibraryInfo
    except ImportError:
        pass
    else:
        qt_bin = QLibraryInfo.path(QLibraryInfo.LibraryPath.BinariesPath)
        if qt_bin:
            candidates.append(Path(qt_bin))
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        module_handle = kernel.GetModuleHandleW
        module_handle.argtypes = (wintypes.LPCWSTR,)
        module_handle.restype = wintypes.HMODULE
        module_path = kernel.GetModuleFileNameW
        module_path.argtypes = (wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD)
        module_path.restype = wintypes.DWORD
        for dll in ("MSVCP140.dll", "MSVCP140_1.dll", "Qt6Core.dll"):
            handle = module_handle(dll)
            location = ctypes.create_unicode_buffer(32768)
            if handle and 0 < module_path(handle, location, len(location)) < len(location):
                candidates.append(Path(location.value).parent)
    return [str(folder) for folder in dict.fromkeys(candidates) if folder.is_dir()]


def python_path(config):
    bundled = bundled_runtime()
    venv = RUNTIME / "venv"
    if bundled:
        default = bundled / "python" / "python.exe"
    else:
        default = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return os.path.expanduser(config.get("runtime_python") or str(default))


def run(command, failure, *, data=None, timeout=60, missing=None, audio_diagnostics=False):
    try:
        result = subprocess.run(
            command, input=data, stdin=subprocess.DEVNULL if data is None else None,
            capture_output=True, timeout=timeout, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError:
        raise UserError(missing or "找不到本地运行组件，请按安装说明配置。") from None
    except subprocess.CalledProcessError as error:
        if audio_diagnostics:
            status = error.returncode
            raw = (error.stderr or b"").decode("utf-8", errors="replace")
            # The helper emits fixed stage labels and exception types, without pasted text or paths.
            stage = re.search(r"(?m)^ANKI_AUDIO_STAGE: ([a-z0-9_]+):([A-Za-z0-9_]+)\s*$", raw)
            if stage:
                if stage[2] == "NoEnglishVoice":
                    raise UserError("Windows 没有已启用的美式英语语音。") from None
                label = {
                    "piper_import": "加载 Piper", "voice": "加载音色", "synthesis": "合成语音",
                    "windows_voice": "调用 Windows 语音", "mp3": "编码 MP3",
                }.get(stage[1], "配音")
                raise UserError(f"{label}失败（{stage[2]}）。") from None
            code = status & 0xffffffff
            hint = {
                0xc0000135: "Windows 找不到配音组件所需的 DLL",
                0xc0000139: "Windows 配音组件的 DLL 版本不兼容",
                0xc000001d: "本机 CPU 无法运行配音组件所需的指令",
                0xc0000005: "Windows 配音组件意外退出",
            }.get(code)
            if hint:
                raise UserError(f"{hint}（0x{code:08X}）。") from None
            raise UserError(f"{failure}（退出码 {status}）") from None
        raise UserError(failure) from None
    except subprocess.TimeoutExpired:
        if audio_diagnostics:
            raise UserError(f"配音运行超时（{timeout} 秒）。") from None
        raise UserError(failure) from None
    except OSError as error:
        if audio_diagnostics:
            code = getattr(error, "winerror", None) or error.errno
            raise UserError(f"无法启动本地配音组件（系统错误 {code}）。") from None
        raise UserError(failure) from None
    return result.stdout


def check_login_runtime(config):
    python = python_path(config)
    setup = "py setup_runtime.py" if os.name == "nt" else "python3 setup_runtime.py"
    guidance = f"请在运行 Anki 的电脑上执行 {setup}，或在插件配置中填写 runtime_python。"
    if bundled_runtime():
        guidance = "请重新安装 Windows x64 完整包并重启 Anki。若设置过 runtime_python，请将它清空。"
    run(
        [python, "-I", "-c", "import jwt, cryptography; from jwt.algorithms import RSAAlgorithm"],
        f"无法加载 ChatGPT 登录验证组件。\n{guidance}\n当前 Python：{python}",
        missing=f"找不到插件使用的 Python。\n{guidance}\n查找路径：{python}",
        timeout=10,
    )


def verify_id(config, document):
    # The separate environment keeps crypto and TTS wheels independent of Anki's Python.
    return json.loads(run(
        [python_path(config), "-I", str(Path(__file__).with_name("runtime_helper.py")), "verify"],
        "无法验证 ChatGPT 登录凭据。请检查运行组件，或重新登录。",
        data=json.dumps(document).encode(),
    ))


def pronunciation(text, part_of_speech, *, in_example=False):
    """Supply common contextual readings where the local phonemizer can misread."""
    part = part_of_speech.casefold()
    target = text.casefold()
    if in_example and target == "read" and any(
        inflection in part for inflection in ("past tense", "past participle", "过去式", "过去分词")
    ):
        return "[[ ɹˈɛd ]]"
    pronunciations = {
        "record": ("ɹˈɛkɚd", "ɹɪkˈɔːɹd"),
        "present": ("pɹˈɛzənt", "pɹɪzˈɛnt"),
        "object": ("ˈɑːbdʒɛkt", "əbdʒˈɛkt"),
    }
    if sounds := pronunciations.get(target):
        if part.startswith(("v", "动词")):
            return f"[[ {sounds[1]} ]]"
        elif part.startswith(("n", "adj", "名词", "形容词")):
            return f"[[ {sounds[0]} ]]"
    return text


def synthesize(config, text, part_of_speech=None, fallback_text=None):
    bundled = bundled_runtime()
    default_model = (bundled / "voices" / BUNDLED_VOICE if bundled
                     else RUNTIME / "voices" / "en_US-lessac-medium.onnx")
    model = Path(config.get("voice_model") or default_model).expanduser()
    spoken = pronunciation(text, part_of_speech) if part_of_speech else text
    with tempfile.TemporaryDirectory(prefix="anki-vocab-") as temporary:
        wav = Path(temporary) / "audio.wav"
        mp3 = Path(temporary) / "audio.mp3"
        helper = str(Path(__file__).with_name("runtime_helper.py"))
        encoder = os.path.expanduser(config.get("ffmpeg") or "")
        if not encoder and not bundled:
            encoder = shutil.which("ffmpeg") or ""
        dll_directories = anki_dll_directories() if bundled else []
        command = [python_path(config), "-I", helper]
        try:
            if not model.is_file() or not Path(f"{model}.json").is_file():
                raise UserError("找不到本地音色文件，请检查 voice_model 设置和安装包。")
            run(
                [*command, "speak", str(model), str(wav), str(mp3), encoder, *dll_directories],
                "Piper 配音失败", data=spoken.encode(), audio_diagnostics=True,
            )
        except UserError as piper_error:
            if not bundled:
                raise
            try:
                run(
                    [str(bundled / "python" / "python.exe"), "-I", helper,
                     "windows_speak", str(wav), str(mp3), ""],
                    "Windows 系统配音失败",
                    data=(fallback_text if fallback_text is not None else text).encode(),
                    audio_diagnostics=True,
                )
            except UserError as windows_error:
                raise UserError(f"Piper：{piper_error}\nWindows 系统语音：{windows_error}") from None
        if not mp3.is_file() or not mp3.stat().st_size:
            raise UserError("本地配音没有生成 MP3。")
        return mp3.read_bytes()
