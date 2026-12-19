FROM python:3.12-slim

WORKDIR /service
COPY requirements.txt requirements-dev.txt constraints.txt ./
RUN pip install --no-cache-dir -c constraints.txt -r requirements.txt -r requirements-dev.txt
COPY app ./app
COPY tests ./tests
COPY alembic.ini ./
COPY migrations ./migrations
RUN python -m unittest discover -s tests -v

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8090"]
