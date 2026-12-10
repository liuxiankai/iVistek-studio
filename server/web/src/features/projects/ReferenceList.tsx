import { RouteLink } from '../../lib/navigation'
import { view } from '../../lib/viewModel'
export interface DataReference {
  kind: string
  id: string
  name: string
  label: string
  href: string
  state: string
  via_id: string
  via_name: string
}
type Props = { items: DataReference[] } & { onNavigate?: (...args: []) => void }
export default view<Props>((props) => {
  const states: Record<string, string> = {
    queued: '排队中',
    running: '执行中',
    preparing: '准备中',
    transferring: '传输中',
    collecting: '接收结果中',
    cancelling: '取消中',
    cancelled: '已取消',
    succeeded: '已完成',
    failed: '失败',
    interrupted: '已中断',
    partial: '部分完成',
  }

  return () => {
    const { items } = props
    return (
      <>
        <ul>
          {(items ?? []).map((item) => (
            <li key={`${item.kind}:${item.id}`}>
              {item.href ? (
                <RouteLink
                  to={item.href}
                  onClick={() => {
                    props.onNavigate?.()
                  }}
                >
                  {item.label}
                  {'：'}
                  {item.name}
                </RouteLink>
              ) : (
                <span>
                  {item.label}
                  {'：'}
                  {item.name}
                </span>
              )}
              {item.state ? (
                <span>
                  {' · '}
                  {states[item.state] ?? item.state}
                </span>
              ) : null}
              {item.via_name ? (
                <div>
                  {' 通过数据集「'}
                  {item.via_name}
                  {'」间接引用；保留其版本快照以便追溯。 '}
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      </>
    )
  }
})
