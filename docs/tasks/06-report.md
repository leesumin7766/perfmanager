# 6단계 보고서: 엑셀 저장 (6-1, 6-2)

2026-12-27, 브랜치 `feature/06-excel` (commit 하지 않음). 서버 파일은 `backend/perfmanager/export.py`, 화면은 결과 화면의 "엑셀 저장" 버튼이다.

## 완료 조건 결과

### 1. 서버: pytest 2회 (모두 통과)

묶음: `tests/test_run_real.py`를 뺀 전체 → `tests/test_run_real.py` 혼자 (마지막). 두 묶음을 순서대로 실행했다. 동시에 돌리지 않았다(공유하는 SSH 테스트 서버에 여러 프로세스가 붙지 않도록).

| 실행 | 묶음 | 결과 | 로그 |
|---|---|---|---|
| 1차 | 뺀 전체 | 229 passed | scratchpad\pytest62_r1_A.txt |
| 1차 | test_run_real.py | 1 passed | scratchpad\pytest62_r1_B.txt |
| 2차 | 뺀 전체 | 229 passed | scratchpad\pytest62_r2_A.txt |
| 2차 | test_run_real.py | 1 passed | scratchpad\pytest62_r2_B.txt |

- 실행마다 230 passed, 실패 0, 건너뜀 0. 네 로그 모두 `WinError 10014`가 0건이다(로그 검사: `grep -c`).
- 엑셀 테스트 파일 `tests/test_export.py`는 29개다.

### 2. 프론트엔드: lint, test, build

```
npm run lint  → exit 0, 경고 없음
npm test      → exit 0, Test Files 5 passed, Tests 91 passed
                (format 24, series 37, route 7, api 19, stopState 4)
npm run build → exit 0
```

- `dist`의 외부 주소: XML·SVG·MathML 네임스페이스 식별자와 React 오류 안내(`https://react.dev/errors/`)뿐이다. 가져오는 요청은 없다.

### 3. 24시간 자료 내보내기 (임시 데이터 폴더, 8001 포트)

- 자료: 생성 스크립트(`scratchpad\perf24h\gen_24h.py`, 저장소 밖)로 임시 폴더 `scratchpad\perf24h\data-export`에 만들었다. 장비 3대(Windows 1, Linux 2), 장비마다 86,400초, 간격 1초, 값 1,209,600개. 생성 4.3초.
- 내보내기 2회: 18.4초와 18.2초, HTTP 200. 60초 안에 끝났다.
- 파일 크기: 13,746,654바이트(13.7 MB). 시트는 측정 정보, 통계, 측정 공백, `1_PC`, `2_DB1`, `3_DB2`다. 값 시트는 각각 86,401행(머리글 1 + 86,400)이다. openpyxl(읽기 전용)로 확인했다.
- 최대 메모리: 서버 프로세스의 피크 워킹 셋 366.2 MB. 이 수치는 서버가 켜진 뒤 내보내기 2회와 짧은 측정 2회를 모두 포함한 프로세스 최대값이다. 내보내기만 따로 잰 값은 아니다.

### 4. 내보내기 중 짧은 Windows 측정

- 같은 서버에서 24시간 내보내기가 도는 동안(시작 뒤 3초) 짧은 Windows 측정(10초, 간격 1초)을 시작했다. 측정 3번이다.
- 측정 3번은 `completed`로 끝났다(시작 01:13:53, 끝 01:14:04). 내보내기는 HTTP 200으로 끝났다(약 18초).
- 측정 2번도 내보내기 전에 `completed`로 끝났다(확인용).

## 6-1 검수 수정 (3건)

1. **끝이 작은따옴표가 되는 시트 이름**: 시트 이름의 금지 글자를 바꾸고 나서 31자로 자르고, 그다음 끝의 작은따옴표를 `_`로 바꾼다. 재현(장비 이름 "a"×28 + "'bcd")은 `1_aaa…a_`로 통과한다. 테스트 `test_apostrophe_created_by_truncation_is_replaced`.
2. **닫는 도중 실패 시 임시 폴더와 오류**: 실패 경로에서 XlsxWriter가 열어 둔 시트의 행 데이터 파일을 `_opt_close()`로 명시적으로 닫는다(`_release_workbook`). `close()`는 다시 부르지 않는다. 임시 폴더는 `TemporaryDirectory`가 지운다.
   - 재현 결과: 쓰기 단계 실패(`_write_value_sheet`에서 디스크 부족)에서 닫기 없이는 임시 폴더가 1개 남고 응답이 `[WinError 32] 다른 프로세스가 파일을 사용 중…`으로 바뀌었다. 닫은 뒤에는 원래 문장 `[Errno 28] 디스크가 가득 찼습니다`가 나오고 남는 폴더가 없다. 테스트 `test_failure_leaves_no_temp_files_and_no_file`에 원래 문장과 WinError 32 부재를 확인하는 줄을 추가했다. 닫기를 빼고 돌리면 이 테스트가 실패한다(확인함).
   - 닫는 단계(zip 쓰기) 실패: 제 환경에서는 재현되지 않았다. `zipfile.ZipFile.write`를 1번째부터 12번째 호출까지 차례로 실패시켜 보니(닫기 수정 전과 후 모두), 임시 폴더가 남지 않았고 WinError가 나지 않았다. 이 문서 작성 시점의 zip 쓰기는 12번이고, 13번 이후는 실패가 나지 않았다. 닫기 단계 실패 테스트(`test_close_time_failure_leaves_no_temp_and_keeps_original_error`)는 추가했지만, 닫기를 뺀 상태에서도 통과한다. 즉 이 테스트는 닫기 수정을 구별하지 못한다. 검수 쪽의 재현 스크립트를 받으면 같은 방식으로 맞추겠다.
