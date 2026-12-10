import { Input } from 'antd'
import { Card, Button, Flex, Typography } from 'antd'
import { Check, Search, X } from 'lucide-react'
import { createPortal } from 'react-dom'
import { afterMount, afterPaint, derive, onDispose, state, view } from '../../lib/viewModel'
import { type Category, categoryLabel } from '../projects/api'
type Props = {
  x: number
  y: number
  categories: Pick<Category, 'id' | 'name' | 'description' | 'color'>[]
  selected: string
} & { onChoose?: (...args: [id: string]) => void; onClose?: (...args: []) => void }
export default view<Props>((props) => {
  const panel = state<HTMLElement>()
  const search = state('')
  const highlighted = state(props.selected)
  let observer: ResizeObserver | undefined
  const position = state({ left: props.x + 12, top: props.y + 12 })
  const items = derive(() =>
    props.categories.filter((item) =>
      categoryLabel(item).toLowerCase().includes(search.value.trim().toLowerCase()),
    ),
  )
  function place() {
    const rect = panel.value?.getBoundingClientRect()
    if (!rect) return
    position.value = {
      left: Math.max(8, Math.min(props.x + 12, innerWidth - rect.width - 8)),
      top: Math.max(
        8,
        props.y + 12 + rect.height <= innerHeight - 8 ? props.y + 12 : props.y - rect.height - 12,
      ),
    }
  }
  function outside(event: PointerEvent | React.PointerEvent) {
    if (!panel.value?.contains(event.target as Node)) props.onClose?.()
  }
  function key(event: KeyboardEvent) {
    if (event.isComposing || event.type !== 'keydown') return
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopImmediatePropagation()
      props.onClose?.()
      return
    }
    if ((event.target as HTMLElement)?.closest('input,textarea,[contenteditable="true"]')) return
    if (event.ctrlKey || event.metaKey || event.altKey) {
      props.onClose?.()
      return
    }
    const digit = /^[1-9]$/.test(event.key) ? props.categories[Number(event.key) - 1] : undefined
    if (digit) {
      event.preventDefault()
      event.stopImmediatePropagation()
      props.onChoose?.(digit.id)
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      event.stopImmediatePropagation()
      const index = items.value.findIndex((item) => item.id === highlighted.value)
      highlighted.value =
        items.value[
          (index + (event.key === 'ArrowDown' ? 1 : -1) + items.value.length) % items.value.length
        ]?.id ?? ''
      void afterPaint(() => {
        const button = panel.value?.querySelector<HTMLElement>('[data-highlighted="true"]')
        button?.focus({ preventScroll: true })
        button?.scrollIntoView({ block: 'nearest' })
      })
    } else if (
      event.key === 'Enter' &&
      event.target === document.activeElement &&
      !(event.target as HTMLElement)?.closest('button')
    ) {
      event.preventDefault()
      event.stopImmediatePropagation()
      props.onChoose?.(
        items.value.find((item) => item.id === highlighted.value)?.id ?? props.selected,
      )
    } else if (['a', 'd', 'b', 'v', 'h', 'Delete', 'Backspace', ' '].includes(event.key))
      props.onClose?.()
  }
  afterMount(() => {
    place()
    observer = new ResizeObserver(place)
    if (panel.value) observer.observe(panel.value)
    document.addEventListener('pointerdown', outside, true)
    window.addEventListener('keydown', key, true)
    window.addEventListener('resize', place)
  })
  onDispose(() => {
    observer?.disconnect()
    document.removeEventListener('pointerdown', outside, true)
    window.removeEventListener('keydown', key, true)
    window.removeEventListener('resize', place)
  })
  const bindings = { panel, position, search, items, highlighted }
  return () => {
    const position = bindings.position.value
    const search = bindings.search.value
    const items = bindings.items.value

    const highlighted = bindings.highlighted.value
    const { categories, selected } = props
    return (
      <>
        {createPortal(
          <>
            {' '}
            <Card
              size="small"
              ref={bindings.panel.bind}
              role="dialog"
              aria-label="新标注类别"
              onWheel={(event) => {
                event.stopPropagation()
              }}
              style={Object.assign(
                {},
                {
                  position: 'fixed' as const,
                  zIndex: 1100,
                  width: 248,
                  maxHeight: '75vh',
                  overflow: 'auto',
                  left: `${position.left}px`,
                  top: `${position.top}px`,
                },
              )}
            >
              <header>
                <strong>{'选择类别'}</strong>
                <Button
                  htmlType="button"
                  aria-label="关闭类别列表"
                  title="保留当前类别（Esc）"
                  onClick={() => {
                    props.onClose?.()
                  }}
                >
                  <X size={15} />
                </Button>
              </header>
              {categories.length > 8 ? (
                <label>
                  <Search size={14} />
                  <Input
                    value={search}
                    onChange={(event) => {
                      bindings.search.value = event.currentTarget.value
                    }}
                    aria-label="搜索新标注类别"
                    placeholder="搜索类别"
                  />
                </label>
              ) : null}
              <Flex vertical gap="middle">
                {(items ?? []).map((item) => (
                  <Button
                    key={item.id}
                    htmlType="button"
                    aria-label={`新标注选择 ${categoryLabel(item)}`}
                    aria-pressed={item.id === selected}
                    data-highlighted={item.id === highlighted}
                    onMouseEnter={() => {
                      bindings.highlighted.value = item.id
                    }}
                    onClick={() => {
                      props.onChoose?.(item.id)
                    }}
                  >
                    <span style={Object.assign({}, { background: item.color })} />
                    <span>
                      <strong>{item.name}</strong>
                      {item.description ? (
                        <Typography.Text type="secondary">{item.description}</Typography.Text>
                      ) : null}
                    </span>
                    {item.id === selected ? <Check size={14} /> : null}
                    {categories.indexOf(item) < 9 ? (
                      <kbd>{categories.indexOf(item) + 1}</kbd>
                    ) : null}
                  </Button>
                ))}
                {!items.length ? <p>{'没有匹配的类别'}</p> : null}
              </Flex>
              <footer>{'1–9 选择 · Esc 保留当前类别'}</footer>
            </Card>
          </>,
          document.body,
        )}
      </>
    )
  }
})
