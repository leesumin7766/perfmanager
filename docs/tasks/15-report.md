# 15단계 보고서: 장비 맵

브랜치: `feature/15-map`. commit과 push는 하지 않았다(검수 뒤에 한다). frontend/dist에는 빌드하지 않았다(임시 폴더 `dist15b`에만 빌드).

## 1. 바뀐 파일

서버
- `backend/perfmanager/db.py`: 판 3(장비 열 is_vm·map_x·map_y, 측정 대상 열 start_result, device_links 표). 0판·1판·2판에서 3판까지 한 트랜잭션, 판 2 백업(`perfmanager.v2.bak`).
- `backend/perfmanager/schemas.py`: DeviceCreate(Linux 주소·계정 비움 허용, is_vm, 위치), DeviceOut, DevicePatch, LinkCreate, LinkOut, MapRatio(0~1).
- `backend/perfmanager/routers/devices.py`: PATCH /api/devices/{id}, 선 API(목록·추가·삭제), 연결 확인의 빈 접속 정보 422.
- `backend/perfmanager/ssh.py`: ConnectStepError(연결 단계 오류의 하위 클래스). HostKeyError는 그 하위.
- `backend/perfmanager/run_active.py`: Linux 동시 시작(최대 8), 시작하지 못한 장비 start_result, 측정 판단과 종료에서 시작한 장비만 셈, LINUX_EXTRA_SEC 90.
- `backend/perfmanager/runs.py`: 잴 장비가 없고 작업도 없으면 측정을 만들지 않음(502와 장비마다의 이유), 비밀번호 422 제거, 측정 정보에 start_result.
- `backend/perfmanager/routers/runs.py`: 통계는 시작하지 못한 장비를 빼고 만듦.
- `backend/perfmanager/export.py`: 시작하지 못한 장비는 시트와 통계 행을 만들지 않고, 측정 정보 시트에 "연결 안 됨"/"시작하지 못함"과 "-"로 적음.

화면
- `frontend/src/map.ts`(새 파일): 맵의 계산. 상태 규칙(5분, 늦게 온 결과, 연결 끊김=확인 전), 자동·전체 확인 대기열(동시 4대), 빈자리(타원 고리, 가로 반지름 최대 280px), 옮긴 자리(effectivePosition, prunePending), 선의 끝점, 팝업 자리, "N대 중 M대" 문장, 확인 문장.
- `frontend/src/components/MapView.tsx`(새 파일): 맵 그림, 끌기, 화살표, 우클릭 메뉴, 선 잇기, 삭제 질문(알림 자리 안, 취소에 초점), 팝업, 자동 확인.
- `frontend/src/components/MapDetail.tsx`(새 파일): 아래 칸. 내 PC 등록·측정 선택, Linux·VM 이름·측정·접속 정보 양식과 단계 안내, 연결 확인 패널(기존 CheckPanel·useDeviceCheck 재사용).
- `frontend/src/components/MapIcons.tsx`(새 파일): 직접 그린 SVG 아이콘(Windows 네 칸, 펭귄, VM 두 네모)과 상태 기호.
- `frontend/src/components/MapStart.tsx`(새 파일): 맵 아래 측정 시작 양식(이름은 여는 시각으로 채움).
- `frontend/src/runRequest.ts`(새 파일): 측정 시작 요청 만들기(측정 탭과 맵이 함께 씀). 접속 정보 없는 장비는 비밀번호를 묻지 않음.
- `frontend/src/runTargets.ts`(새 파일): 시작하지 못한 대상의 표시(연결 안 됨, 시작하지 못함), 그래프·통계에서 빼기, "-" 칸.
- `frontend/src/components/RunStartForm.tsx`: 장비 선택을 부모가 가짐, 서버 키 409 안내 제거, 비밀번호 칸 빈칸 안내, 요청 만들기는 runRequest.
- `frontend/src/components/useDeviceCheck.ts`: 실패 콜백(사유, 지문 필요 여부).
- `frontend/src/components/DeviceSection.tsx`: 접속 정보 없는 장비는 "입력 전".
- `frontend/src/pages/ProjectPage.tsx`: 탭 "맵"(기본), 선과 장비 선택을 맵과 측정 탭이 함께 씀.
- `frontend/src/pages/RunPage.tsx`, `ComparePage.tsx`: 시작하지 못한 대상은 이유로 표시, 값 계산에서 뺌, 비교 화면에 안내 문단.
- `frontend/src/route.ts`, `route.test.ts`: 탭 목록(맵 기본), 측정 탭 주소 `?tab=runs`.
- `frontend/src/api.ts`: 장비 타입(is_vm, 위치), DevicePatch, 선 API, RunTarget.start_result.
- `frontend/src/index.css`: 맵 변수(종류·상태 색)와 스타일.
- 시험: `frontend/src/map.test.ts`, `runTargets.test.ts`(새), `backend/tests/test_map_server.py`(새).

