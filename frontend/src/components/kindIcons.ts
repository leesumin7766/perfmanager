// 장비 종류의 아이콘 이름. 화면 부품이 아니라 판단이라 여기 둔다(MapIcons.tsx는 그림만 그린다).
import type { MapKind } from '../map'
import type { IconName } from './ui'

// 장비 목록과 시작 칸의 작은 아이콘. 맵의 종류와 같은 모양을 쓴다.
export function iconNameOf(kind: MapKind): IconName {
  switch (kind) {
    case 'windows':
      return 'pc'
    case 'mac':
      return 'laptop'
    case 'vm':
      return 'vm'
    default:
      return 'server'
  }
}
