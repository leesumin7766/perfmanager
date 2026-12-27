import { useEffect, useRef } from 'react'
import uPlot from 'uplot'
import 'uplot/dist/uPlot.min.css'
import { formatDuration, formatElapsedTick, formatPercent, formatRate } from '../format'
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
export function LineChart({
  data,
  lines,
  percent,
  range,
  bands = [],
  bandLegend = [],
  xMode = 'clock',
}: {
  data: uPlot.AlignedData
  lines: ChartLine[]
  percent: boolean
  range?: [number, number]
  bands?: Band[]
  bandLegend?: BandLegendItem[]
  xMode?: 'clock' | 'elapsed'
}) {
  const holder = useRef<HTMLDivElement>(null)
  const plot = useRef<uPlot | null>(null)
  const bandsRef = useRef(bands)
  const structure = [
    lines.map((line) => `${line.label}:${line.index}:${line.points ? 'p' : 'l'}:${line.stroke ?? ''}`).join('|'),
    range ? range.join('~') : '',
    xMode,
  ].join('#')

  useEffect(() => {
    bandsRef.current = bands
  })

  // 장비 목록이나 가로축 구간이 바뀔 때만 다시 만든다.
  useEffect(() => {
    const element = holder.current
    if (!element) {
      return
    }
    const clock = xMode === 'clock'
    const options: uPlot.Options = {
      width: element.clientWidth || 600,
      height: HEIGHT,
      scales: {
        x: range ? { time: clock, range: [range[0], range[1]] } : { time: clock },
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
          values: (_u, values) => values.map((value) => (percent ? formatPercent(value) : formatRate(value))),
          // 바이트 축은 1024의 배수 눈금으로 나눈다
          splits: percent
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
            value: (_u: uPlot, value: number | null) =>
              value == null ? '-' : percent ? formatPercent(value) : formatRate(value),
          }
        }),
      ],
      hooks: {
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
  }, [structure, percent])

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
      plot.current?.setSize({ width: element.clientWidth || 600, height: HEIGHT })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  return (
    <>
      <div ref={holder} className="chart" />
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
