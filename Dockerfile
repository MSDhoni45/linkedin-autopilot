FROM python:3.11-slim

# Fonts for PIL carousel rendering + build deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-dejavu-core \
    fonts-noto-core \
    fontconfig \
    tzdata \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && fc-cache -f

ENV TZ=Asia/Kolkata
ENV PYTHONUNBUFFERED=1
ENV DATA_DIR=/app/data

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /app/data

CMD ["python", "-u", "main.py"]
