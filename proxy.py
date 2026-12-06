"""
proxy.py — прокси-сервер системы балансировки нагрузки.

Компоненты системы:
    клиент (client.py) -> прокси (proxy.py) -> бэкенды (backend.py)

Прокси хранит список зарегистрированных бэкендов и распределяет
запросы по алгоритму наименьшей загрузки (least connections / least requests):
выбирается бэкенд с минимальным requests_count, при равенстве счётчиков —
случайный из них. Недоступные бэкенды автоматически удаляются из списка.

Запуск: python proxy.py  (порт спрашивается у пользователя)
"""

import random
import threading

import requests
from flask import Flask, jsonify, request

# ---------------------------------------------------------------------------
# Хранилище бэкендов и настройки
# ---------------------------------------------------------------------------

MAX_BACKENDS = 10          # максимальное количество зарегистрированных бэкендов
REQUEST_TIMEOUT = 5        # таймаут (секунды) обращения к бэкенду из прокси

# Список бэкендов. Каждый элемент — dict:
#   {"id": str, "url": str, "requests_count": int}
backends = []

# Lock защищает список backends от конкурентной записи из разных потоков
# (Flask в режиме threaded обрабатывает запросы параллельно).
backends_lock = threading.Lock()

app = Flask(__name__)


def _normalize_url(url):
    """Возвращает канонический вид URL для сравнения дубликатов.

    Отбрасываются схема/протокол и завершающий слэш, чтобы
    'http://host:8080/' и 'host:8080' считались одним и тем же адресом.
    """
    normalized = url.strip().lower()
    for prefix in ("http://", "https://"):
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix):]
            break
    return normalized.rstrip("/")


def _pick_least_loaded():
    """Выбирает бэкенд с минимальным requests_count.

    Сложность O(n): один проход по списку за минимумом + сбор кандидатов
    с таким же минимумом (тоже O(n)). При равенстве счётчиков выбор
    случайный среди минимальных.

    Возвращает dict выбранного бэкенда или None, если список пуст.
    Вызывать только с удерживаемым backends_lock.
    """
    if not backends:
        return None

    # Первый проход — находим минимальное число запросов.
    min_count = min(b["requests_count"] for b in backends)
    # Второй проход — собираем всех «кандидатов» с минимальным счётчиком.
    candidates = [b for b in backends if b["requests_count"] == min_count]
    # Случайный выбор среди кандидатов (random.choice — O(1)).
    return random.choice(candidates)


def _forward_to_backend(backend, method, body, content_type):
    """Перенаправляет запрос на бэкенд, сохраняя HTTP-метод и тело запроса.

    Возвращает объект ответа requests.Response либо выбрасывает исключение
    при ошибке соединения / таймауте.
    """
    target_url = backend["url"].rstrip("/") + "/handle"
    headers = {}
    if content_type:
        headers["Content-Type"] = content_type
    return requests.request(
        method=method,
        url=target_url,
        data=body if body else None,
        headers=headers,
        timeout=REQUEST_TIMEOUT,
    )


# ---------------------------------------------------------------------------
# Эндпоинты прокси
# ---------------------------------------------------------------------------

@app.route("/register", methods=["POST"])
def register_backend():
    """Регистрация бэкенда: POST /register, JSON {"url": "...", "id": "..."}."""
    data = request.get_json(silent=True)

    # Проверка корректности тела запроса.
    if not isinstance(data, dict):
        return jsonify({"error": "Тело запроса должно быть JSON-объектом"}), 400
    backend_id = data.get("id")
    backend_url = data.get("url")
    if not isinstance(backend_id, str) or not backend_id.strip():
        return jsonify({"error": "Поле 'id' обязательно и должно быть непустой строкой"}), 400
    if not isinstance(backend_url, str) or not backend_url.strip():
        return jsonify({"error": "Поле 'url' обязательно и должно быть непустой строкой"}), 400

    backend_id = backend_id.strip()
    normalized_url = _normalize_url(backend_url)
    if not normalized_url:
        return jsonify({"error": "Некорректный URL бэкенда"}), 400

    with backends_lock:
        # Ограничение: не более MAX_BACKENDS бэкендов.
        if len(backends) >= MAX_BACKENDS:
            return jsonify({"error": f"Достигнут лимит: не более {MAX_BACKENDS} бэкендов"}), 409
        # Запрет дубликатов по id.
        if any(b["id"] == backend_id for b in backends):
            return jsonify({"error": f"Бэкенд с id '{backend_id}' уже зарегистрирован"}), 409
        # Запрет дубликатов по url.
        if any(_normalize_url(b["url"]) == normalized_url for b in backends):
            return jsonify({"error": f"Бэкенд с url '{backend_url}' уже зарегистрирован"}), 409

        backends.append({
            "id": backend_id,
            "url": backend_url.strip(),
            "requests_count": 0,  # новый бэкенд стартует с нулевой загрузкой
        })

    return jsonify({"status": "ok", "id": backend_id}), 200


