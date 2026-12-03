"""Entry point:  python run.py   (or the built WhatsAppCampaigns.exe)"""
import logging
import socket
import threading
import time
import webbrowser

from app.config import DEFAULT_PORT, LOG_PATH
from app.sender import start_scheduler
from app.server import create_app

logging.basicConfig(filename=str(LOG_PATH), level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def free_port(preferred):
    for port in range(preferred, preferred + 20):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred


def main():
    app = create_app()
    port = free_port(DEFAULT_PORT)
    start_scheduler()
    url = f"http://127.0.0.1:{port}"
    threading.Thread(target=lambda: (time.sleep(1.2), webbrowser.open(url)), daemon=True).start()
    print(f"Tech Hub - WhatsApp Campaigns is running at {url}  (close this window to stop)")
    from waitress import serve
    serve(app, host="127.0.0.1", port=port, threads=8)


if __name__ == "__main__":
    main()
