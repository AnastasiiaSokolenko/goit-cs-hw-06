from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from multiprocessing import Process
import mimetypes
import json
import urllib.parse
import pathlib
import socket
import logging
import os
import signal
import sys

from pymongo.mongo_client import MongoClient
from pymongo.server_api import ServerApi

# === Налаштування ===
uri = os.getenv("MONGO_URL", "mongodb://mongo:27017/")
HTTPServer_Port = 3000
UDP_IP = "127.0.0.1"
UDP_PORT = 5000

BASE_DIR = pathlib.Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"

# === Надсилання даних сокет-серверу ===
def send_data_to_socket(data: dict):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    message = urllib.parse.urlencode(data).encode()
    sock.sendto(message, (UDP_IP, UDP_PORT))
    sock.close()

# === Збереження у MongoDB ===
def save_data(data: str):
    client = MongoClient(uri, server_api=ServerApi("1"))
    db = client["messages_db"]
    collection = db["messages"]

    try:
        params = urllib.parse.parse_qs(data)
        logging.debug(f"Parsed params: {params}")

        document = {
            "date": str(datetime.now()),
            "username": params.get("username", [""])[0].strip(),
            "message": params.get("message", [""])[0].strip()
        }

        collection.insert_one(document)
        logging.info(f"Saved to MongoDB: {document}")

    except Exception as e:
        logging.error(f"Failed to save to MongoDB: {e}")


# === HTTP обробник ===
class HttpGetHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            self.send_html_file("index.html")
        elif self.path == "/message.html":
            self.send_html_file("message.html")
        elif self.path == "/style.css":
            self.send_static("style.css", "text/css")
        elif self.path == "/logo.png":
            self.send_static("logo.png", "image/png")
        else:
            self.send_html_file("error.html", 404)

    def do_POST(self):
        if self.path == "/message":
            content_length = int(self.headers["Content-Length"])
            body = self.rfile.read(content_length).decode()
            parsed_data = urllib.parse.parse_qs(body)
            data = {
                "username": parsed_data.get("username", [""])[0],
                "message": parsed_data.get("message", [""])[0],
                "date": str(datetime.now())
            }
            send_data_to_socket(data)
            self.send_response(302)
            self.send_header("Location", "/")
            self.end_headers()
        else:
            self.send_html_file("error.html", 404)

    def send_html_file(self, filename, status_code=200):
        file_path = TEMPLATES_DIR / filename
        try:
            with open(file_path, "rb") as f:
                content = f.read()
            self.send_response(status_code)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except FileNotFoundError:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"404 Not Found")

    def send_static(self, filename, mime_type):
        file_path = STATIC_DIR / filename
        try:
            with open(file_path, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except FileNotFoundError:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"404 Not Found")

# === HTTP сервер ===
def run_http_server():
    server_address = ("0.0.0.0", HTTPServer_Port)
    http = HTTPServer(server_address, HttpGetHandler)
    logging.info(f"HTTP server running on port {HTTPServer_Port}")
    http.serve_forever()

# === UDP сокет-сервер ===
def run_socket_server(ip, port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((ip, port))
    logging.info(f"UDP socket server running on {ip}:{port}")

    while True:
        data, _ = sock.recvfrom(1024)
        save_data(data.decode())

# === Експорт повідомлень з MongoDB до файлу storage/data.json ===
def export_to_json():
    try:
        client = MongoClient(uri, server_api=ServerApi("1"))
        db = client["messages_db"]
        collection = db["messages"]

        docs = list(collection.find({}, {"_id": 0}))  # remove _id for clean JSON

        output_path = BASE_DIR / "storage" / "data.json"
        with open(output_path, "w") as f:
            json.dump(docs, f, indent=2)

        logging.info(f"Exported {len(docs)} messages to {output_path}")

    except Exception as e:
        logging.error(f"Failed to export data: {e}")

# === Обробка завершення роботи програми (Ctrl+C або інший сигнал) ===
def handle_exit(signum, frame):
    logging.info(f"Received exit signal ({signum}). Exporting data and shutting down.")
    export_to_json()
    sys.exit(0)

# === main ===
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        # level=logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    
    signal.signal(signal.SIGINT, handle_exit)   # Ctrl+C
    signal.signal(signal.SIGTERM, handle_exit)  # Docker stop, system shutdown

    http_server_process = Process(target=run_http_server)
    socket_server_process = Process(target=run_socket_server, args=(UDP_IP, UDP_PORT))

    http_server_process.start()
    socket_server_process.start()

    http_server_process.join()
    socket_server_process.join()