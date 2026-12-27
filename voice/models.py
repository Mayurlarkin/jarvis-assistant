"""Downloads the Kokoro speech model files once, and checks they are the exact files we expect.

The two files come from the official kokoro-onnx release on GitHub. Their SHA-256 fingerprints are written
down below, so a damaged or swapped download is rejected and deleted instead of being used.
"""
import hashlib
import time

from core.config import ROOT

KOKORO_DIR = ROOT / "data" / "models" / "kokoro"
RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/"
KOKORO_FILES = {
    "kokoro-v1.0.onnx": {"size": 325505369, "sha256": "beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a"},
    "voices-v1.0.bin": {"size": 28214398, "sha256": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"},
}
WHISPER_DIR = ROOT / "data" / "models" / "whisper"


class ModelDownloadError(Exception):
    pass


MAX_RETRIES = 40      # a slow or flaky connection may drop many times; each retry continues where it stopped
RETRY_PAUSE = 3.0     # seconds (tests set this to 0)


def kokoro_paths():
    return KOKORO_DIR / "kokoro-v1.0.onnx", KOKORO_DIR / "voices-v1.0.bin"


def _marker(name):
    return KOKORO_DIR / (name + ".verified")


def _present(name, info):
    """The file is there, the right size, and has been fingerprint-checked before."""
    path, marker = KOKORO_DIR / name, _marker(name)
    try:
        return path.is_file() and path.stat().st_size == info["size"] and marker.read_text().strip() == info["sha256"]
    except OSError:
        return False


def kokoro_ready():
    return all(_present(n, i) for n, i in KOKORO_FILES.items())


def _sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(name, info, console=None):
    """Download one file. If the connection drops, carry on from where it stopped (the partly downloaded
    file is kept, even if you close Jarvis, and the next run continues from it)."""
    import requests

    KOKORO_DIR.mkdir(parents=True, exist_ok=True)
    part = KOKORO_DIR / (name + ".part")
    failures = 0
    while True:
        done = part.stat().st_size if part.exists() else 0
        if done > info["size"]:
            part.unlink()
            done = 0
        if done == info["size"]:
            break
        headers = {"Range": f"bytes={done}-"} if done else {}
        try:
            with requests.get(RELEASE + name, stream=True, timeout=(30, 60), headers=headers) as response:
                if response.status_code == 416:  # the server did not like our resume point: start again
                    part.unlink(missing_ok=True)
                    continue
                response.raise_for_status()
                resumed = bool(done) and response.status_code == 206
                if done and not resumed:
                    done = 0  # the server ignored the resume request and is sending the whole file
                progress = None
                if console is not None:
                    from rich.progress import BarColumn, DownloadColumn, Progress, TransferSpeedColumn

                    progress = Progress("[cyan]" + name, BarColumn(), DownloadColumn(), TransferSpeedColumn(), console=console)
                    progress.start()
                    task = progress.add_task("", total=info["size"], completed=done)
                try:
                    with open(part, "ab" if resumed else "wb") as f:
                        for chunk in response.iter_content(chunk_size=1024 * 256):
                            f.write(chunk)
                            if progress:
                                progress.update(task, advance=len(chunk))
                finally:
                    if progress:
                        progress.stop()
        except (requests.RequestException, OSError) as e:
            failures += 1
            if failures > MAX_RETRIES:
                raise ModelDownloadError(
                    f"could not download {name} ({type(e).__name__}). The part that arrived is kept: run /say again later and it "
                    "continues from there. Or download the file in your browser (see the instructions Claude gave you)"
                ) from e
            if console is not None:
                console.print(f"[yellow]Connection interrupted, continuing from {part.stat().st_size / 1e6:.0f} MB "
                              f"(try {failures}/{MAX_RETRIES})...[/yellow]" if part.exists() else "[yellow]Connection interrupted, retrying...[/yellow]")
            time.sleep(RETRY_PAUSE)
    _accept_or_discard(name, info, part)


def _accept_or_discard(name, info, path):
    """Check the fingerprint. Good file: keep it under its real name. Bad file: delete it and say so."""
    if path.stat().st_size != info["size"] or _sha256_of(path) != info["sha256"]:
        path.unlink(missing_ok=True)
        raise ModelDownloadError(f"{name} did not match its expected fingerprint, so it was deleted. Try again; if it keeps happening, tell Claude")
    final = KOKORO_DIR / name
    if path != final:
        path.replace(final)
    _marker(name).write_text(info["sha256"], encoding="utf-8")


def ensure_kokoro(console=None):
    """Make sure both Kokoro files are present and genuine (downloading what is missing). Returns their paths.
    A file you downloaded yourself and put in the folder is accepted too, once its fingerprint checks out."""
    for name, info in KOKORO_FILES.items():
        if _present(name, info):
            continue
        manual = KOKORO_DIR / name
        if manual.is_file() and manual.stat().st_size == info["size"]:
            if console is not None:
                console.print(f"[dim]Checking {name}...[/dim]")
            _accept_or_discard(name, info, manual)
            continue
        if console is not None:
            console.print(f"[dim]Downloading the speech model {name} (one time only; it continues if the connection drops)...[/dim]")
        _download(name, info, console)
    return kokoro_paths()
