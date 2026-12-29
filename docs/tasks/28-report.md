# 28단계 보고서: 화면 새로 만들기

브랜치: `feature/28-ui-redesign`. commit과 push는 하지 않았다. 서버, API, DB 판, 버전 번호, 라이브러리는 바꾸지 않았다.

## 파트 A

지시서 3절(공통 부품, Shell, HelpDrawer, ProjectsPage, NotFoundPage, common.tsx)만 했다. 파트 B~E는 하지 않았다. 아직 바꾸지 않은 화면(측정, 장비, 결과, 비교)은 동작은 그대로이고 모양이 깨져 있을 수 있다.

### 바꾼 파일

- `frontend/src/components/ui.tsx`(새 파일): `Icon`, `Dialog`, `Sheet`, `ConfirmDialog`, `Menu`, `Tip`, `Field`, `Segmented`, `Badge`, `StateDot`, `Alert`, `Empty`, `Skeleton`, `Tabs`, `Toasts`.
- `frontend/src/components/helpContext.ts`(새 파일): 도움말 칸을 여는 `HelpContext`와 `useHelp()`.
- `frontend/src/components/toastStore.ts`(새 파일): `toast(text, tone?)`와 알림 목록.
- `frontend/src/components/Shell.tsx`: 왼쪽 로고와 버전, 진행 중인 측정 `run-chip`(이름, 경과, 깜박이는 점, 누르면 그 측정으로), 오른쪽 "도움말" 단추, 끊겼을 때의 `banner`는 그대로. `HelpContext`를 제공하고 `Toasts`를 둔다.
- `frontend/src/components/HelpDrawer.tsx`: `<dialog>`로 바꿨다. 다른 대화 상자가 열려 있으면 `showModal()`, 아니면 `show()`로 연다. `startTopic`으로 주제를 골라 연다. Esc로 닫는다.
- `frontend/src/components/common.tsx`: `ErrorText`와 `ErrorRetry`를 `Alert`로 바꿨다(같은 props). `HomeLink`, `Crumbs`, `Section`은 아직 다른 화면이 쓰므로 그대로 둔다.
- `frontend/src/pages/ProjectsPage.tsx`: 머리에 제목 "프로젝트"와 "새 프로젝트"(primary). 표는 이름, 등록일, ⋯ 메뉴(삭제). 등록은 `Dialog`의 이름 칸 하나이고, 등록하면 그 프로젝트로 간다. 프로젝트가 없으면 `Empty`("프로젝트가 없습니다", "새 프로젝트"). 소개 문장은 뺐다. 삭제는 `ConfirmDialog`로 확인하고, 문구는 지시서의 "측정 결과와 원본 로그도 함께 삭제됩니다. 되돌릴 수 없습니다."다.
- `frontend/src/pages/NotFoundPage.tsx`: `Alert`(제목 "없는 주소입니다", 단추 "처음으로"). 설명 문장은 뺐다.

### 부품의 동작

- `Dialog`: 열면 `showModal()`, 처음 초점은 `data-autofocus`가 붙은 칸(없으면 브라우저 기본). 닫으면 열었던 단추로 초점이 돌아간다. Esc로 닫는다. 바깥(상자 밖의 빈 곳)을 누르면 닫는다. 머리 닫기 단추는 `aria-label="닫기"`.
- `Sheet`: `Dialog`와 같은 골격이지만 바깥을 눌러도 닫히지 않는다. `helpTopic`을 주면 머리에 "도움말" 단추를 둔다(지금은 아무 곳에서도 주지 않는다).
- `ConfirmDialog`: 처음 초점은 취소다. 확인 단추는 `tone="danger"`이면 `danger-solid`.
- `Menu`: 단추 `aria-haspopup="menu"`, 목록 `role="menu"`, 항목 `role="menuitem"`. 위아래 화살표(끝에서 돌아온다), Home, End, Esc(닫고 단추로 초점), Tab(닫기), 바깥 누르기(닫기), 스크롤(닫기). 열면 첫 항목에 초점. 화면 끝에서 안으로 들어오도록 위치를 맞춘다.
- `Tip`: (?) 단추 `aria-label="<이름> 설명"`. 설명은 항상 그려 두고 `hidden`으로 숨기며, 단추의 `aria-describedby`로 읽힌다. 누르거나 초점이 가거나 마우스가 올라가면 열린다. Esc는 설명만 닫는다(`stopPropagation`과 `preventDefault`).
- `Field`: 이름표, "(선택)", `Tip`, 입력, 오류. 입력 쪽은 `render prop`으로 `id`, `aria-describedby`, `aria-invalid`를 받는다. 오류는 `role="alert"`.
- `Segmented`: `role="radiogroup"`과 `aria-label`. 라디오 입력이 칸 전체를 덮는다.
- `Alert`: `tone`이 `bad`면 `role="alert"`, 나머지는 `role="status"`. 단추는 `actions`로 받는다.
- `Empty`: 아이콘, 제목, 단추 하나(선택).
- `Skeleton`: "불러오는 중"을 `sr-only`로 읽히게 하고 `aria-busy`.
- `Tabs`: `role="tablist"`, 탭 `role="tab"`, `aria-selected`, `aria-controls="panel-<id>"`, 좌우 화살표와 Home, End(`nextTabIndex`). 탭 이름 옆 개수는 `count`.
- `toast(text, tone)`: 4초 뒤 사라진다. `bad`는 `role="alert"`, 나머지는 `role="status"`.

