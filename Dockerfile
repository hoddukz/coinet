# 1. 가벼운 slim 이미지
FROM python:3.11-slim

# 2. 로그 즉시 출력
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# 3. 빌드 도구 (필요한 것만)
RUN apt-get update && apt-get install -y \
    gcc \
    python3-dev \
    && rm -rf /var/lib/apt/lists/*

# 4. 라이브러리 설치
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 5. 소스 복사
COPY . .

# 6. 무한 실행 루프 (실전/장기 테스트용)
# stdout → Docker logs + logs/stdout_YYYYMMDD.log 동시 저장
CMD ["bash", "-lc", "mkdir -p /app/logs && while true; do python main.py --symbol KRW-BTC 2>&1 | tee -a /app/logs/stdout_$(date +%Y%m%d).log; sleep ${INTERVAL_SEC}; done"]
