import argparse
import os
import threading
import webbrowser
from pathlib import Path

from .server import App
from .store import Store


def main():
    p = argparse.ArgumentParser(prog="localmail", description="Your own mail and files, on this computer.")
    p.add_argument("--data", default=os.environ.get("LOCALMAIL_DATA", Path.home() / "LocalMail"),
                   help="folder that holds your mail and files (default: LocalMail in your home folder)")
    p.add_argument("--port", type=int, default=8025)
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()
    store = Store(a.data)
    store.sweep()
    try:
        app = App(store, a.port)
    except OSError:
        raise SystemExit(f"Port {a.port} is busy. Local Mail may already be running: http://localhost:{a.port}")
    address = f"http://localhost:{app.server_port}"
    print(f"Local Mail is running at {address}\nYour mail and files are in {store.folder}\n"
          "Keep this window open. Press Ctrl+C to stop.", flush=True)
    if not a.no_browser:
        threading.Timer(0.5, webbrowser.open, (address,)).start()
    try:
        app.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        app.server_close()
        store.close()


main()
