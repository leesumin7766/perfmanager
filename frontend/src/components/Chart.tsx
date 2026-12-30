import { useEffect, useRef } from 'react'
import uPlot from 'uplot'
import 'uplot/dist/uPlot.min.css'
import { formatCount, formatDuration, formatElapsedTick, formatPercent, formatRate } from '../format'
import { byteTicks, formatClock, lineStyle, type Band } from '../series'

export type ChartLine = {
  label: string
  index: number
  points?: boolean
  stroke?: string // 있으면 장비 색 대신 이 색
  dash?: number[]
}

export type BandLegendItem = { label: string; color: string }

const HEIGHT = 220
const AXIS_WIDTH = 90 // "100.0%"와 "999.9 MB/s"가 잘리지 않을 너비
// 가로축 눈금 간격은 최소 1초부터, 긴 측정(24시간)까지
const TIME_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 14400, 21600, 43200, 86400]
const BAND_COLOR = 'rgba(120, 120, 120, 0.16)' // 측정 공백 배경

// 그래프. 장비 목록이 바뀔 때만 다시 만들고, 값이 바뀌면 setData로 맞춘다. 화면을 떠나면 destroy한다.
// range가 있으면 가로축을 그 구간으로 고정한다. xMode가 "elapsed"면 가로축은 지난 시간("1분 30초")이다.
// bands는 측정 공백 배경으로 칠한다(결과 화면만).
// syncKey가 있으면 같은 키의 그래프끼리 가로축(시간)을 맞추고 마우스 위치를 공유한다(세로축은 맞추지 않는다).
// plain이면 바이트 단위 없이 그냥 숫자로 보인다(개수, 밀리초).
// onZoomChange가 있으면 확대 모드다. 가로축을 고정 범위로 두지 않아 끌어서 확대하고 두 번 눌러 되돌릴 수 있다.
// 확대 모드의 현재 확대 범위(zoom)는 그래프를 만들 때 적용하고, 확대가 바뀔 때마다 onZoomChange로 알린다.
// 기준선: 가는 점선과 오른쪽 끝의 글자. 색은 index.css의 경고 색 변수를 읽는다(캔버스는 변수를 직접 못 읽는다).
function drawThreshold(u: uPlot, limit: number) {
  const { left, top, width, height } = u.bbox
  const y = u.valToPos(limit, 'y', true)
  if (y < top || y > top + height) {
    return
  }
  const color = getComputedStyle(document.documentElement).getPropertyValue('--warn').trim() || 'CanvasText'
  u.ctx.save()
  u.ctx.strokeStyle = color
  u.ctx.fillStyle = color
  u.ctx.lineWidth = 1
  u.ctx.setLineDash([4, 4])
  u.ctx.beginPath()
  u.ctx.moveTo(left, y)
  u.ctx.lineTo(left + width, y)
  u.ctx.stroke()
  u.ctx.setLineDash([])
  u.ctx.font = '12px system-ui, sans-serif'
  u.ctx.textAlign = 'right'
  u.ctx.textBaseline = 'bottom'
  u.ctx.fillText(`${limit}%`, left + width - 4, y - 2)
  u.ctx.restore()
}

