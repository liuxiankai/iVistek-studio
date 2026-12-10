import { Alert, Button, Card, Col, Flex, Row, Skeleton, Switch, Typography } from 'antd'
import { Cable, Save } from 'lucide-react'
import { CheckInput, FormField, NumberInput, TextInput } from '../../components/controls'
import { message, request } from '../../lib/http'
import { afterMount, state, view } from '../../lib/viewModel'
import type { AISettings } from './api'

type Props = {} & {}
export default view<Props>(() => {
  const endpoint = '/system/ai'
  const settings = state<AISettings>()
  const key = state(''),
    replaceKey = state(false),
    pending = state<'load' | 'save' | 'test' | null>(null),
    error = state(''),
    feedback = state('')
  async function load() {
    if (pending.value) return
    pending.value = 'load'
    error.value = ''
    feedback.value = ''
    try {
      settings.value = await request<AISettings>(endpoint)
      key.value = ''
      replaceKey.value = false
    } catch (e) {
      error.value = message(e)
    } finally {
      pending.value = null
    }
  }
  async function save() {
    if (!settings.value || pending.value) return
    pending.value = 'save'
    error.value = ''
    feedback.value = ''
    try {
      const config = { ...settings.value, has_key: undefined }
      settings.value = await request<AISettings>(endpoint, {
        method: 'PUT',
        body: JSON.stringify({
          ...config,
          api_key: replaceKey.value || key.value ? key.value : null,
        }),
      })
      key.value = ''
      replaceKey.value = false
      feedback.value = 'AI 配置已保存'
    } catch (e) {
      error.value = message(e)
    } finally {
      pending.value = null
    }
  }
  async function test() {
    if (pending.value) return
    pending.value = 'test'
    error.value = ''
    feedback.value = ''
    try {
      feedback.value = (
        await request<{ message: string }>(`${endpoint}/test`, { method: 'POST', timeoutMs: 65000 })
      ).message
    } catch (e) {
      error.value = message(e)
    } finally {
      pending.value = null
    }
  }
  afterMount(load)
  const bindings = { error, feedback, settings, pending, key, replaceKey }
  return () => {
    const error = bindings.error.value
    const feedback = bindings.feedback.value
    const settings = bindings.settings.value
    const busy = bindings.pending.value !== null
    const key = bindings.key.value
    const replaceKey = bindings.replaceKey.value

    return (
      <Flex vertical gap={16}>
        {error && (
          <Alert
            type="error"
            showIcon
            role="alert"
            title={error}
            action={
              <Button size="small" disabled={busy} onClick={load}>
                重新载入
              </Button>
            }
          />
        )}
        {feedback && <Alert type="info" showIcon title={feedback} />}
        {settings ? (
          <>
            <Row gutter={[16, 16]}>
              <Col xs={24} xl={15}>
                <Card
                  style={{ height: '100%' }}
                  title={
                    <Typography.Title level={4} style={{ margin: 0 }}>
                      多模态 AI 服务
                    </Typography.Title>
                  }
                  extra={
                    <Flex align="center" gap={8}>
                      <Typography.Text>启用服务</Typography.Text>
                      <Switch
                        aria-label="启用 AI 服务"
                        disabled={busy}
                        checked={settings.enabled}
                        onChange={(v) => {
                          settings.enabled = v
                        }}
                      />
                    </Flex>
                  }
                >
                  <Flex vertical gap={16}>
                    <Typography.Text type="secondary">
                      对话助手和辅助标注共用模型、密钥及每日额度。接口需兼容 Chat
                      Completions，支持图片输入和 JSON 输出，也可使用流式响应。
                    </Typography.Text>
                    <FormField label="接口根地址（包含 /v1 等前缀）">
                      <TextInput
                        value={settings.base_url}
                        onUpdateValue={(value) => {
                          settings.base_url = value
                        }}
                        disabled={busy}
                        placeholder="https://服务地址/v1"
                      />
                    </FormField>
                    <FormField label="多模态模型名称">
                      <TextInput
                        value={settings.model}
                        onUpdateValue={(value) => {
                          settings.model = value
                        }}
                        disabled={busy}
                        placeholder="填写服务商提供的模型 ID"
                      />
                    </FormField>
                    <FormField
                      label={settings.has_key ? 'API 密钥（已保存，留空保留）' : 'API 密钥'}
                    >
                      <TextInput
                        value={key}
                        onUpdateValue={(value) => {
                          bindings.key.value = value
                        }}
                        type="password"
                        autoComplete="new-password"
                        disabled={busy}
                        placeholder="密钥仅保存在服务端"
                      />
                    </FormField>
                    <CheckInput
                      checked={replaceKey}
                      disabled={busy}
                      onUpdateChecked={(v) => {
                        bindings.replaceKey.value = v
                      }}
                    >
                      替换密钥（留空则清除）
                    </CheckInput>
                  </Flex>
                </Card>
              </Col>
              <Col xs={24} xl={9}>
                <Card title="请求额度" style={{ height: '100%' }}>
                  <Flex vertical gap={16}>
                    <FormField label="每日请求上限（UTC 日，含重试）">
                      <NumberInput
                        value={settings.daily_requests}
                        onUpdateValue={(value) => {
                          settings.daily_requests = value
                        }}
                        min={1}
                        max={1000}
                        disabled={busy}
                      />
                    </FormField>
                    <FormField label="每次最大输出 Token">
                      <NumberInput
                        value={settings.max_output_tokens}
                        onUpdateValue={(value) => {
                          settings.max_output_tokens = value
                        }}
                        min={512}
                        max={8192}
                        disabled={busy}
                      />
                    </FormField>
                    <Typography.Text type="secondary">
                      标注每批最多 50 张图片，对话每轮最多调用 6 次。金额预算请在服务商侧设置。
                    </Typography.Text>
                  </Flex>
                </Card>
              </Col>
            </Row>
            <Card size="small">
              <Flex wrap justify="space-between" align="center" gap="middle">
                <Typography.Text type="secondary">
                  连接测试使用已保存的配置，只检查接口与模型列表。
                </Typography.Text>
                <Flex wrap gap="small">
                  <Button
                    icon={<Cable size={15} />}
                    disabled={busy}
                    loading={pending.value === 'test'}
                    onClick={test}
                  >
                    测试已保存连接
                  </Button>
                  <Button
                    type="primary"
                    icon={<Save size={15} />}
                    disabled={busy}
                    loading={pending.value === 'save'}
                    onClick={save}
                  >
                    保存配置
                  </Button>
                </Flex>
              </Flex>
            </Card>
          </>
        ) : (
          !error && (
            <Card>
              <Skeleton active paragraph={{ rows: 4 }} />
            </Card>
          )
        )}
      </Flex>
    )
  }
})
