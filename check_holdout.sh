#!/bin/bash
# Tag: util — 봉인 테스트 상태·결과 확인
cd /Users/hodduk/Documents/git/coinet
D=$(ls -dt archive/holdout_results/*/ 2>/dev/null | head -1)
[ -z "$D" ] && { echo "실행 기록 없음"; exit 1; }
echo "최근 실행: $D"
if   [ -f "$D/DONE" ];   then echo "상태: ✅ 완료 ($(cat $D/DONE))"; echo; cat "$D/SUMMARY.md"
elif [ -f "$D/FAILED" ]; then echo "상태: 🔴 실패"; echo; cat "$D/FAILED"
else echo "상태: ⏳ 진행 중"; echo; tail -20 archive/holdout_results/run_latest.log 2>/dev/null; fi
echo; echo "── 저장 파일 ──"; ls -1 "$D"
