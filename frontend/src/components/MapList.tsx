// 장비 목록 보기(28단계 파트 C). 맵과 같은 상태와 같은 함수를 쓴다. 확인란으로 측정에 넣고, ⋯로 설정, 연결 확인, 삭제를 한다.
// 삭제는 확인 대화 상자로 묻는다(MapView가 연다). 선은 표 아래 작은 카드에 둔다.
import { useState } from 'react'
import type { Device, DeviceLink } from '../api'
import { checkedText, hostText, kindText, mapKindOf, STATUS_LABEL, statusOf, type CheckStates, type MapStatus } from '../map'
import { linkRows, showLinkCard } from '../deviceRules'
import { Icon, Menu, StateDot } from './ui'
import { iconNameOf } from './kindIcons'

function toneOf(status: MapStatus): 'ok' | 'bad' | 'warn' | 'busy' | undefined {
  if (status === 'connected') {
    return 'ok'
  }
  if (status === 'not_connected') {
    return 'bad'
  }
  if (status === 'needs_setup') {
    return 'warn'
  }
  if (status === 'checking') {
    return 'busy'
  }
  return undefined
}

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
  onCheck,
  onAskDelete,
  onCopy,
  onRemoveLink,
  onAddLink,
}: {
  devices: Device[]
  links: DeviceLink[]
  states: CheckStates
  now: number
  chosenIds: number[]
  onChosenChange: (ids: number[]) => void
  windowsDevice: Device | null
  onWindowsMeasured: (on: boolean) => void // 이 PC를 측정에 넣거나 뺀다(등록되어 있지 않으면 켤 때 등록한다)
  onSettings: (device: Device | null) => void // null은 아직 등록하지 않은 이 PC
  onCheck: (device: Device) => void
  onAskDelete: (device: Device) => void
  onCopy: (device: Device) => void // 장비를 복사해 새 장비의 설정을 연다
  onRemoveLink: (id: number) => void
  onAddLink: (a: number, b: number) => void
}) {
  const lines = devices.filter((device) => device.kind !== 'windows')
  const measuredOn = (id: number) => chosenIds.includes(id)
  const toggle = (id: number, on: boolean) =>
    onChosenChange(on ? [...chosenIds.filter((value) => value !== id), id] : chosenIds.filter((value) => value !== id))

  return (
    <div className="stack">
      <div className="card">
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col" className="tight">
                  <span className="sr-only">측정에 넣기</span>
                </th>
                <th scope="col">이름</th>
                <th scope="col">주소</th>
                <th scope="col">상태</th>
                <th scope="col">마지막 확인</th>
                <th scope="col" className="tight">
                  <span className="sr-only">작업</span>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td className="tight">
                  <input
                    type="checkbox"
                    aria-label="이 PC 측정에 넣기"
                    checked={windowsDevice !== null && measuredOn(windowsDevice.id)}
                    onChange={(event) => {
                      if (windowsDevice) {
                        toggle(windowsDevice.id, event.target.checked)
                      } else {
                        onWindowsMeasured(event.target.checked)
                      }
                    }}
                  />
                </td>
                <td className="long">
                  <span className="cell-main">
                    <span className="kind-icon windows">
                      <Icon name="pc" />
                    </span>{' '}
                    <button type="button" className="link" aria-label={`${windowsDevice?.name ?? '이 PC'} 설정`} onClick={() => onSettings(windowsDevice)}>
                      {windowsDevice?.name ?? '이 PC'}
                    </button>
                  </span>
                  <span className="cell-sub">Windows</span>
                </td>
                <td>-</td>
                <td>
                  <StateDot tone="ok">{STATUS_LABEL.connected}</StateDot>
                </td>
                <td>-</td>
                <td className="tight">
                  {windowsDevice !== null && (
                    <Menu
                      label={`${windowsDevice.name} 작업`}
                      trigger={<Icon name="more" />}
                      items={[
                        { label: '설정', onSelect: () => onSettings(windowsDevice) },
                        { label: '삭제', ariaLabel: `${windowsDevice.name} 삭제`, danger: true, onSelect: () => onAskDelete(windowsDevice) },
                      ]}
                    />
                  )}
                </td>
              </tr>
              {lines.map((device) => {
                const kind = mapKindOf(device)
                const status = statusOf(device, states[device.id], now)
                const reason = status === 'not_connected' ? states[device.id]?.outcome?.reason : undefined
                return (
                  <tr key={device.id}>
                    <td className="tight">
                      <input
                        type="checkbox"
                        aria-label={`${device.name} 측정에 넣기`}
                        checked={measuredOn(device.id)}
                        onChange={(event) => toggle(device.id, event.target.checked)}
                      />
                    </td>
                    <td className="long">
                      <span className="cell-main">
                        <span className={`kind-icon ${kind}`}>
                          <Icon name={iconNameOf(kind)} />
                        </span>{' '}
                        <button type="button" className="link" aria-label={`${device.name} 설정`} onClick={() => onSettings(device)}>
                          {device.name}
                        </button>
                      </span>
                      <span className="cell-sub">{kindText(device)}</span>
                    </td>
                    <td className="long">{hostText(device)}</td>
                    <td>
                      <StateDot tone={toneOf(status)}>{STATUS_LABEL[status]}</StateDot>
                      {reason !== undefined && <span className="cell-sub">{reason}</span>}
                    </td>
                    <td className="nowrap">{checkedText(states[device.id])}</td>
                    <td className="tight">
                      <Menu
                        label={`${device.name} 작업`}
                        trigger={<Icon name="more" />}
                        items={[
                          { label: '설정', onSelect: () => onSettings(device) },
                          { label: '연결 확인', ariaLabel: `${device.name} 연결 확인`, onSelect: () => onCheck(device) },
                          { label: '복사', ariaLabel: `${device.name} 복사`, onSelect: () => onCopy(device) },
                          { label: '삭제', ariaLabel: `${device.name} 삭제`, danger: true, onSelect: () => onAskDelete(device) },
                        ]}
                      />
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {showLinkCard(links, devices) && (
        <div className="card card-pad">
          <h2>이은 선</h2>
          {linkRows(links, devices).length > 0 && (
            <ul className="link-rows">
              {linkRows(links, devices).map((row) => (
                <li key={row.id} className="row">
                  <span>
                    {row.a} — {row.b}
                  </span>
                  <button type="button" aria-label={`${row.a}과 ${row.b} 사이 선 삭제`} onClick={() => onRemoveLink(row.id)}>
                    선 삭제
                  </button>
                </li>
              ))}
            </ul>
          )}
          {lines.length >= 2 && <LinkForm lines={lines} links={links} onAddLink={onAddLink} />}
        </div>
      )}
    </div>
  )
}

// 목록에서 선 잇기: 두 장비를 고르고 누른다(맵을 끌기 어려운 키보드와 브라우저 LLM도 쓸 수 있게).
function LinkForm({ lines, links, onAddLink }: { lines: Device[]; links: DeviceLink[]; onAddLink: (a: number, b: number) => void }) {
  const [first, setFirst] = useState('')
  const [second, setSecond] = useState('')
  const a = Number(first)
  const b = Number(second)
  const linked = links.some((link) => (link.a_id === a && link.b_id === b) || (link.a_id === b && link.b_id === a))
  const pick = (label: string, value: string, onPick: (next: string) => void, other: string) => (
    <select aria-label={label} value={value} onChange={(event) => onPick(event.target.value)}>
      <option value="">장비 고르기</option>
      {lines
        .filter((device) => String(device.id) !== other)
        .map((device) => (
          <option key={device.id} value={device.id}>
            {device.name}
          </option>
        ))}
    </select>
  )
  return (
    <div className="row link-form">
      {pick('이을 첫 장비', first, setFirst, second)}
      {pick('이을 두 번째 장비', second, setSecond, first)}
      <button
        type="button"
        disabled={first === '' || second === '' || linked}
        onClick={() => {
          onAddLink(a, b)
          setFirst('')
          setSecond('')
        }}
      >
        {linked ? '이미 이어짐' : '선 잇기'}
      </button>
    </div>
  )
}
