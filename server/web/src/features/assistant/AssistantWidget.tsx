import { Card } from 'antd'
import { Button } from 'antd'

import AssistantPanel from './AssistantPanel'
import { Maximize2, MessageSquare, Minimize2, X } from 'lucide-react'

import { createPortal } from 'react-dom'
import { ActionButton, DynamicIcon } from '../../components/controls'
import { activeRoute } from '../../lib/navigation'
import { afterPaint, derive, observe, state, view } from '../../lib/viewModel'
import { getProject } from '../projects/api'
import { assistantWindow, openAssistant } from './state'

type Props = {} & {}
export default view<Props>(() => {
  const route = activeRoute()
  const projectName = state('')
  const dialog = state<HTMLElement>()
  const launcher = state<HTMLButtonElement | HTMLAnchorElement>()
  const isStandalone = derive(() => route.path === '/assistant')
  observe(
    () => assistantWindow.projectId,
    async (id) => {
      projectName.value = ''
      if (!id) return
      try {
        const project = await getProject(id)
        if (assistantWindow.projectId === id) projectName.value = project.name
      } catch {
        if (assistantWindow.projectId === id) projectName.value = '项目不可用，请清除上下文'
      }
    },
  )
  function open() {
    // Retain an explicitly selected context when reopening, even after page navigation.
    if (!assistantWindow.mounted && typeof route.params.projectId === 'string')
      openAssistant(route.params.projectId)
    else openAssistant()
  }
  function close() {
    assistantWindow.open = false
    void afterPaint(() => launcher.value?.focus())
  }
  function clearContext() {
    assistantWindow.projectId = ''
    assistantWindow.images = []
  }
  function keyDown(event: KeyboardEvent | React.KeyboardEvent) {
    if (event.key === 'Escape') close()
    if (event.key !== 'Tab' || !assistantWindow.expanded) return
    const items = Array.from(
      dialog.value?.querySelectorAll<HTMLElement>(
        'button:not([disabled]),a[href],input:not([disabled]),textarea:not([disabled]),[tabindex="0"]',
      ) || [],
    ).filter((el) => el.getClientRects().length)
    const first = items[0],
      last = items.at(-1)
    if (
      event.shiftKey &&
      (document.activeElement === first || document.activeElement === dialog.value)
    ) {
      event.preventDefault()
      last?.focus()
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault()
      first?.focus()
    }
  }
  function followLink(event: MouseEvent | React.MouseEvent) {
    const link = event.target instanceof Element ? event.target.closest('a[href]') : null
    const href = link?.getAttribute('href')
    if (href?.startsWith('/') && !href.startsWith('//') && !event.ctrlKey && !event.metaKey) close()
  }
  observe(
    () => assistantWindow.open,
    async (open) => {
      if (open) {
        await afterPaint()
        dialog.value?.focus()
      }
    },
  )
  const bindings = { isStandalone, launcher, dialog, projectName }
  return () => {
    const isStandalone = bindings.isStandalone.value

    const projectName = bindings.projectName.value

    return (
      <>
        <>
          {!assistantWindow.open && !isStandalone ? (
            <Button
              ref={bindings.launcher.bind}
              size="small"
              type="text"
              aria-label="打开 AI 助手"
              onClick={open}
            >
              <MessageSquare size={16} />
              AI 助手
            </Button>
          ) : null}
        </>
        {createPortal(
          <>
            {' '}
            <>
              {assistantWindow.mounted ? (
                <Card
                  size="small"
                  ref={bindings.dialog.bind}
                  role="dialog"
                  aria-modal={assistantWindow.expanded}
                  aria-label="AI 助手对话窗口"
                  tabIndex={-1}
                  onKeyDown={(event) => {
                    event.stopPropagation()
                    keyDown(event)
                  }}
                  onClick={followLink}
                  style={Object.assign(
                    {},
                    {
                      position: 'fixed' as const,
                      right: 16,
                      bottom: 16,
                      zIndex: 1000,
                      width: assistantWindow.expanded ? 'calc(100vw - 32px)' : 'min(440px, 94vw)',
                      maxHeight: '90dvh',
                      overflow: 'auto',
                    },
                    assistantWindow.open && !isStandalone ? {} : { display: 'none' },
                  )}
                >
                  <AssistantPanel
                    full={assistantWindow.expanded}
                    visible={assistantWindow.open && !isStandalone}
                    contextProjectId={assistantWindow.projectId}
                    contextProjectName={projectName}
                    images={assistantWindow.images}
                    initialThread={assistantWindow.thread}
                    onThread={(event) => {
                      assistantWindow.thread = event
                    }}
                    onClearContext={clearContext}
                    windowControls={
                      <>
                        <ActionButton
                          text
                          aria-label={assistantWindow.expanded ? '缩小对话窗口' : '全屏对话'}
                          title={assistantWindow.expanded ? '缩小' : '全屏'}
                          onClick={() => {
                            assistantWindow.expanded = !assistantWindow.expanded
                          }}
                        >
                          <DynamicIcon
                            icon={assistantWindow.expanded ? Minimize2 : Maximize2}
                            size={17}
                          />
                        </ActionButton>
                        <ActionButton
                          text
                          aria-label="收起 AI 助手"
                          title="收起，后台任务继续"
                          onClick={close}
                        >
                          <X size={18} />
                        </ActionButton>
                      </>
                    }
                  />
                </Card>
              ) : null}
            </>
          </>,
          document.body,
        )}
      </>
    )
  }
})
