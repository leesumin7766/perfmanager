import { useId, type FormEvent } from 'react'
import { type Device } from '../api'
import { formatBytes, metricLabel } from '../format'
import { ErrorText } from './common'
import { needsPassword, type DeviceCheck } from './useDeviceCheck'
import { fingerprintPasswordField } from '../checkRules'

// 연결 확인 패널의 화면. 상태는 useDeviceCheck가 가진다.
// showRun이 거짓이면(맵) "연결 확인 실행" 단추를 보이지 않는다. 맵에서는 접속 정보 양식의 "저장하고 연결 확인"을 쓴다.
// 지문 수락은 항상 보인다. 지문 단계의 비밀번호 칸은 장비 탭에만 있고, 맵에서는 위 양식의 칸을 쓴다.
export function CheckPanel({ device, check, showRun = true }: { device: Device; check: DeviceCheck; showRun?: boolean }) {
  const passwordId = useId()
  const againId = useId()
  const askPassword = needsPassword(device)
  const { password, setPassword, busy, result, error, fingerprint, changed, run } = check
  const fingerprintField = fingerprintPasswordField(askPassword, showRun, password)

  return (
    <div className="check-panel">
      {showRun && fingerprint === null && !changed && (
        <form
          onSubmit={(event: FormEvent) => {
            event.preventDefault()
            void run(null)
          }}
          className="inline-form"
        >
          {askPassword && (
            <>
              <label htmlFor={passwordId}>로그인 비밀번호</label>
              <input
                id={passwordId}
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </>
          )}
          <button type="submit" disabled={busy}>
            {busy ? '확인하는 중' : '연결 확인 실행'}
          </button>
        </form>
      )}

      <ErrorText message={error} />

      {changed && (
        <div className="warning" role="alert">
          <p>장비 '{device.name}': 저장된 서버 키와 다릅니다. 서버가 바뀌었거나 다른 곳으로 연결되고 있을 수 있습니다.</p>
          <p>서버 관리자와 확인하기 전에는 이 장비에 연결할 수 없습니다.</p>
          <p>서버를 다시 설치해서 바뀐 것이 확실하면, 데이터 폴더의 known_hosts 파일에서 이 서버의 줄을 지운 뒤 다시 확인하세요.</p>
        </div>
      )}

      {fingerprint !== null && !changed && (
        <div className="warning">
          <p>장비 '{device.name}': 처음 접속하는 서버입니다.</p>
          <p>
            서버 지문: <code>{fingerprint}</code>
          </p>
          <p>서버 관리자에게 받은 지문과 같은지 확인하세요. 같을 때만 아래 버튼을 누르세요.</p>
          <form
            onSubmit={(event: FormEvent) => {
              event.preventDefault()
              void run(fingerprint)
            }}
            className="inline-form"
          >
            {fingerprintField === 'input' && (
              <>
                <label htmlFor={againId}>비밀번호를 입력하세요</label>
                <input
                  id={againId}
                  type="password"
                  autoComplete="new-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
              </>
            )}
            {fingerprintField === 'hint' && (
              <p className="note">비밀번호가 없습니다. 위의 "로그인 비밀번호" 칸에 입력한 뒤 수락하세요.</p>
            )}
            <button type="submit" disabled={busy}>
              지문이 같습니다
            </button>
          </form>
        </div>
      )}

      {result && (
        <div className="result" role="status">
          <p>연결 확인 성공</p>
          <p>전체 메모리: {formatBytes(result.mem_total_bytes)}</p>
          <p>
            측정하지 못한 항목:{' '}
            {result.missing_metrics.length > 0 ? result.missing_metrics.map(metricLabel).join(', ') : '없음'}
          </p>
          {result.clock_offset_sec !== undefined && (
            <p>서버와 PC의 시각 차이: {result.clock_offset_sec.toFixed(3)}초</p>
          )}
        </div>
      )}
    </div>
  )
}
