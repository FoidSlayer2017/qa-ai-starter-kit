# QA AI Starter Kit — REST API + SQL + Postman + AI Bug Reporter

Учебный pet-проект для портфолио на позиции **Junior QA Automation Engineer (AI-first)** (Denser / ATI / Andersen).

## Что внутри
- `demo_app/server.py` — локальный REST API + мини-витрина магазина (только Python stdlib). Флаг `--bug-mode` включает 4 реалистичных дефекта.
- `tests/test_api_suite.py` — **13 автотестов REST API** (happy path, граничные значения, негативные кейсы, JSON-схема, латентность, идемпотентность).
- `sql_checks/test_sql_queries.py` — **8 автотестов SQL-целостности** (`JOIN`, `LEFT JOIN`, `GROUP BY`, `HAVING`, сверка сумм, дубликаты email).
- `postman/demo_shop_collection.json` — готовая коллекция **Postman v2.1** с автопроверками `pm.test(...)`.
- `ai_bug_reporter/reporter.py` — утилита генерации структурированного баг-репорта `reports/bug_report.md` (работает офлайн + опциональный `GEMINI_API_KEY`).
- `playwright_template/test_ui_playwright.py` — шаблон UI-автотеста на Playwright.
- `.github/workflows/ci.yml` — готовый GitHub Actions CI (REST API + SQL + Postman + отчёт).

## Быстрый запуск (0 установок)

```bash
# 1. Прогнать 13 автотестов REST API
python -m unittest discover -s tests -v

# 2. Прогнать 8 SQL QA-проверок
python -m unittest discover -s sql_checks -v

# 3. Симуляция багов + автогенерация AI-баг-репорта
python ai_bug_reporter/reporter.py --bug-mode
```