@app.route("/unregister", methods=["POST"])
def unregister_backend():
    """Удаление бэкенда: POST /unregister, JSON {"id": "..."}."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Тело запроса должно быть JSON-объектом"}), 400
    backend_id = data.get("id")
    if not isinstance(backend_id, str) or not backend_id.strip():
        return jsonify({"error": "Поле 'id' обязательно и должно быть непустой строкой"}), 400
    backend_id = backend_id.strip()

    with backends_lock:
        # Ищем бэкенд по id; при отсутствии — HTTP-ошибка 404.
        for index, backend in enumerate(backends):
            if backend["id"] == backend_id:
                backends.pop(index)
                return jsonify({"status": "ok", "id": backend_id}), 200

    return jsonify({"error": f"Бэкенд с id '{backend_id}' не найден"}), 404


@app.route("/handle", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def handle_request():
    """Обработка клиентского запроса: выбор бэкенда и перенаправление.

    Алгоритм:
      1. Убедиться, что список бэкендов не пуст;
      2. Выбрать бэкенд с минимальным requests_count (при равенстве — случайный);
      3. Увеличить его requests_count на 1;
      4. Перенаправить запрос (метод и тело сохраняются);
      5. При недоступности бэкенда — удалить его и повторить выбор;
      6. Вернуть ответ бэкенда клиенту.
    """
    method = request.method
    body = request.get_data()                 # сырое тело — передаём как есть
    content_type = request.headers.get("Content-Type")

    while True:
        with backends_lock:
            # Шаг 1: список пуст — обработывать запрос некому.
            if not backends:
                return jsonify({"error": "Нет доступных бэкендов (список пуст)"}), 503

            # Шаги 2–3: выбор наименее загруженного + инкремент счётчика.
            backend = _pick_least_loaded()
            backend["requests_count"] += 1
            backend_snapshot = dict(backend)  # копия, чтобы работать без lock в сети

        try:
            # Шаг 4: перенаправление запроса на выбранный бэкенд.
            response = _forward_to_backend(backend_snapshot, method, body, content_type)
        except (requests.exceptions.RequestException, OSError):
            # Бэкенд недоступен (ошибка соединения/таймаут) — удаляем его
            # из списка и повторяем выбор среди оставшихся.
            with backends_lock:
                backends[:] = [b for b in backends if b["id"] != backend_snapshot["id"]]
            continue

        # Шаг 5: успешный ответ — транслируем его клиенту как есть.
        excluded_headers = {"content-encoding", "content-length",
                            "transfer-encoding", "connection"}
        headers = {k: v for k, v in response.headers.items()
                   if k.lower() not in excluded_headers}
        return response.content, response.status_code, headers


# ---------------------------------------------------------------------------
# Точка входа
# ---------------------------------------------------------------------------

def _ask_port():
    """Спрашивает у пользователя порт, на котором запускать прокси."""
    while True:
        raw = input("Введите порт для прокси-сервера (по умолчанию 8080): ").strip()
        if not raw:
            return 8080
        try:
            port = int(raw)
            if 1 <= port <= 65535:
                return port
        except ValueError:
            pass
        print("Порт должен быть целым числом от 1 до 65535. Попробуйте ещё раз.")


if __name__ == "__main__":
    port = _ask_port()
    print(f"Прокси-сервер запускается на http://0.0.0.0:{port}")
    print(f"Максимум бэкендов: {MAX_BACKENDS}. Доступные эндпоинты: "
          f"POST /register, POST /unregister, * /handle")
    # use_reloader=False — чтобы фоновый перезагрузчик не мешал
    # интерактивному вводу порта и состоянию списка бэкендов.
    app.run(host="0.0.0.0", port=port, threaded=True, use_reloader=False)