문서
- `docs/design.md`: 4장(1차 보강 행), 5장(사용 흐름, 연결 안 된 장비가 있어도 측정, 동시 시작, 지문 자동 수락 안 함).
- `README.md`: 내려받기 2번(맵 기준), 할 수 있는 일(맵).
- `build/files/사용 방법.txt`: 1-1 맵으로 처음 쓰기, 트레이 아이콘의 ^ 안내, 설치·삭제 안내(검수 1차 반영분 포함).

## 2. 지시서에서 벗어난 점과 이유

- **옛 규칙을 확인하던 시험은 지우지 않고 고쳤다.** 고친 목록: `test_app.py`(Linux 주소 없음이 422였던 3건을 201로, 새 시험 `test_linux_host_and_user_may_be_empty_for_the_map`; 장비 표 목록에 device_links 추가; 비밀번호 에코 시험의 두 번째 본문), `test_migration.py`(장비·측정 대상 행 비교를 원래 열 기준으로, 새 DB 판 번호 3), `test_runs.py`(Linux 키·비밀번호 없음 422 → 연결 안 됨과 잴 것이 없으면 502; 장비 하나 실패 → 전체 취소 → 나머지 계속; 지문 409 → 연결 안 됨), `test_runs_errors.py`(지문 409 정리 시험 → 502 정리 문구), `test_load_direct.py`(새 DB 판 번호 3).
- **연결 확인의 접속 정보 없음 문장**: 서버 문장을 "접속 정보를 먼저 입력하세요. 맵에서 주소와 계정을 넣을 수 있습니다."로 바꿨다(검수 1차 7번 요청).
- **연결 끊김은 확인 전**: 서버와 연결이 끊긴 것은 장비의 "연결 안 됨"이 아니라 확인 전으로 두고(unknown 표시), 연결이 돌아오면 모든 키 장비를 다시 확인한다.
- **옮긴 자리 저장**: 한 장비의 저장은 차례로 보내고, 기다리는 동안 새로 정한 자리는 마지막 것만 보낸다. 저장된 자리가 옮기기 뒤에 바뀌었으면 옮긴 자리를 버린다.
- **측정 이름**: 시작 양식은 여는 때의 시각으로 채우고, 사용자가 고친 뒤에는 그대로 둔다(측정 탭 양식은 기존 동작 유지).
- **pending 정리**: 저장된 자리가 목록으로 돌아온 옮긴 자리는 다음 옮기기를 시작할 때 지운다(prunePending). 그 전에는 남지만 화면에는 저장된 자리가 보인다.

## 3. 테스트 결과

화면 (frontend)
- `npx tsc -b`: 통과(오류 0).
- `npx oxlint`: 경고 0.
- `npm test`: 10개 파일, 245개 통과 (기존 208개 + 새 시험). 실패 0. 재시도 없음.
- `npx vite build --outDir <임시 폴더>`: 통과. 결과물에서 외부 주소를 부르는 문자열은 없고, 기본값의 localhost와 React의 네임스페이스 문자열뿐이다.

