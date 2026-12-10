import { Select } from 'antd'
import { Flex } from 'antd'
import AppDialog from '../../components/AppDialog'
import { ActionButton } from '../../components/controls'
import { message, request } from '../../lib/http'
import { afterMount, state, view } from '../../lib/viewModel'
import { type Application, observationText, type Result } from './types'

type Props = { base: string; application: Application } & { onClose?: (...args: []) => void }
export default view<Props>((props) => {
  const list = state<Result[]>([]),
    selected = state<Result>(),
    frame = state(0),
    loading = state(true),
    error = state('')
  const path = props.base + '/apps/' + props.application.id + '/results'
  function select(value: Result) {
    selected.value = value
    frame.value = value.items?.[0]?.frame || 0
  }
  afterMount(async () => {
    try {
      list.value = await request<Result[]>(path)
      if (list.value[0]) select(list.value[0])
    } catch (e) {
      error.value = message(e)
    } finally {
      loading.value = false
    }
  })
  const bindings = { error, loading, selected, list, frame }
  return () => {
    const error = bindings.error.value
    const loading = bindings.loading.value
    const selected = bindings.selected.value
    const list = bindings.list.value
    const frame = bindings.frame.value

    const { application } = props
    return (
      <>
        <AppDialog
          title={application.draft.name + ' · 最近检测'}
          wide
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            {error ? (
              <p role="alert">{error}</p>
            ) : loading ? (
              <p>{'读取检测结果中…'}</p>
            ) : !selected ? (
              <p>{'设备尚未返回本应用的检测结果。'}</p>
            ) : (
              <>
                <Flex component="label" vertical gap={4}>
                  {'最近完成的工件'}
                  <Select
                    aria-label="最近完成的工件"
                    virtual={false}
                    value={selected.request_id}
                    onChange={(value: string) => {
                      select(list.find((r) => r.request_id === value)!)
                    }}
                  >
                    {(list ?? []).map((r) => (
                      <Select.Option key={r.request_id} value={r.request_id}>
                        {r.state === 'failed' ? '检测中断' : r.passed ? '合格' : '不合格'}
                        {' · '}
                        {r.request_id}
                      </Select.Option>
                    ))}
                  </Select>
                </Flex>
                <p>
                  {'发布 v'}
                  {selected.version}
                  {' · 共 '}
                  {selected.frame}
                  {' 帧'}
                </p>
                {selected.error ? <p>{selected.error}</p> : null}
                {frame ? (
                  <img
                    src={'/api' + path + '/' + selected.request_id + '/frames/' + frame}
                    alt={'第 ' + frame + ' 帧检测依据'}
                    style={Object.assign(
                      {},
                      {
                        width: '100%',
                        maxHeight: '340px',
                        objectFit: 'contain' as const,
                        background: 'var(--ant-color-fill-tertiary)',
                        borderRadius: '8px',
                      },
                    )}
                  />
                ) : null}
                {(selected.items ?? []).map((i) => (
                  <div key={i.node_id || i.name}>
                    <div>
                      <b>
                        {i.name}
                        {' · '}
                        {i.passed ? '通过' : '未通过'}
                      </b>
                      <ActionButton
                        text
                        onClick={() => {
                          bindings.frame.value = i.frame
                        }}
                      >
                        {'查看第 '}
                        {i.frame}
                        {' 帧'}
                      </ActionButton>
                    </div>
                    {(i.observations ?? []).map((o, idx) => (
                      <p key={idx}>
                        {observationText(o)}
                        {' · '}
                        {o.passed ? '通过' : '未通过'}
                      </p>
                    ))}
                  </div>
                ))}
              </>
            )}
          </Flex>
        </AppDialog>
      </>
    )
  }
})
