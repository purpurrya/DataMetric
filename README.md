# DataMetric

Пет-проект для практики. 

На основе Retail Rocket ecommerce dataset (kaggle.com/datasets/retailrocket/ecommerce-dataset) загружает данные в ClickHouse и отдаёт аналитику через FastAPI.

Первая версия, где вместо работы с реальным датасетом осуществлялась работа с генерируемыми синтетическими данными хранится в ветке `synth-ver` репозитория.

## Технологии
- Python
- FastAPI
- ClickHouse
- Redis
- Pandas
- Docker Compose
- uv

## Развёртывание

### Клонирование репозитория
```bash
git clone https://github.com/purpurrya/DataMetric.git
cd DataMetric
```

### Установка зависимостей
```bash
uv sync --all-groups
```

### Настройка окружения
```bash
cp .env.example .env
```

### Запуск ClickHouse и приложения
```bash
docker compose up -d
```

### Скачивание датасета
Используется [Retail Rocket ecommerce dataset](https://www.kaggle.com/datasets/retailrocket/ecommerce-dataset).
```bash
make download-data
```

### Загрузка данных в ClickHouse
```bash
make load
```

Перед загрузкой события очищаются (`scripts/cleaning.py`). Отключить очистку: `CLEAN_DATA=false` в `.env`.

### Очистка, отчёт и диаграммы
```bash
make clean-data
make charts
```

`clean-data` сохраняет очищенные события в `data/clean/` и отчёт в `reports/cleaning/`, `charts` строит диаграммы в `reports/charts/`.

### Модель покупки
```bash
make model
```

Нейросеть на numpy предсказывает, закончится ли сессия с корзиной покупкой. Скрипт сравнивает регуляризацию L1/L2 и оптимизаторы SGD, Momentum, AdaGrad, RMSProp, Adam, отчёт сохраняется в `reports/ml/`.

API будет доступно по адресу:
```
http://localhost:8000/docs
```

### Дашборд (Streamlit)

Поднимается вместе с остальными сервисами: 
```
http://localhost:8501
```

### Тесты
```bash
make test
```

## API

### Health
- `GET /health` — проверка доступности ClickHouse

### Статистика
- `GET /stat/funnel` — конверсия по воронке view → cart (addtocart) → purchase (transaction)
- `GET /stat/purchases-by-category` — количество покупок по категориям товара
- `GET /stat/daily` — сессии и транзакции по дням
- `GET /stat/summary` — среднее число товаров в транзакции, cart abandonment rate, view-to-cart rate, статистика длительности и размера сессий

### Динамика
- `GET /stat/range` — первый и последний день в данных
- `GET /stat/dynamics?start=&end=&freq=day|week|month` — посетители, сессии, события воронки, заказы, покупатели и конверсии по периодам
- `GET /stat/compare?start=&end=` — KPI за период и изменение к предыдущему периоду той же длины
- `GET /stat/heatmap?start=&end=` — события, сессии и покупки по дням недели и часам
- `GET /stat/visitors?start=&end=&freq=` — новые и вернувшиеся посетители
- `GET /stat/top-items?start=&end=&limit=` — самые продаваемые товары
- `GET /stat/categories?start=&end=&limit=` — просмотры и покупки по категориям за период

## Структура проекта
- `main.py` — FastAPI-приложение
- `schemas.py` — Pydantic-модели ответов
- `dashboard/app.py` — дашборд на Streamlit (Overview, Funnel, Audience, Products, Data), читает данные из API
- `scripts/ch_loader.py` — загрузка датасета (events, item_properties, category_tree) в ClickHouse
- `scripts/cleaning.py` — очистка событий: дубли, двойные клики, неполные дни, боты, флаги оптовиков
- `scripts/clean_data.py` — очистка в parquet и отчёт об очистке
- `scripts/charts.py` — диаграммы по очищенным данным
- `scripts/purchase_model.py` — признаки сессий и нейросеть с L1/L2
- `scripts/optimizers.py` — SGD, Momentum, AdaGrad, RMSProp, Adam
- `scripts/train_model.py` — обучение и сравнение, отчёт в `reports/ml/`
- `scripts/aggregation.py` — расчёт метрик на pandas
- `scripts/sql_aggregation.py` — те же метрики на SQL
- `scripts/config/` — настройки (`settings.py`) и логирование (`logging.py`)
- `sql/` — миграции ClickHouse
- `tests/` — тесты
- `Dockerfile` — образ API
- `Dockerfile.dashboard` — образ дашборда
