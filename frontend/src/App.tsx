import { Shell } from './components/Shell'
import { useRoute } from './hooks'
import { ComparePage } from './pages/ComparePage'
import { NotFoundPage } from './pages/NotFoundPage'
import { RunPage } from './pages/RunPage'
import { ProjectPage } from './pages/ProjectPage'
import { ProjectsPage } from './pages/ProjectsPage'
import { SeriesResultPage } from './pages/SeriesResultPage'

export default function App() {
  const route = useRoute()
  let page
  switch (route.name) {
    case 'home':
      page = <ProjectsPage />
      break
    case 'project':
      page = <ProjectPage key={route.id} id={route.id} tab={route.tab} again={route.again} prefill={route.prefill} />
      break
    case 'run':
      page = <RunPage key={route.id} id={route.id} view={route.view ?? null} />
      break
    case 'seriesResult':
      page = <SeriesResultPage key={`${route.id}-${route.first}`} projectId={route.id} first={route.first} />
      break
    case 'compare':
      page = <ComparePage id={route.id} base={route.base} other={route.other} view={route.view ?? null} />
      break
    default:
      page = <NotFoundPage />
  }
  return <Shell>{page}</Shell>
}
