import { useEffect } from 'react'
import { NavLink, Link, useLocation } from 'react-router-dom'
import { Settings, Gamepad2, Video } from 'lucide-react'

const navigation = [
  { to: '/guide', label: '游戏攻略', icon: Gamepad2 },
  { to: '/link', label: '视频总结', icon: Video },
  { to: '/settings', label: '偏好设置', icon: Settings },
]
const titles = { settings: '偏好设置', guide: '游戏攻略', link: '视频总结', upload: '视频总结', processing: '视频总结', report: '视频总结', history: '视频总结', library: '知识库', editor: '编辑器' }

export default function AppShell({ children }) {
  const { pathname } = useLocation()
  const section = pathname.split('/')[1]
  useEffect(() => { window.scrollTo(0, 0) }, [pathname])
  return (
    <div className="app-shell">
      <a className="skip-link" href="#workspace-content">跳转到内容</a>
      <aside className="app-sidebar">
        <Link to="/guide" className="brand-lockup" aria-label="GameGuide AI 游戏攻略">
          <span className="brand-mark"><img src="/favicon-32.png" alt="" width="32" height="32" /></span>
          <span>GameGuide AI<span className="brand-caption">游戏攻略生成工具</span></span>
        </Link>
        <Link to="/guide" className="sidebar-create">新建攻略</Link>
        <div className="nav-caption">功能</div>
        <nav className="workspace-nav" aria-label="主导航">
          {navigation.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} aria-label={label} title={label}
              className={({ isActive }) => `nav-item ${isActive ? 'is-active' : ''}`}>
              <Icon size={18} /><span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-note">
            <span className="note-line" />
            <p>基于 VideoDevour 二次开发<br />本地离线运行，无需服务器</p>
            <span>GUIDE · LOCAL · OFFLINE</span>
          </div>
          <div className="workspace-identity">
            <span>G</span>
            <div>
              GameGuide AI
              <small>基于 <a href="https://github.com/datawhalechina/video-devour" target="_blank" rel="noreferrer">VideoDevour</a> 二次开发</small>
            </div>
          </div>
        </div>
      </aside>
      <div className={`app-body ${section.startsWith('editor') ? 'editor-workspace' : ''}`}>
        <header className="workspace-topbar">
          <div className="breadcrumbs"><span>GameGuide AI</span><strong>{titles[section] || '游戏攻略'}</strong></div>
          <Link to="/guide" className="topbar-library">新建攻略</Link>
        </header>
        <div id="workspace-content" className="workspace-content" tabIndex={-1}>{children}</div>
      </div>
    </div>
  )
}
