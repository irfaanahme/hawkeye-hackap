"""Open the browser on this copy's local server, even if the default port is busy."""
from argparse import ArgumentParser
from errno import EADDRINUSE
import socket
from threading import Timer
import webbrowser

import uvicorn

from hawkeye.demo import DATA, prepare
from hawkeye.server import create_app


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    prepare(DATA)
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", 8765))
        except OSError as error:
            if error.errno != EADDRINUSE and getattr(error, "winerror", None) not in {10013, 10048}:
                raise
            listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        url = f"http://127.0.0.1:{port}/"
        print(f"HawkEye is at {url}\nKeep this window open. Press Ctrl+C to stop.", flush=True)
        if not args.no_browser:
            opener = Timer(1, webbrowser.open, args=(url,))
            opener.daemon = True
            opener.start()
        server = uvicorn.Server(uvicorn.Config(create_app(DATA), port=port, log_level="warning"))
        server.run(sockets=[listener])


if __name__ == "__main__":
    main()
