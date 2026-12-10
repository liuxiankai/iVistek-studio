import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  Collapse,
  Flex,
  Form,
  Input,
  InputNumber,
  Modal,
  Row,
  Select,
  Steps,
  Tag,
  Typography,
} from 'antd'
import { message, request } from '../../lib/http'
import { afterMount, derive, observe, onDispose, state, view } from '../../lib/viewModel'
import { type ImportBatch, projectPath } from '../projects/api'
import type { ValidationRun } from '../validation/api'
import type { DatasetOptions, DatasetPreview, DatasetVersion } from './api'
import DatasetReportView from './DatasetReport'
import ReviewChanges from './ReviewChanges'

type Props = {
  projectId: string
  base?: DatasetVersion | null
  run?: ValidationRun | null
} & { onClose?: (...args: []) => void; onCreated?: (...args: [version: DatasetVersion]) => void }
export default view<Props>((props) => {
  const name = state(''),
    description = state(''),
    batches = state<ImportBatch[]>([]),
    batchIds = state<string[]>([])
  const review = state(false)
  const excludeTrashed = state(false)
  const train = state<number | null>(props.base?.options.train_percent ?? 80),
    val = state<number | null>(props.base?.options.val_percent ?? 20),
    test = state<number | null>(props.base?.options.test_percent ?? 0),
    seed = state<number | null>(props.base?.options.seed ?? 42)
  const preview = state<DatasetPreview | null>(null),
    checking = state(false),
    saving = state(false),
    acknowledged = state(false),
    error = state(''),
    batchError = state('')
  let requestId = crypto.randomUUID(),
    controller: AbortController | undefined,
    sequence = 0
  const options = derive<DatasetOptions>(() => ({
    base_version_id: props.base?.id ?? null,
    exclude_trashed: excludeTrashed.value,
    batch_ids: batchIds.value,
    train_percent: train.value ?? 0,
    val_percent: val.value ?? 0,
    test_percent: test.value ?? 0,
    seed: seed.value ?? 42,
  }))
  const valid = derive(
    () =>
      train.value !== null &&
      val.value !== null &&
      test.value !== null &&
      seed.value !== null &&
      train.value > 0 &&
      val.value > 0 &&
      test.value >= 0 &&
      train.value + val.value + test.value === 100,
  )
  const batchOptions = derive(() =>
    batches.value.map((item) => ({ label: item.name, value: item.id })),
  )
  observe(
    options,
    () => {
      sequence++
      controller?.abort()
      checking.value = false
      preview.value = null
      review.value = false
      acknowledged.value = false
      requestId = crypto.randomUUID()
    },
    { deep: true },
  )
  observe([name, description], () => {
    requestId = crypto.randomUUID()
  })
  async function loadBatches() {
    batchError.value = ''
    try {
      batches.value = await request<ImportBatch[]>(`${projectPath(props.projectId)}/imports`)
    } catch (cause) {
      batchError.value = message(cause)
    }
  }
  async function check() {
    if (!valid.value || checking.value) return
    controller?.abort()
    controller = new AbortController()
    const current = ++sequence
    checking.value = true
    error.value = ''
    acknowledged.value = false
    try {
      const result = await request<DatasetPreview>(
        `${projectPath(props.projectId)}/datasets/preview${props.run ? '?review_run=' + encodeURIComponent(props.run.id) : ''}`,
        {
          method: 'POST',
          body: JSON.stringify(options.value),
          signal: controller.signal,
          timeoutMs: 120000,
        },
      )
      if (current === sequence) {
        preview.value = result
        review.value = true
        requestId = crypto.randomUUID()
      }
    } catch (cause) {
      if (current === sequence) {
        preview.value = null
        review.value = false
        error.value = message(cause)
      }
    } finally {
      if (current === sequence) checking.value = false
    }
  }
  async function create() {
    if (
      !preview.value ||
      checking.value ||
      preview.value.report.errors.length ||
      saving.value ||
      !name.value.trim() ||
      (preview.value.report.warnings.length && !acknowledged.value)
    )
      return
    saving.value = true
    error.value = ''
    try {
      const result = await request<DatasetVersion>(`${projectPath(props.projectId)}/datasets`, {
        method: 'POST',
        body: JSON.stringify({
          ...options.value,
          source_validation_id: props.run?.id,
          name: name.value.trim(),
          description: description.value.trim(),
          fingerprint: preview.value.fingerprint,
          request_id: requestId,
        }),
        timeoutMs: 120000,
      })
      props.onCreated?.(result)
    } catch (cause) {
      error.value = message(cause)
    } finally {
      saving.value = false
    }
  }
  afterMount(loadBatches)
  afterMount(() => {
    if (props.run) void check()
  })
  onDispose(() => {
    sequence++
    controller?.abort()
  })
  return () => {
    const { base, run, projectId } = props
    const result = preview.value
    const reviewing = review.value && !!result
    const canCreate =
      result &&
      !result.report.errors.length &&
      name.value.trim() &&
      (!result.report.warnings.length || acknowledged.value)
    const versionName = (
      <Form.Item label="版本名称" required style={{ marginBottom: 0 }}>
        <Input
          aria-label="版本名称"
          placeholder="例如：V2 现场补样"
          maxLength={80}
          value={name.value}
          onChange={(e) => {
            name.value = e.target.value
          }}
        />
      </Form.Item>
    )
    return (
      <Modal
        open
        centered
        width={reviewing && run ? 960 : 720}
        title={base ? '创建迭代版本' : '创建数据集版本'}
        keyboard={!saving.value}
        mask={{ closable: false }}
        closable={{ disabled: saving.value, 'aria-label': '关闭弹窗' }}
        onCancel={() => {
          if (!saving.value) props.onClose?.()
        }}
        styles={{
          body: { maxHeight: 'calc(100dvh - 180px)', overflowY: 'auto', paddingInlineEnd: 4 },
          footer: { borderTop: '1px solid var(--ant-color-split)', paddingTop: 16 },
        }}
        footer={
          <Flex justify={reviewing ? 'space-between' : 'end'} align="center" wrap gap="small">
            {reviewing && (
              <Button
                type="text"
                disabled={saving.value || checking.value}
                onClick={() => {
                  review.value = false
                }}
              >
                返回设置
              </Button>
            )}
            <Flex gap={8} wrap>
              <Button disabled={saving.value} onClick={() => props.onClose?.()}>
                取消
              </Button>
              {reviewing && (
                <Button
                  aria-label="重新检查"
                  disabled={saving.value}
                  loading={checking.value}
                  onClick={check}
                >
                  重新检查
                </Button>
              )}
              {reviewing ? (
                <Button
                  key="create"
                  aria-label="创建版本"
                  type="primary"
                  loading={saving.value}
                  disabled={!canCreate || checking.value}
                  onClick={create}
                >
                  创建版本
                </Button>
              ) : (
                <Button
                  key="check"
                  aria-label="运行检查"
                  type="primary"
                  loading={checking.value}
                  disabled={!valid.value}
                  onClick={check}
                >
                  运行检查
                </Button>
              )}
            </Flex>
          </Flex>
        }
      >
        <Flex vertical gap={20} style={{ paddingBlock: '12px 4px' }}>
          <Steps
            size="small"
            current={reviewing ? 1 : 0}
            items={[{ title: '版本设置' }, { title: '检查并创建' }]}
          />
          {error.value && <Alert showIcon type="error" role="alert" title={error.value} />}
          <Form
            layout="vertical"
            disabled={saving.value}
            onFinish={() => {
              if (reviewing) void create()
              else void check()
            }}
          >
            <Flex vertical gap={16}>
              {versionName}
              {reviewing && result ? (
                <>
                  {run && base && (
                    <Flex vertical gap={12}>
                      <Typography.Text type="secondary">
                        {run.name} · 基础版本 {base.name}
                      </Typography.Text>
                      {result.review_images && (
                        <ReviewChanges
                          projectId={projectId}
                          runId={run.id}
                          preview={result}
                          rows={result.review_images}
                          base={base}
                          options={options.value}
                        />
                      )}
                    </Flex>
                  )}
                  <DatasetReportView
                    report={result.report}
                    iteration={!!base}
                    confirmation={
                      !!result.report.warnings.length &&
                      !result.report.errors.length && (
                        <Checkbox
                          checked={acknowledged.value}
                          onChange={(e) => {
                            acknowledged.value = e.target.checked
                          }}
                        >
                          我已查看检查提示，确认按此方案创建版本
                        </Checkbox>
                      )
                    }
                  />
                </>
              ) : (
                <>
                  <Form.Item label="版本说明（选填）" style={{ marginBottom: 0 }}>
                    <Input.TextArea
                      aria-label="版本说明"
                      value={description.value}
                      maxLength={1000}
                      autoSize={{ minRows: 1, maxRows: 3 }}
                      placeholder="记录这次新增的数据或标注修正"
                      onChange={(e) => {
                        description.value = e.target.value
                      }}
                    />
                  </Form.Item>
                  <Form.Item
                    label="图片来源"
                    style={{ marginBottom: 0 }}
                    tooltip="可搜索最近 50 个导入批次。清空选择即使用全部批次。"
                    extra={
                      base
                        ? '所选批次用于补充新数据，基础版本已有图片仍会检查。'
                        : '纳入已保存标注和已确认无目标的图片。'
                    }
                  >
                    <Select<string[]>
                      mode="multiple"
                      allowClear
                      showSearch={{ optionFilterProp: 'label' }}
                      virtual={false}
                      maxTagCount="responsive"
                      value={batchIds.value}
                      aria-label="版本图片来源"
                      placeholder="全部导入批次"
                      options={batchOptions.value}
                      onChange={(value) => {
                        batchIds.value = value
                      }}
                    />
                  </Form.Item>
                  {batchError.value && (
                    <Alert
                      type="warning"
                      showIcon
                      title="批次读取失败，仍可使用全部批次。"
                      action={
                        <Button size="small" onClick={loadBatches}>
                          重试读取
                        </Button>
                      }
                    />
                  )}
                  <Card
                    size="small"
                    type="inner"
                    title="数据划分"
                    extra={
                      base ? (
                        <Tag>继承基础版本</Tag>
                      ) : (
                        <Typography.Text type={valid.value ? 'secondary' : 'danger'}>
                          合计 {(train.value ?? 0) + (val.value ?? 0) + (test.value ?? 0)}%
                        </Typography.Text>
                      )
                    }
                  >
                    <Flex vertical gap={12}>
                      {base ? (
                        <>
                          <Typography.Text strong style={{ overflowWrap: 'anywhere' }}>
                            {base.name}
                          </Typography.Text>
                          <Typography.Text type="secondary">
                            沿用已有图片的划分和类别序号。同一视频的新帧跟随原集合，独立新来源加入训练集。
                          </Typography.Text>
                          <Checkbox
                            checked={excludeTrashed.value}
                            onChange={(e) => {
                              excludeTrashed.value = e.target.checked
                            }}
                          >
                            从新版本排除回收站图片（可能影响评估基准）
                          </Checkbox>
                        </>
                      ) : (
                        <>
                          <Row gutter={12}>
                            {[
                              { label: '训练集', field: train, min: 1, max: 99 },
                              { label: '验证集', field: val, min: 1, max: 99 },
                              { label: '测试集', field: test, min: 0, max: 98 },
                            ].map(({ label, field, min, max }) => (
                              <Col span={8} key={label}>
                                <Form.Item label={label} style={{ marginBottom: 0 }}>
                                  <InputNumber<number>
                                    aria-label={label + '比例'}
                                    suffix="%"
                                    value={field.value}
                                    precision={0}
                                    min={min}
                                    max={max}
                                    style={{ width: '100%' }}
                                    onChange={(value) => {
                                      field.value = value
                                    }}
                                  />
                                </Form.Item>
                              </Col>
                            ))}
                          </Row>
                          {!valid.value && (
                            <Typography.Text type="danger" role="alert">
                              {seed.value === null
                                ? '请填写划分种子。'
                                : '训练集和验证集须大于 0，三项比例之和须为 100%。'}
                            </Typography.Text>
                          )}
                          <Typography.Text type="secondary">
                            同一视频的帧分到同一集合，实际张数以检查结果为准。
                          </Typography.Text>
                          <Collapse
                            ghost
                            size="small"
                            items={[
                              {
                                key: 'seed',
                                label: '高级设置',
                                children: (
                                  <Form.Item
                                    label="划分种子"
                                    style={{ marginBottom: 0 }}
                                    extra="相同的种子可复现数据划分。"
                                  >
                                    <InputNumber<number>
                                      aria-label="划分种子"
                                      value={seed.value}
                                      min={0}
                                      max={2147483647}
                                      precision={0}
                                      onChange={(value) => {
                                        seed.value = value
                                      }}
                                    />
                                  </Form.Item>
                                ),
                              },
                            ]}
                          />
                        </>
                      )}
                    </Flex>
                  </Card>
                </>
              )}
            </Flex>
          </Form>
        </Flex>
      </Modal>
    )
  }
})
