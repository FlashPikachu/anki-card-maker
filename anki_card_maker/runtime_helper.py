"""Runs in the add-on's isolated Python environment."""

from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import wave

WINDOWS_SPEECH_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.Encoding]::UTF8
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $english = $voice.GetInstalledVoices() | Where-Object {
        $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'en-US'
    } | Select-Object -First 1
    if (-not $english) { exit 20 }
    $voice.SelectVoice($english.VoiceInfo.Name)
    $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
        22050, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
        [System.Speech.AudioFormat.AudioChannel]::Mono
    )
    $voice.SetOutputToWaveFile($request.path, $format)
    $voice.Speak([string] $request.text)
} finally {
    $voice.Dispose()
}
"""


class NoEnglishVoice(Exception):
    pass


@contextmanager
def audio_stage(stage):
    try:
        yield
    except Exception as error:
        print(f"ANKI_AUDIO_STAGE: {stage}:{type(error).__name__}", file=sys.stderr)
        raise


def verify():
    import jwt

    data = json.load(sys.stdin)
    header = jwt.get_unverified_header(data["token"])
    if header["alg"] != "RS256":
        raise ValueError("Unexpected ID-token algorithm")
    key = next(key for key in data["keys"] if key["kid"] == header["kid"])
    claims = jwt.decode(
        data["token"], jwt.PyJWK.from_dict(key, algorithm="RS256").key,
        algorithms=["RS256"], issuer=data["issuer"], audience=data["client_id"],
        options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
    )
    audience = claims["aud"]
    if (isinstance(audience, list) and len(audience) > 1 and not claims.get("azp")) or (
        claims.get("azp", data["client_id"]) != data["client_id"]
    ):
        raise ValueError("Unexpected authorized party")
    if claims["nonce"] != data["nonce"] or not claims["sub"]:
        raise ValueError("Unexpected ID-token identity")
    json.dump({"sub": claims["sub"], "email": claims.get("email", "")}, sys.stdout)


def speak(model, audio_file, output, encoder, *dll_directories):
    with ExitStack() as libraries:
        with audio_stage("piper_import"):
            if os.name == "nt":
                for directory in dll_directories:
                    libraries.enter_context(os.add_dll_directory(directory))
            import piper_tts

        text = sys.stdin.buffer.read().decode()
        with audio_stage("voice"):
            voice_options = {}
            if os.name == "nt":
                # Give eSpeak a relative path to support installations in non-ASCII folders.
                model, audio_file = str(Path(model).resolve()), str(Path(audio_file).resolve())
                libraries.callback(os.chdir, Path.cwd())
                os.chdir(Path(piper_tts.__file__).parent)
                voice_options["espeak_data_dir"] = "espeak-ng-data"
            voice = piper_tts.PiperVoice.load(model, **voice_options)
        with audio_stage("synthesis"), wave.open(audio_file, "wb") as audio:
            voice.synthesize_wav(text, audio)
    with audio_stage("mp3"):
        encode_mp3(audio_file, output, encoder)


def windows_speak(audio_file, output, encoder):
    with audio_stage("windows_voice"):
        if os.name != "nt":
            raise OSError("System.Speech requires Windows")
        powershell = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        data = json.dumps({"path": audio_file, "text": sys.stdin.buffer.read().decode()}).encode()
        result = subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", WINDOWS_SPEECH_SCRIPT],
            input=data, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=35,
        )
        if result.returncode == 20:
            raise NoEnglishVoice()
        result.check_returncode()
    with audio_stage("mp3"):
        encode_mp3(audio_file, output, encoder)


def encode_mp3(audio_file, output, encoder):
    if not encoder:
        try:
            import lameenc
        except ModuleNotFoundError as error:
            if error.name != "lameenc":
                raise
            from imageio_ffmpeg import get_ffmpeg_exe
            encoder = get_ffmpeg_exe()
        else:
            with wave.open(audio_file, "rb") as audio:
                if audio.getsampwidth() != 2:
                    raise ValueError("LAME input must be signed 16-bit PCM")
                lame = lameenc.Encoder()
                lame.set_in_sample_rate(audio.getframerate())
                lame.set_channels(audio.getnchannels())
                lame.set_bit_rate(64)
                lame.set_quality(2)
                frames = lame.encode(audio.readframes(audio.getnframes())) + lame.flush()
            Path(output).write_bytes(frames)
            return
    subprocess.run(
        [encoder, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", audio_file,
         "-codec:a", "libmp3lame", "-q:a", "4", output],
        check=True,
    )


if __name__ == "__main__":
    if sys.argv[1] == "verify":
        verify()
    elif sys.argv[1] == "speak":
        speak(*sys.argv[2:])
    elif sys.argv[1] == "windows_speak":
        windows_speak(*sys.argv[2:])
