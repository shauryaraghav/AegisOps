FROM python:3.12-slim

LABEL aegis.monitor="true"
LABEL aegis.service="demo-service"
LABEL aegis.repo_url="/repos/demo-service"
LABEL aegis.workdir="/app"

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8001

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8001"]
