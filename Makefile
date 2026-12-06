# Makefile — запуск компонентов системы.
# Все компоненты интерактивны (спрашивают порт/URL), поэтому запускаются
# в текущем терминале. PYTHON можно переопределить: make run-proxy PYTHON=python3

PYTHON ?= python3

.PHONY: install run-proxy run-backend run-client help

help: ## Показать список доступных команд
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-14s %s\n", $$1, $$2}'

install: ## Установить зависимости
	pip install -r requirements.txt

run-proxy: ## Запустить прокси-сервер
	$(PYTHON) proxy.py

run-backend: ## Запустить бэкенд-сервер (можно несколько экземпляров)
	$(PYTHON) backend.py

run-client: ## Запустить клиент (отправляет PING и завершается)
	$(PYTHON) client.py
