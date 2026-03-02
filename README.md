# 밴드 면접 자동 배정기 (웹 UI)

## 실행 방법 (로컬)
1) 파이썬 3.10+ 권장
2) 설치
```bash
pip install -r requirements.txt
```
3) 실행
```bash
streamlit run streamlit_app.py
```

## 기능
- 응답 CSV 업로드 → 자동 배정
- (선택) 기존 시간표(xlsx/csv) 업로드 → 이미 배정된 슬롯/사람은 유지(잠금) + 새 지원자만 추가 배정
- 시간표를 **그리드(시간표 형태)** / **리스트(표)** 로 확인
- **연락처까지 한눈에**
- 수정 탭에서 직접 수정(행 추가/편집) 가능
- 수정본을 CSV / XLSX로 다운로드

## 기존 시간표 파일 형식(잠금)
최소 컬럼:
- date, start_time, end_time, session, name
추가로 있으면 더 좋음:
- student_id, phone, sessions_all, part


## 참고
- CSV/기존시간표 파일을 바꿔 업로드하면 앱이 **자동으로 다시 배정**합니다(이전 결과 캐시 방지).