## 지시서와 다르게 하거나 더한 것

1. **부품 파일 나누기**: 지시서는 `components/ui.tsx`에 모두 두라고 했다. 그런데 Context와 `toast` 함수를 `.tsx`에 두면 lint가 "컴포넌트만 내보내라"는 경고를 낸다. 그래서 `HelpContext`와 `useHelp`는 `helpContext.ts`로, `toast`와 알림 목록은 `toastStore.ts`로 나눴다. `Toasts` 컴포넌트는 `ui.tsx`에 있다. 다음 파트는 `toast`를 `components/toastStore`에서 가져온다.
2. **접근 이름 추가**: 기존 테스트(`screens.test.ts`)가 프로젝트 줄의 삭제 단추에 프로젝트 이름이 붙어 있는지 본다. 삭제가 ⋯ 메뉴 안으로 들어가면서 그 이름이 사라졌으므로, 메뉴 항목에 `ariaLabel="<프로젝트> 삭제"`를, 확인 단추에 `confirmAria="<프로젝트> 삭제 확인"`을 줬다. 보이는 글자는 "삭제"다. 기존 테스트의 기대값은 바꾸지 않았다.
3. **`HelpDrawer`의 prop 이름**: `topic`은 안에 이미 있는 변수와 겹쳐서 `startTopic`으로 했다.
4. **`NotFoundPage`**: 머리글(`h1`)을 두지 않고 `Alert` 하나만 둔다. 설명 문장은 지웠다(지시서 1번).
5. **`Icon` 목록**: 지시서가 "필요한 것만 그린다"고 했으므로, 이번 파트와 바로 다음 파트에 쓰는 것만이 아니라 쓸 만한 것을 조금 더 넣었다(예: 장비 종류 아이콘 `pc`, `vm`, `server`).
6. **도움말의 Esc**: 도움말 칸의 Esc는 `keydown`에서 `preventDefault`하고 닫는다. 대화 상자의 `cancel`도 막고 `onClose`로 닫는다.

## 테스트 결과

- `npx vitest run --config vitest.config.mjs`: 18개 파일 511개 통과.
- `npx tsc -b --noEmit`: 종료 코드 0.
- `npm run lint`: 종료 코드 0(경고 없음).
- `npx vite build --outDir <임시 폴더>`: 종료 코드 0. 임시 폴더는 `C:\Users\admin\AppData\Local\Temp\claude\s\280006772918\scratchpad\dist-28a`다. `frontend/dist`에는 빌드하지 않았다.
- 8000번 포트의 perfmanager는 건드리지 않았다(끄지도, 실행하지도 않았다).

## 확인하지 못한 것

- **브라우저 확인은 하지 않았다.** 대화 상자의 초점 복귀, Esc가 대화 상자 안의 설명 풍선에서 대화 상자를 닫지 않는지, 메뉴 위치와 화면 끝에서의 동작, 도움말의 `show()`와 `showModal()` 전환, 375px에서 넘침이 없는지는 검수에서 확인이 필요하다.
- **컴포넌트 자동 테스트는 없다.** 이 프로젝트의 테스트는 순수 함수 중심이다. 부품의 키보드 동작은 코드를 읽고 맞춘 것이다.
- **`Sheet`의 `helpTopic`**: 부품은 지원하지만 아직 쓰는 곳이 없다(파트 B에서 쓴다).
- **이 파트에서 바꾸지 않은 것**: `uiText.test.ts`(파트 E), 나머지 화면의 `className="note"`와 `className="section"` 같은 옛 클래스는 그대로 둔다. 파트 E에서 지운다.

### 파트 A 검수(검수 담당)

Chrome에서 직접 눌러 확인했다. 초점 이동과 복귀, Esc, 메뉴, 등록과 삭제, 도움말, 375px 넘침 없음. 통과. 아래는 검수 담당이 고쳤다.

- `Tip`: 누르면 초점으로 열린 설명이 바로 닫혔다. 누르기는 열기만 하고, 닫기는 Esc, 초점 이동, 마우스 벗어남이 맡는다.
- `Dialog`: 글자를 끌어 고르다 상자 밖에서 떼면 닫혔다. 밖에서 누르기 시작했을 때만 닫는다.
- `HelpDrawer`: 옆 칸에서 연 뒤 닫으면 초점을 잃었다. 열었던 단추로 돌려보낸다.
- `Menu`에 `text`, `primary`, `disabled`를, `ConfirmDialog`에 `busy`를 더했다. `logo` 아이콘을 더했다.
