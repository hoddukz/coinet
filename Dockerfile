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

<<<<<<< HEAD
CMD ["python", "main.py"]

# 6) 10분 주기 실행 (원하는 주기로 변경)
ENV INTERVAL_SEC=600

CMD ["bash", "-lc", "while true; do python main.py --symbol KRW-BTC; sleep ${INTERVAL_SEC}; done"]
 
=======
# 6. 실행 주기 (초 단위, 기본 10분)
ENV INTERVAL_SEC=600

# 7. 무한 실행 루프 (실전/장기 테스트용)
CMD ["bash", "-lc", "while true; do python coinet/main.py --symbol KRW-BTC; sleep ${INTERVAL_SEC}; done"]

>>>>>>> b4b1b8f (NAS: unify repo (remove nested git), docker runtime fixes)