export function LineChart({
  data,
  lines,
  percent,
  range,
  bands = [],
  bandLegend = [],
  xMode = 'clock',
  syncKey,
  plain = false,
  zoom = null,
  onZoomChange,
  label,
  threshold,
}: {
  data: uPlot.AlignedData
  lines: ChartLine[]
  label?: string // 그래프가 무엇인지 알리는 이름. 없으면 선 이름으로 만든다
  percent: boolean
  range?: [number, number]
  bands?: Band[]
  bandLegend?: BandLegendItem[]
  xMode?: 'clock' | 'elapsed'
  syncKey?: string
  plain?: boolean
  zoom?: [number, number] | null
  onZoomChange?: (min: number, max: number) => void
  threshold?: number // 기준선(%). 있으면 가는 점선과 끝의 글자로 긋는다
}) {
  const zoomMode = onZoomChange !== undefined
  const zoomRef = useRef(zoom)
  const zoomChangeRef = useRef(onZoomChange)
  const formatValue = (value: number) => (percent ? formatPercent(value) : plain ? formatCount(value) : formatRate(value))
  const holder = useRef<HTMLDivElement>(null)
  const plot = useRef<uPlot | null>(null)
  const bandsRef = useRef(bands)
  const structure = [
    lines.map((line) => `${line.label}:${line.index}:${line.points ? 'p' : 'l'}:${line.stroke ?? ''}`).join('|'),
    range ? range.join('~') : '',
    xMode,
    syncKey ?? '',
    plain ? 'plain' : '',
    threshold === undefined ? '' : `limit${threshold}`,
  ].join('#')

  useEffect(() => {
    bandsRef.current = bands
    zoomRef.current = zoom
    zoomChangeRef.current = onZoomChange
  })

  // 장비 목록이나 가로축 구간이 바뀔 때만 다시 만든다.
  useEffect(() => {
    const element = holder.current
    if (!element) {
      return
    }
    const clock = xMode === 'clock'
    // 확대 모드는 가로축을 고정하지 않는다. 처음 범위는 자료의 양 끝(측정 구간)에서 나온다.
    let ready = false
    const zoomHooks: Partial<uPlot.Hooks.Arrays> = zoomMode
      ? {
          ready: [
            (u: uPlot) => {
              const current = zoomRef.current
              if (current) {
                u.setScale('x', { min: current[0], max: current[1] })
              }
              ready = true
            },
          ],
          setScale: [
            (u: uPlot, key: string) => {
              if (ready && key === 'x') {
                zoomChangeRef.current?.(u.scales.x.min ?? NaN, u.scales.x.max ?? NaN)
              }
            },
          ],
        }
      : {}
    const options: uPlot.Options = {
      width: element.clientWidth || 600,
      height: HEIGHT,
      cursor: syncKey ? { sync: { key: syncKey, scales: ['x', null] } } : undefined,
      scales: {
        x: range && !zoomMode ? { time: clock, range: [range[0], range[1]] } : { time: clock },
        y: percent ? { range: [0, 100] } : { range: (_u, _min, max) => [0, max > 0 ? max * 1.05 : 1] },
      },
      axes: [
        {
          values: (_u, values) => values.map((value) => (clock ? formatClock(value) : formatElapsedTick(value))),
          incrs: TIME_STEPS,
          // 눈금 사이 최소 간격(px): 시각 "10:00:00"과 경과 "2시간 30분"의 글자 너비에 맞춘다
          space: clock ? 90 : 110,
        },
        {
          size: AXIS_WIDTH,
          values: (_u, values) => values.map((value) => formatValue(value)),
          // 바이트 축은 1024의 배수 눈금으로 나눈다. 백분율과 개수 축은 uPlot의 눈금을 쓴다
          splits:
            percent || plain
              ? undefined
              : (_u, _axis, scaleMin, scaleMax) => byteTicks(scaleMax).filter((tick) => tick >= scaleMin && tick <= scaleMax),
        },
      ],
      series: [
        // 가로축 값은 시:분:초 또는 지난 시간으로 보인다
        {
          label: clock ? '시각' : '경과',
          value: (_u, value) => (value == null ? '-' : clock ? formatClock(value) : formatDuration(value)),
        },
        ...lines.map((line) => {
          const style = lineStyle(line.index)
          return {
            label: line.label,
            stroke: line.stroke ?? style.stroke,
            dash: line.dash ?? style.dash,
            width: 1.5,
            points: { show: line.points ?? false, size: 6 },
            value: (_u: uPlot, value: number | null) => (value == null ? '-' : formatValue(value)),
          }
        }),
      ],
      hooks: {
        ...zoomHooks,
        draw: threshold === undefined ? [] : [(u: uPlot) => drawThreshold(u, threshold)],
        drawClear: [
          (u: uPlot) => {
            const { left, top, width, height } = u.bbox
            u.ctx.save()
            for (const band of bandsRef.current) {
              u.ctx.fillStyle = band.color ?? BAND_COLOR
              const from = Math.max(left, u.valToPos(band.start, 'x', true))
              const to = Math.min(left + width, u.valToPos(band.end, 'x', true))
              if (to > from) {
                u.ctx.fillRect(from, top, to - from, height)
              }
            }
            u.ctx.restore()
          },
        ],
      },
    }
    const created = new uPlot(options, data, element)
    plot.current = created
    return () => {
      created.destroy()
      plot.current = null
    }
    // data는 아래 효과가 setData로 맞춘다. 여기서는 구조가 바뀔 때만 다시 만든다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [structure, percent, plain, zoomMode])

  useEffect(() => {
    plot.current?.setData(data)
  }, [data])

  // 창 너비가 바뀌면 그래프 너비를 맞춘다.
  useEffect(() => {
    const element = holder.current
    if (!element || typeof ResizeObserver === 'undefined') {
      return
    }
    const observer = new ResizeObserver(() => {
      // 숨긴 그래프는 폭이 0이다. 0일 때는 그리지 않고, 다시 보이면 폭을 맞춘다.
      const width = element.clientWidth
      if (width > 0) {
        plot.current?.setSize({ width, height: HEIGHT })
      }
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  return (
    <>
      <div
        ref={holder}
        className="chart"
        role="img"
        aria-label={label ?? `${lines.map((line) => line.label).join(', ')} 그래프`}
      />
      {bandLegend.length > 0 && (
        <ul className="band-legend">
          {bandLegend.map((item) => (
            <li key={item.label}>
              <span className="swatch" style={{ background: item.color }} aria-hidden="true" /> {item.label}
            </li>
          ))}
        </ul>
      )}
    </>
  )
}
