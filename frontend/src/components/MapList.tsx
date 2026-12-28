// 맵의 "목록으로 보기". 같은 상태와 같은 함수를 쓰고, 끌기나 우클릭 없이 모든 일을 할 수 있게 표로 보인다.
// 삭제는 맵과 같이 화면 안에서 한 번 묻는다. 선도 목록에서 잇고 지운다.

import { useState } from 'react'
import type { Device, DeviceLink } from '../api'
import { KIND_LABEL, mapKindOf, needsSetup, STATUS_LABEL, statusOf, type CheckStates } from '../map'

export function MapList({
  devices,
  links,
  states,
  now,
  chosenIds,
  onChosenChange,
  windowsDevice,
  onWindowsMeasured,
  onSettings,
  onDelete,
  onRemoveLink,
  onSaveLink,
}: {
  devices: Device[]
  links: DeviceLink[]
  states: CheckStates
  now: number
  chosenIds: number[]
  onChosenChange: (ids: number[]) => void
  windowsDevice: Device | null
  onWindowsMeasured: (on: boolean) => void
  onSettings: (id: number) => void
  onDelete: (device: Device) => void
  onRemoveLink: (id: number) => void
  onSaveLink: (a: number, b: number) => void
}) {
  const [askId, setAskId] = useState<number | null>(null)
  const [first, setFirst] = useState('')
  const [second, setSecond] = useState('')
  const byId = new Map(devices.map((device) => [device.id, device]))
  const linkable = devices.filter((device) => device.kind === 'linux')

  function toggle(id: number, on: boolean) {
    onChosenChange(on ? [...chosenIds, id] : chosenIds.filter((item) => item !== id))
  }

  return (
    <section className="map-list section-gap" aria-label="장비 목록">
      {devices.length === 0 ? (
        <p>장비가 없습니다. 맵에서 장비를 추가하세요.</p>
      ) : (
        <div className="table-wrap">
        <table>
          <caption>장비 목록</caption>
          <thead>
            <tr>
              <th scope="col">이름</th>
              <th scope="col">종류</th>
              <th scope="col">주소</th>
              <th scope="col">상태</th>
              <th scope="col">이유</th>
              <th scope="col">측정</th>
              <th scope="col">설정</th>
              <th scope="col">삭제</th>
            </tr>
          </thead>
          <tbody>
            {windowsDevice === null && (
              <tr>
                <td>이 PC</td>
                <td>Windows</td>
                <td>이 PC</td>
                <td>-</td>
                <td>아직 등록되지 않았습니다. 켜면 등록됩니다.</td>
                <td>
                  <label>
                    <input
                      type="checkbox"
                      checked={false}
                      aria-label="이 PC 측정에 넣기"
                      onChange={(event) => onWindowsMeasured(event.target.checked)}
                    />{' '}
                    측정하지 않음
                  </label>
                </td>
                <td>-</td>
                <td>-</td>
              </tr>
            )}
            {devices.map((device) => {
              const status = statusOf(device, states[device.id], now)
              const reason = states[device.id]?.outcome?.reason ?? (needsSetup(device) ? '접속 정보를 넣으세요' : '')
              const address =
                device.kind === 'windows' ? '이 PC' : device.host ? `${device.host}${device.port ? `:${device.port}` : ''}` : '-'
              const measured = chosenIds.includes(device.id)
              return (
                <tr key={device.id}>
                  <td>{device.name}</td>
                  <td>{KIND_LABEL[mapKindOf(device)]}</td>
                  <td>{address}</td>
                  <td>{STATUS_LABEL[status]}</td>
                  <td>{reason || '-'}</td>
                  <td>
                    <label>
                      <input
                        type="checkbox"
                        checked={measured}
                        aria-label={`${device.name} 측정에 넣기`}
                        onChange={(event) => toggle(device.id, event.target.checked)}
                      />{' '}
                      {measured ? '측정함' : '측정하지 않음'}
                    </label>
                  </td>
                  <td>
                    <button type="button" aria-label={`${device.name} 설정`} onClick={() => onSettings(device.id)}>
                      설정
                    </button>
                  </td>
                  <td>
                    {askId === device.id ? (
                      <span>
                        <button type="button" aria-label={`${device.name} 삭제 확인`} onClick={() => onDelete(device)}>
                          삭제 확인
                        </button>{' '}
                        <button type="button" aria-label={`${device.name} 삭제 취소`} onClick={() => setAskId(null)}>
                          취소
                        </button>
                      </span>
                    ) : (
                      <button
                        type="button"
                        aria-label={`${device.name} 삭제`}
                        onClick={() => (needsSetup(device) ? onDelete(device) : setAskId(device.id))}
                      >
                        삭제
                      </button>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        </div>
      )}

      <h2>선</h2>
      {links.length === 0 ? (
        <p>이어진 선이 없습니다.</p>
      ) : (
        <ul>
          {links.map((link) => {
            const a = byId.get(link.a_id)?.name ?? '?'
            const b = byId.get(link.b_id)?.name ?? '?'
            return (
              <li key={link.id}>
                {a} – {b} <button type="button" aria-label={`${a}와 ${b} 선 삭제`} onClick={() => onRemoveLink(link.id)}>선 삭제</button>
              </li>
            )
          })}
        </ul>
      )}
      <div className="form-row">
        <label htmlFor="link-first">첫 장비</label>
        <select id="link-first" value={first} onChange={(event) => setFirst(event.target.value)}>
          <option value="">고르세요</option>
          {linkable.map((device) => (
            <option key={device.id} value={device.id}>
              {device.name}
            </option>
          ))}
        </select>
        <label htmlFor="link-second">둘째 장비</label>
        <select id="link-second" value={second} onChange={(event) => setSecond(event.target.value)}>
          <option value="">고르세요</option>
          {linkable.map((device) => (
            <option key={device.id} value={device.id}>
              {device.name}
            </option>
          ))}
        </select>
        <button
          type="button"
          disabled={first === '' || second === '' || first === second}
          onClick={() => {
            onSaveLink(Number(first), Number(second))
            setFirst('') // 이은 뒤에는 고른 값을 비운다
            setSecond('')
          }}
        aria-label="고른 두 장비 선 잇기"
        >
          선 잇기
        </button>
      </div>
    </section>
  )
}
