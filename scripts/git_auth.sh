#!/bin/bash

echo "Git 인증 유지 시간(분)을 입력하세요:"
read -r input_minutes

# 숫자인지 체크
if ! [[ "$input_minutes" =~ ^[0-9]+$ ]]; then
    echo "숫자만 입력해 주세요."
    exit 1
fi

seconds=$((input_minutes * 60))

# 기존 설정을 확실히 지우고 새로 설정
git config --global --unset-all credential.helper
git config --global credential.helper "cache --timeout=$seconds"

echo "--------------------------------------------------"
echo "✅ 설정 완료!"
echo "현재 적용된 Git 설정 값은 다음과 같습니다:"
# 실제로 저장된 값을 확인하는 명령어
git config --global credential.helper
echo "--------------------------------------------------"
echo "주의: 이제 딱 한 번만 더 아이디/토큰을 입력하시면 됩니다."
