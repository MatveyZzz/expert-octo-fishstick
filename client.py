"""
client.py — HTTP-клиент системы.

Спрашивает URL прокси-сервера, отправляет POST /handle с JSON
{"message": "PING"}, печатает полученный ответ и завершается.
При ошибке обращения к прокси выводит сообщение с описанием проблемы.

Запуск: python client.py
"""

import sys

import requests

REQUEST_TIMEOUT = 10   # таймаут ожидания ответа от прокси (секунды)


def ask_proxy_url():
    """Спрашивает у пользователя URL прокси-сервера."""
    while True:
        url = input("Введите URL прокси-сервера "
                    "(например http://127.0.0.1:8080): ").strip()
        if url:
            return url
        print("URL не может быть пустым. Попробуйте ещё раз.")


def send_ping(proxy_url):
    """Отправляет POST /handle {"message": "PING"} на прокси.

    Возвращает текст ответа или None при ошибке (сообщение печатается).
    """
    endpoint = proxy_url.rstrip("/") + "/handle"
    try:
        response = requests.post(endpoint, json={"message": "PING"},
                                 timeout=REQUEST_TIMEOUT)
    except requests.exceptions.ConnectionError:
        print(f"Ошибка: не удалось подключиться к прокси по адресу {endpoint}. "
              f"Убедитесь, что прокси запущен и URL указан верно.")
        return None
    except requests.exceptions.Timeout:
        print(f"Ошибка: таймаут ожидания ответа от прокси ({endpoint}).")
        return None
    except requests.exceptions.RequestException as exc:
        print(f"Ошибка при обращении к прокси: {exc}")
        return None

    if response.status_code != 200:
        print(f"Прокси вернул ошибку HTTP {response.status_code}: "
              f"{response.text}")
        return None

    return response.text


def main():
    proxy_url = ask_proxy_url()
    answer = send_ping(proxy_url)
    if answer is None:
        sys.exit(1)
    print(f"Ответ от сервера: {answer}")


if __name__ == "__main__":
    main()
