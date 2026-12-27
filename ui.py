"""Start the Jarvis web page.   Run with:  python ui.py

It opens http://127.0.0.1:8765 in your browser (the address stays on this computer; nothing is exposed
to your network). Close Jarvis with Ctrl+C in this window.
Options:  --port 9000   use another port      --no-browser   do not open the page automatically"""
import argparse
import atexit
import socket
import sys
import threading
import webbrowser

from rich.console import Console

console = Console()


def port_is_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        return probe.connect_ex(("127.0.0.1", port)) != 0


def main():
    parser = argparse.ArgumentParser(description="Jarvis web page")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--no-browser", action="store_true")
    options = parser.parse_args()

    try:
        import uvicorn
    except ImportError:
        console.print("[red]The web server package is missing.[/red] Run:  pip install -r requirements.txt")
        sys.exit(1)

    from core.agent import Agent
    from core.config import load_yaml
    from core.mcp_client import manager as mcp
    from voice.controller import VoiceController
    from webui.server import JarvisWeb, create_app

    cfg = load_yaml("ui.yaml")
    web = JarvisWeb(agent_factory=Agent, voice=VoiceController(), mcp_manager=mcp, port=options.port)
    if not port_is_free(web.port):
        console.print(f"[red]Port {web.port} is already in use.[/red] Close the other Jarvis window, or run:  python ui.py --port 9000")
        sys.exit(1)

    atexit.register(mcp.stop_all)
    url = f"http://127.0.0.1:{web.port}/#token={web.token}"
    console.print("[bold cyan]Jarvis web page[/bold cyan] is starting (memory and tools load in the background).")
    console.print(f"Open this address (it contains this session's secret, so keep it to yourself):\n  {url}")
    if cfg.get("open_browser", True) and not options.no_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    console.print("[dim]Press Ctrl+C here to close Jarvis.[/dim]\n")

    config = uvicorn.Config(create_app(web), host="127.0.0.1", port=web.port, log_level="warning",
                            access_log=False, ws_max_size=262144)
    uvicorn.Server(config).run()
    console.print("[dim]Goodbye.[/dim]")


if __name__ == "__main__":
    main()
