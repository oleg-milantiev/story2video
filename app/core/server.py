"""Лёгкий HTTP-демон ядра (core).

Однопоточный сервер на стандартной библиотеке, слушает порт 7979
внутри docker-сети. Пока содержит единственный endpoint:

    GET /health -> 204 No Content (пустой ответ)
"""

import http.server

PORT = 7979


class CoreHandler(http.server.BaseHTTPRequestHandler):
    """Обработчик запросов ядра."""

    def do_GET(self) -> None:
        if self.path == "/health":
            self.send_response(204)
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, fmt: str, *args: object) -> None:
        # Короткий журнал в stdout контейнера
        print(f"{self.address_string()} {fmt % args}", flush=True)


def main() -> None:
    server = http.server.HTTPServer(("0.0.0.0", PORT), CoreHandler)
    print(f"core: слушаю порт {PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
