# 1. 가벼운 slim 이미지로 시작
FROM python:3.11-slim

# 2. 파이썬 환경 설정 (로그가 즉시 찍히게 함)
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# 3. [중요] 필요한 빌드 도구들 설치 (설치 후 용량 관리를 위해 삭제까지 한 번에)
RUN apt-get update && apt-get install -y \
    gcc \
    python3-dev \
    && rm -rf /var/lib/apt/lists/*

# 4. 라이브러리 설치
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 5. 소스 복사
COPY . .

CMD ["python", "main.py"]
