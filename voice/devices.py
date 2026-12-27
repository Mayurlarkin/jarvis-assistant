"""Microphone and speaker helpers (sounddevice is imported only when needed)."""


def sd():
    try:
        import sounddevice
    except OSError as e:  # PortAudio missing
        raise RuntimeError(f"the audio library could not load ({e})") from e
    except ImportError as e:
        raise RuntimeError("the 'sounddevice' package is not installed (run: pip install -r requirements.txt)") from e
    return sounddevice


def resolve(setting, kind):
    """A device number for a config value: None (default), a number, or part of a device name.
    kind is 'input' or 'output'."""
    if setting in (None, "", "default"):
        return None
    lib = sd()
    if isinstance(setting, int) or str(setting).strip().isdigit():
        return int(setting)
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    wanted = str(setting).lower()
    for index, device in enumerate(lib.query_devices()):
        if device[key] > 0 and wanted in device["name"].lower():
            return index
    raise RuntimeError(f"no {kind} device matches '{setting}' (see /devices)")


def describe():
    """Lines listing every audio device, for /devices."""
    lib = sd()
    lines = []
    default_in, default_out = lib.default.device
    for index, d in enumerate(lib.query_devices()):
        roles = []
        if d["max_input_channels"] > 0:
            roles.append("mic" + (" (default)" if index == default_in else ""))
        if d["max_output_channels"] > 0:
            roles.append("speaker" + (" (default)" if index == default_out else ""))
        if roles:
            lines.append(f"{index:>3}  {d['name'][:60]:<60}  {', '.join(roles)}")
    return lines