3. **XML에 쓸 수 없는 글자(U+FFFE, U+FFFF, 제어 문자, 짝 없는 서로게이트)**: 셀 글자(프로젝트, 측정, 장비 이름, 오류 문장, 측정 정보 표)와 시트 이름과 파일 이름 조각에서 `_`로 바꾼다(`xml_safe`). 테스트 `test_xml_invalid_characters_are_replaced_everywhere`는 파일 안의 모든 XML에서 U+FFFE와 U+FFFF가 없는지 확인한다.

## 6-2: 화면

- `api.ts`: `request`를 `send`(연결 실패 안내, `reportConnection`, 취소 처리)와 `errorFrom`(detail → 한국어 문장, `detailMessage`)으로 나누었다. 일반 요청과 파일 요청이 같은 코드를 쓴다.
- `api.exportRun(runId, signal)`: 성공하면 `{ blob, filename }`을 돌려준다. 실패하면 `ApiError`를 던지고, 실패 본문은 파일로 저장하지 않는다. 파일을 받는 도중(`blob()`)의 연결 끊김도 연결 실패로 알린다.
- `fileNameFrom(header)`: `filename*=UTF-8''`을 먼저 읽고, 잘못된 퍼센트 인코딩이면 `filename="…"`, 없으면 `perfmanager.xlsx`를 쓴다. 경로 구분 글자는 `_`로 바꾼다.
- `components/ExportButton.tsx`: 결과 화면에만 둔다. 받는 동안 버튼을 막고 "엑셀 파일을 만드는 중입니다. 긴 측정은 1분 넘게 걸릴 수 있습니다."를 보인다. 실패하면 서버 문장이나 연결 안내를 그 자리에 보이고 다시 누를 수 있다. 화면을 떠나면 요청을 취소하고 저장하지 않는다. 취소는 연결 실패로 알리지 않는다. 객체 주소는 저장 뒤 1초 후에 해제한다.
- 다른 측정으로 옮겨 가면 `RunPage`가 측정 번호별 key로 다시 만들어지고, `ExportButton`도 `key={info.id}`로 새로 만들어진다. 앞 측정의 "만드는 중"과 오류는 남지 않는다(코드로 확인, 브라우저에서는 확인하지 않음).
- vitest(api.test.ts): 파일 이름 읽기(한글, 없음, 잘못된 인코딩, filename만 있음, 경로 글자), 성공, 404 문장, 500 디스크 문장, 연결 실패(status 0, 연결 끊김 1회), 요청 취소 두 경우(요청 중, 받는 중). 취소 때 연결 끊김이 알려지지 않음을 확인했다.

## 지시서와 다르게 한 부분과 이유

1. **묶음 실행 순서**: 두 묶음을 동시에 돌리지 않고 순서대로 돌렸다. 검수가 승인한 방식이다.
2. **404 확인 시점**: 프로젝트가 내보내는 도중 지워졌는지는 파일을 다 만든 뒤에 확인한다. 읽기는 빈 결과를 돌려주므로 깨진 파일은 나가지 않는다.
3. **임시 파일 위치**: 파일은 메모리(BytesIO)에 만들고, XlsxWriter의 임시 파일은 전용 임시 폴더(`TemporaryDirectory`)에 둔다. 실패해도 폴더가 지워진다.
4. **저장 방식**: 화면은 `blob`과 링크 클릭으로 저장한다. 객체 주소는 1초 뒤에 해제한다.
5. **의존 패키지**: openpyxl이 가져오는 `et-xmlfile`은 requirements에 넣지 않았다(openpyxl의 의존 패키지다).

## 확인하지 못한 부분

- 브라우저 확인(검수에서 확인): 엑셀 저장 버튼이 실제로 파일을 내려받는지, 받는 동안 버튼 상태, 화면을 떠났을 때 저장이 되지 않는지는 제가 브라우저로 확인하지 않았다.
- 실제 Excel 열기: 검수가 확인했다고 보고받았다(24시간 파일, 복구 안내 없음, 함수 결과 일치).
- 닫는 단계 실패의 원인: 위 "6-1 검수 수정 2"에 적었다. 재현하지 못했다.
- 최대 메모리: 내보내기만의 값이 아니라 서버 프로세스의 피크다.
- 실제 `data/`와 포트 8000: 건드리지 않았다. 8000의 사용자 서버는 그대로 두었고, 8001의 임시 서버는 확인 뒤 그 프로세스만 종료했다.
