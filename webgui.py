"""Tiny web server for the ESP32 co-processor. One request at a time."""
import errno
import json
import time


class WebGui:
    def __init__(self, pool, radio, get_status, post):
        self._get_status = get_status
        self._post = post
        self._sock = pool.socket()
        self._sock.bind((radio.ipv4_address, 80))
        self._sock.listen(1)

    def poll(self):
        """Serve a waiting browser, if any. Never raises for a bad client."""
        try:
            client, _ = self._sock.accept()
        except OSError as e:
            if e.errno == errno.ECONNRESET:  # the library's "nobody waiting"
                return
            raise
        try:
            client.settimeout(1)
            self._handle(client)
        except (OSError, ValueError, RuntimeError) as e:
            print("web request failed:", e)
        finally:
            client.close()

    def _handle(self, client):
        data = b""
        deadline = time.monotonic_ns() + 3_000_000_000
        while b"\r\n\r\n" not in data:
            data += client.recv(512)
            if len(data) > 4096 or time.monotonic_ns() > deadline:
                return
        head, body = data.split(b"\r\n\r\n", 1)
        lines = head.decode().split("\r\n")
        method, path = lines[0].split(" ")[:2]
        headers = {}
        for line in lines[1:]:
            name, _, value = line.partition(":")
            headers[name.lower()] = value.strip()

        if method == "GET" and path == "/":
            self._send_file(client, "/index.html")
        elif method == "GET" and path == "/api/status":
            self._send_json(client, "200 OK", self._get_status())
        elif method == "POST" and path.startswith("/api/"):
            # Other websites cannot set this header, so they cannot change settings.
            if headers.get("x-flightportal") != "1":
                self._send_json(client, "403 Forbidden", {"error": "forbidden"})
                return
            length = int(headers.get("content-length", "0"))
            if length > 1024:
                self._send_json(client, "413 Too Large", {"error": "too large"})
                return
            while len(body) < length and time.monotonic_ns() < deadline:
                body += client.recv(length - len(body))
            try:
                values = json.loads(body.decode() or "{}")
                if not isinstance(values, dict):
                    raise ValueError("expected an object")
                reply = self._post(path, values)
            except ValueError as e:
                self._send_json(client, "400 Bad Request", {"error": str(e)})
                return
            if reply is None:
                self._send_json(client, "404 Not Found", {"error": "not found"})
            else:
                self._send_json(client, "200 OK", reply)
        else:
            self._send_json(client, "404 Not Found", {"error": "not found"})

    def _head(self, client, status, kind, length):
        client.send(("HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
                     "Cache-Control: no-store\r\nConnection: close\r\n\r\n"
                     % (status, kind, length)).encode())

    def _send_json(self, client, status, value):
        data = json.dumps(value).encode()
        self._head(client, status, "application/json", len(data))
        for i in range(0, len(data), 1024):
            client.send(data[i:i + 1024])

    def _send_file(self, client, name):
        with open(name, "rb") as f:
            size = f.seek(0, 2)
            f.seek(0)
            self._head(client, "200 OK", "text/html; charset=utf-8", size)
            while True:
                chunk = f.read(1024)
                if not chunk:
                    break
                client.send(chunk)
