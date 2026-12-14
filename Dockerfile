# Dockerfile (занятие 8, слайд 32)
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt requirements-broker.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# дополнение к слайду: SDK брокера ставится из репозитория Т-Банка отдельной строкой
RUN pip install --no-cache-dir -r requirements-broker.txt
COPY . .
CMD ["python", "main.py"]
