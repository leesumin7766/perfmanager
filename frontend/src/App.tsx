import { Shell } from './components/Shell'
import { useRoute } from './hooks'
import { ComparePage } from './pages/ComparePage'
import { NotFoundPage } from './pages/NotFoundPage'
import { RunPage } from './pages/RunPage'
import { ProjectPage } from './pages/ProjectPage'
import { ProjectsPage } from './pages/ProjectsPage'
import { AiPage } from './pages/AiPage'

export default function App() {
  const route = useRoute()
  let page
  switch (route.name) {
    case 'home':
      page = <ProjectsPage />
      break
    case 'project':
      page = <ProjectPage key={route.id} id={route.id} tab={route.tab} />
      break
    case 'run':
      page = <RunPage key={route.id} id={route.id} />
      break
    case 'compare':
      page = <ComparePage id={route.id} base={route.base} other={route.other} />
      break
    case 'ai':
      page = <AiPage />
      break
    default:
      page = <NotFoundPage />
  }
  return <Shell>{page}</Shell>
}
