"""
backend.py — бэкенд-сервер системы.

После запуска регистрируется на прокси (POST /register), обрабатывает
запросы на POST /handle (возвращает {"message": "PONG", "backend_id": ...})
и при штатном завершении (Ctrl+C) отправляет POST /unregister.

Запуск: python backend.py  (порт и URL прокси спрашиваются у пользователя)
"""

import atexit
import os
import socket
import uuid

import requests
from flask import Flask, jsonify, request

REQUEST_TIMEOUT = 5   # таймаут обращений к прокси (секунды)

app = Flask(__name__)

# Уникальный id генерируется один раз при старте процесса бэкенда.
BACKEND_ID = str(uuid.uuid4())

# Публичный URL этого бэкенда (формируется после ввода порта в main()).
BACKEND_URL = None

# URL прокси-сервера (спрашивается у пользователя).
PROXY_URL = None


def _detect_local_ip():
    """Определяет локальный IP-адрес машины для регистрации на прокси.

    Трюк с UDP-сокетом: connect() не отправляет пакетов, но заставляет ОС
    выбрать интерфейс, через который есть маршрут наружу. Если сети нет —
    возвращаем 127.0.0.1 (прокси на той же машине).
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


def register_on_proxy():
    """Регистрирует бэкенд на прокси: POST /proxy/register.

    При неудаче печатает причину и завершает работу процесса.
    """
    global BACKEND_URL
    try:
        response = requests.post(
            PROXY_URL.rstrip("/") + "/register",
            json={"id": BACKEND_ID, "url": BACKEND_URL},
            timeout=REQUEST_TIMEOUT,
        )
    except requests.exceptions.RequestException as exc:
        print(f"Не удалось связаться с прокси ({PROXY_URL}): {exc}")
        os._exit(1)  # жёсткий выход — сервер ещё не подняли, cleanup не нужен

    if response.status_code != 200:
        try:
            reason = response.json().get("error", response.text)
        except ValueError:
            reason = response.text
        print(f"Регистрация на прокси не удалась (HTTP {response.status_code}): {reason}")
        os._exit(1)

    print(f"Регистрация прошла успешно. id сервера: {BACKEND_ID}")


def unregister_from_proxy():
    """Снимает бэкенд с регистрации на прокси: POST /unregister.

    Вызывается при штатном завершении. Ошибку удаления обрабатывает
    корректно: если прокси недоступен или вернул ошибку — просто
    печатает сообщение, не мешая остановке процесса.
    """
    if PROXY_URL is None:
        return
    try:
        response = requests.post(
            PROXY_URL.rstrip("/") + "/unregister",
            json={"id": BACKEND_ID},
            timeout=REQUEST_TIMEOUT,
        )
        if response.status_code == 200:
            print(f"Бэкенд {BACKEND_ID} отключён от прокси.")
        else:
            print(f"Прокси отказался удалять бэкенд "
                  f"(HTTP {response.status_code}): {response.text}")
    except requests.exceptions.RequestException as exc:
        print(f"Не удалось отправить unregister на прокси: {exc}")


# ---------------------------------------------------------------------------
# Эндпоинты бэкенда
# ---------------------------------------------------------------------------

@app.route("/handle", methods=["POST"])
def handle_request():
    """Обрабатывает запрос, перенаправленный прокси. Возвращает PONG."""
    return jsonify({"message": "PONG", "backend_id": BACKEND_ID}), 200


# ---------------------------------------------------------------------------
# Точка входа
# ---------------------------------------------------------------------------

def _ask_port():
    """Спрашивает у пользователя порт для этого бэкенда."""
    while True:
        raw = input("Введите порт для бэкенд-сервера: ").strip()
        try:
            port = int(raw)
            if 1 <= port <= 65535:
                return port
        except ValueError:
            pass
        print("Порт должен быть целым числом от 1 до 65535. Попробуйте ещё раз.")


def _ask_proxy_url():
    """Спрашивает у пользователя URL прокси-сервера."""
    while True:
        url = input("Введите URL прокси-сервера "
                    "(например http://127.0.0.1:8080): ").strip()
        if url:
            return url


def main():
    global BACKEND_URL, PROXY_URL

    port = _ask_port()
    PROXY_URL = _ask_proxy_url()
    host_ip = _detect_local_ip()
    BACKEND_URL = f"http://{host_ip}:{port}"

    # atexit гарантирует вызов unregister при штатном завершении
    # (Ctrl+C приводит к SystemExit, который тоже проходит через atexit).
    atexit.register(unregister_from_proxy)

    # Регистрируемся на прокси ещё до основного цикла serve();
    # при неудаче функция завершит процесс.
    register_on_proxy()

    print(f"Бэкенд запущен на {BACKEND_URL} (id={BACKEND_ID}). "
          f"Ctrl+C для остановки.")
    try:
        # threaded=True — чтобы принимать несколько запросов одновременно;
        # use_reloader=False — перезагрузчик ломает graceful shutdown.
        app.run(host="0.0.0.0", port=port, threaded=True, use_reloader=False)
    except KeyboardInterrupt:
        pass  # штатное завершение по Ctrl+C, unregister вызовет atexit


if __name__ == "__main__":
    main()
