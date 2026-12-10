import { Disclosure } from '../../components/Disclosure'
import { Flex, Typography } from 'antd'
import { Database, HardDrive, RefreshCw } from 'lucide-react'
import { ActionButton, AlertBox } from '../../components/controls'
import { message, request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import { afterMount, derive, onDispose, state, view } from '../../lib/viewModel'
import type { DatasetVersion } from '../datasets/api'
import {
  bytes,
  identity,
  type StorageOverview,
  type StorageResource,
} from '../system/useTrainingCleanup'
type Props = { projectId: string; taskId: string; datasetId: string } & {}
export default view<Props>((props) => {
  const version = state<DatasetVersion>(),
    storage = state<StorageOverview>()
  const versionError = state(''),
    storageError = state(''),
    busy = state(false)
  let controller: AbortController | undefined
  const resources = derive(() => [
    ...new Map((storage.value?.items ?? []).map((item) => [identity(item), item])).values(),
  ])
  const shared = derive(() =>
    resources.value.filter((item) => ['package', 'blob'].includes(item.kind)),
  )
  const independent = derive(() =>
    resources.value.filter((item) => item.tasks.some((task) => task.id === props.taskId)),
  )
  const copies = derive(() => independent.value.filter((item) => item.kind === 'dataset'))
  const results = derive(() =>
    independent.value.filter((item) => ['outputs', 'records'].includes(item.kind)),
  )
  function amount(items: StorageResource[], remoteRequired = false) {
    if (!storage.value || !items.length || items.every((item) => item.bytes === null)) return '未知'
    const total = items.reduce((sum, item) => sum + (item.bytes ?? 0), 0)
    const incomplete =
      items.some((item) => !item.complete || item.bytes === null) ||
      (remoteRequired && storage.value.trainer_state !== 'available')
    return `${bytes(total)}${incomplete ? '（部分统计）' : ''}`
  }
  async function load() {
    controller?.abort()
    const active = new AbortController()
    controller = active
    busy.value = true
    version.value = undefined
    storage.value = undefined
    versionError.value = ''
    storageError.value = ''
    await Promise.all([
      request<DatasetVersion>(`/projects/${props.projectId}/datasets/${props.datasetId}`, {
        signal: active.signal,
      })
        .then((result) => {
          if (result?.id !== props.datasetId || !result.report?.splits)
            throw new Error('版本信息不完整，请重试')
          if (!active.signal.aborted) version.value = result
        })
        .catch((cause) => {
          if (!active.signal.aborted) versionError.value = message(cause)
        }),
      request<StorageOverview>(`/storage/training?task=${props.taskId}`, {
        signal: active.signal,
        timeoutMs: 20000,
      })
        .then((result) => {
          if (
            !Array.isArray(result?.items) ||
            result.items.some(
              (item) =>
                !Array.isArray(item.tasks) ||
                typeof item.kind !== 'string' ||
                typeof item.key !== 'string',
            )
          )
            throw new Error('占用信息不完整，请重试')
          if (!active.signal.aborted) storage.value = result
        })
        .catch((cause) => {
          if (!active.signal.aborted) storageError.value = message(cause)
        }),
    ])
    if (!active.signal.aborted) busy.value = false
  }
  afterMount(load)
  onDispose(() => controller?.abort())
  const bindings = { busy, version, versionError, storageError, storage, copies, shared, results }
  return () => {
    const busy = bindings.busy.value
    const version = bindings.version.value
    const versionError = bindings.versionError.value
    const storageError = bindings.storageError.value
    const storage = bindings.storage.value
    const copies = bindings.copies.value
    const shared = bindings.shared.value
    const results = bindings.results.value
    const { projectId, datasetId, taskId } = props
    return (
      <>
        <Flex component="section" vertical gap={12} aria-label="训练数据来源与占用">
          <Flex component="header" justify="space-between" wrap align="center" gap={8}>
            <Typography.Title level={5} style={{ marginBlock: 0 }}>
              <Database size={17} />
              {'训练数据'}
            </Typography.Title>
            <ActionButton text disabled={busy} loading={busy} onClick={load}>
              <RefreshCw size={14} />
              {'刷新来源与占用'}
            </ActionButton>
          </Flex>
          <Flex wrap gap="small">
            <span>{'使用的数据集'}</span>
            <RouteLink to={`/projects/${projectId}/datasets?version=${datasetId}`}>
              {version?.name ?? '查看训练所用版本'}
            </RouteLink>
            {version?.source_validation_id ? (
              <RouteLink
                to={{
                  path: `/projects/${projectId}/validation`,
                  query: { view: 'reviews', run: version.source_validation_id },
                }}
              >
                {'查看来源复核'}
              </RouteLink>
            ) : null}
            {version ? (
              <span>
                {'训练 '}
                {version.report.splits.train}
                {' 张 · 验证 '}
                {version.report.splits.val}
                {' 张 · 测试 '}
                {version.report.splits.test}
                {' 张'}
              </span>
            ) : null}
          </Flex>
          {versionError ? (
            <AlertBox type="warning" showIcon={false}>
              {'版本详情暂不可读取：'}
              {versionError}
            </AlertBox>
          ) : null}
          {busy ? <p>{'正在查询数据来源与文件占用…'}</p> : null}
          <Disclosure label={<> 存储占用 </>}>
            {storageError ? (
              <AlertBox type="warning" showIcon={false}>
                {'缓存占用未知：'}
                {storageError}
              </AlertBox>
            ) : null}
            {storage ? (
              <>
                {storage.trainer_state !== 'available' ? (
                  <AlertBox type="warning" showIcon={false}>
                    {'训练端暂不可访问，图片副本及模型结果的占用未知；平台数据包仍可查看。'}
                  </AlertBox>
                ) : null}
                <Flex wrap gap="large">
                  <Flex vertical gap={4}>
                    <span>{'任务图片副本'}</span>
                    <strong>{amount(copies)}</strong>
                    <Typography.Text type="secondary">{'任务独立保存的解压数据'}</Typography.Text>
                  </Flex>
                  <Flex vertical gap={4}>
                    <span>{'关联共用数据包'}</span>
                    <strong>{amount(shared, true)}</strong>
                    <Typography.Text type="secondary">
                      {'资源去重统计，不是此任务独占'}
                    </Typography.Text>
                  </Flex>
                  <Flex vertical gap={4}>
                    <span>{'模型、结果与日志'}</span>
                    <strong>{amount(results)}</strong>
                    <Typography.Text type="secondary">{'清理缓存时保留'}</Typography.Text>
                  </Flex>
                </Flex>
              </>
            ) : null}
            <Flex component="footer" wrap gap={8} style={{ marginTop: 12 }}>
              <span>{'缓存清理后可重新生成，原图与版本仍保留。'}</span>
              <RouteLink to={`/system/storage?section=training&task=${taskId}`}>
                <HardDrive size={15} />
                {'查看此任务缓存'}
              </RouteLink>
            </Flex>
          </Disclosure>
        </Flex>
      </>
    )
  }
})
