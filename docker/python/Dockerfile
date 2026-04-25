FROM dhi.io/python:3-alpine3.23-sfw-dev

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN python -m pip install --upgrade pip

COPY pyproject.toml requirements.txt README.md /app/
COPY src /app/src
COPY backend /app/backend

RUN pip install --no-cache-dir .

COPY . /app
