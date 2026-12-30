// 차례 결과 표(30단계 사이클 18): 접속자 수마다 한 행. 값은 각 측정에 저장된 값을 그대로 보인다.
// 서버가 첫 측정 번호로 모아 한 번에 준다. 읽지 못하면 오류로 보인다(빈 값과 다르다).
import { useEffect, useState } from 'react'
import { api, type SeriesResults } from '../api'
import { Crumbs } from '../components/common'
import { messageOf } from '../errors'
import { formatLoadField, interruptedUntilText } from '../format'
import { routeHref } from '../route'
import { cellText, seriesTable, type SeriesRowInput } from '../seriesRun'

type Loaded = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; data: SeriesResults }

// 서버 응답을 표 계산 함수의 입력으로 바꾼다. 장비 값은 장비 이름마다 CPU와 메모리 평균이다.
function inputsOf(data: SeriesResults): SeriesRowInput[] {
  return data.rows.map((row) => ({
    users: row.users ?? 0,
    overall: row.overall,
    devices: Object.fromEntries(row.devices.map((device) => [device.name, { cpu: device.cpu, mem: device.mem }])),
  }))
}

export function SeriesResultPage({ projectId, first }: { projectId: number; first: number }) {
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' })

  useEffect(() => {
    let cancelled = false
    api
      .seriesResults(projectId, first)
      .then((data) => {
        if (!cancelled) {
          setLoaded({ status: 'ready', data })
        }
      })
      .catch((caught: unknown) => {
        if (!cancelled) {
          setLoaded({ status: 'error', message: messageOf(caught) })
        }
      })
    return () => {
      cancelled = true
    }
  }, [projectId, first])

  useEffect(() => {
    if (loaded.status === 'ready') {
      document.title = `차례 결과 - ${loaded.data.project_name} - perfmanager`
    }
  }, [loaded])

  if (loaded.status === 'loading') {
    return <p>차례 결과를 불러오는 중입니다.</p>
  }
  if (loaded.status === 'error') {
    return (
      <>
        <p role="alert">차례 결과를 읽지 못했습니다: {loaded.message}</p>
        <a className="button" href={routeHref({ name: 'home' })}>
          프로젝트 목록
        </a>
      </>
    )
  }
  const { data } = loaded
  const table = seriesTable(inputsOf(data))
  return (
    <>
      <Crumbs
        items={[
          { label: '프로젝트 목록', href: routeHref({ name: 'home' }) },
          { label: data.project_name, href: routeHref({ name: 'project', id: projectId }) },
          { label: '차례 결과' },
        ]}
      />
      <div className="page-head">
        <div className="page-title">
          <h1>차례 결과</h1>
        </div>
        <div className="page-actions">
          <a className="button" href={routeHref({ name: 'project', id: projectId, tab: 'runs' })}>
            측정 목록으로
          </a>
        </div>
      </div>
      {table.rows.length === 0 ? (
        <p>남아 있는 측정이 없습니다.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">접속자 수</th>
                <th scope="col" className="num">요청 수</th>
                <th scope="col" className="num">초당 요청 수</th>
                <th scope="col" className="num">평균(ms)</th>
                <th scope="col" className="num">95백분위(ms)</th>
                <th scope="col" className="num">실패율(%)</th>
                {table.devices.map((name) => (
                  <th key={`cpu-${name}`} scope="col" className="num">
                    {name} CPU 평균(%)
                  </th>
                ))}
                {table.devices.map((name) => (
                  <th key={`mem-${name}`} scope="col" className="num">
                    {name} 메모리 평균(%)
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((row, index) => (
                <tr key={data.rows[index].run_id}>
                  <td>
                    {row.users}명
                    {data.rows[index].interrupted === true && (
                      <span className="cell-sub">중간에 멈춤 · {interruptedUntilText(data.rows[index].interrupted_until_sec ?? 0)}</span>
                    )}
                  </td>
                  <td className="num">{row.count ?? '-'}</td>
                  <td className="num">{formatLoadField('rps', row.rps)}</td>
                  <td className="num">{formatLoadField('avg', row.avg)}</td>
                  <td className="num">{formatLoadField('p95', row.p95)}</td>
                  <td className="num">{cellText(row.failure)}</td>
                  {table.devices.map((name) => (
                    <td key={`cpu-${name}`} className="num">
                      {cellText(row.cells[name]?.cpu ?? null)}
                    </td>
                  ))}
                  {table.devices.map((name) => (
                    <td key={`mem-${name}`} className="num">
                      {cellText(row.cells[name]?.mem ?? null)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
