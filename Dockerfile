FROM python:3.12-slim

WORKDIR /app

COPY . .

RUN pip install --no-cache-dir .

ENV PORT=10000

EXPOSE 10000

CMD ["python", "-m", "training_peaks_mcp"]
