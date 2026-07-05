# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/adapters/__init__.py
"""
거래소 어댑터 레이어

- 거래소 API 호출은 이 패키지(src/adapters/**) 안에만 작성한다.
- 전략 로직(long_track, short_track)은 이 패키지를 통해서만 거래소와 통신하며
  거래소 종류(업비트/KIS 등)를 몰라야 한다.
- 새 거래소 추가 시 이 패키지 아래에 adapter 하나만 추가하면 되는 구조를 유지한다.
"""