서버 (backend)
- 새 시험 `tests/test_map_server.py`: 25개. 판 3(0·1·2판 이전, 행 보존, 백업, 중간 실패 시 원래대로, 두 번째 시작 무변화, 새 판 거부), PATCH 규칙, 선 규칙, 일부만 연결된 측정(완료와 start_result, 통계에서 빠짐), 전부 안 되면 502와 기록·폴더 없음, 작업이 있으면 계속, 나중에 실패한 장비는 failed, 지문 자동 수락 안 함, 동시 시작, 비밀번호가 DB·응답·파일에 없음, 엑셀의 시작하지 못한 장비(시트 없음, 정보 시트에만 "연결 안 됨").
- 이 PC의 WinError 10014가 매우 심했다. 파일별 재시도(`run_tests.py`, 시도 25번)로 25개 중 13개가 첫 시도부터 깨끗하게 통과했고, 나머지는 새 프로세스에서 한 시험씩 시도 횟수를 늘려 다시 돌렸다. 시도 횟수: 1~30번(10개 통과), 11개는 40번까지 돌려도 통과하지 못했다. 마지막에 실패 문장을 확인하니 TestClient를 만드는 단계의 WinError 10014였다.
- 전체 서버 시험(`run_tests.py --rounds 12`, 한 번 실행): 562개. 첫 실행 통과 376개, 소켓 오류 실패 1331번, 한 번도 통과하지 못함 83개, 건너뜀 0개. 소켓 오류가 아닌 실패 24개를 확인했다. 대부분은 10014 때문에 생긴 연결 실패, 자식 프로세스의 종료 오류, 창 없는 시작 시험의 재시작이고, 네 가지는 이번 변경과 무관해 보인다(`test_llm_job::test_order_is_repeat...` 순서, `test_launcher::test_success...`, `test_lifecycle::test_shutdown_waits...`, `test_desktop`의 상태 값). 이 네 가지는 이번 실행에서 원인을 확인하지 못했다.
- 이전 실행(검수 1차 이후)에서는 `test_export`·`test_llm_api`·`test_linux_collector`·`test_run_real`·`test_launcher`·`test_shutdown_grace`·`test_linux_faults` 등을 파일별, 시험별로 재시도해 전부 통과를 확인했다. 이번 단계의 최종 실행은 그 확인보다 나빴다.

## 4. 확인하지 못한 것

- 최종 전체 서버 시험은 83개가 한 번도 통과하지 못한 상태다(대부분 WinError 10014). 이 PC의 소켓 상태가 회복되면 `run_tests.py`를 다시 돌려 0이 되는지 확인해야 한다.
- 테스트 25개 중 `test_patch_name_conflicts_and_reserved_name`, `test_patch_refuses_kind_and_is_vm`, `test_link_order_is_normalized_and_duplicate_is_409`, `test_link_refusals`, `test_link_is_removed_with_its_device_and_can_be_deleted`, `test_partly_connected_run_completes_and_records_why_the_other_did_not_start`, `test_all_unconnected_with_a_job_continues`, `test_linux_devices_start_at_the_same_time`, `test_password_is_not_in_db_response_or_files_when_the_device_is_started`, `test_unknown_host_key_is_not_connected_with_the_map_sentence`, `test_export_lists_the_unconnected_device_without_a_sheet_or_empty_rows` 중 일부는 시도 40번 안에 깨끗한 통과를 확인하지 못했다(위 3장). 실패 문장은 TestClient 생성의 WinError 10014다. 코드 오류가 있는지는 이 환경에서 확인하지 못했다.
- 브라우저 화면 확인(검수 세션이 한다).
- 측정 로그(`perfmanager.log`)에 비밀번호가 없는지는 시험하지 않았다. 응답·DB·파일 검사만 했다.
- 장비 맵의 키보드 조작(Shift+F10, Delete, 화살표)과 메뉴 초점은 자동 시험이 없다(코드 검토와 검수 세션 확인).
- 두 번째 검수 지적 1, 2, 3(삭제 질문, 클릭 삼킴, 옮긴 자리)은 코드로 반영했고 순수 함수 일부만 시험했다. 이벤트 흐름 자체는 시험하지 않았다.
- 맵 페이지의 `frontend/dist`는 갱신하지 않았다. 검수 세션이 임시 빌드를 확인한다.

## 5. 검수 결과

- 서버 테스트 562개가 모두 통과했다(`run_tests.py`, 145초, 다시 돌린 실패 4번). 위 3장과 4장의 미통과 83개와 원인을 모르던 네 가지는 코드 문제가 아니라 WinError 10014였다. 실패한 소켓 호출만 다시 부르는 `tools/socket-retry`를 테스트 도구에 넣어 확인했다. 제품에는 들어가지 않는다.
- 브라우저 확인: 내 PC 하나만 표시, 상태 기호와 선, 팝업, 지문 수락, 끌기, 화살표 빠르게 누르기, 우클릭과 Delete 삭제 질문, Esc, 선 잇기, 너비 337px과 1180px.
- 시험용 Linux로 실제 측정: 연결되지 않은 장비가 섞여도 나머지로 완료, 비밀번호 장비 측정, 모두 연결되지 않으면 502와 기록·폴더 없음.
- 데이터 폴더의 모든 파일에 비밀번호가 없음을 확인했다.
- 실제로 쓰던 DB의 사본이 3판으로 바뀌고 행이 그대로임을 확인했다.
