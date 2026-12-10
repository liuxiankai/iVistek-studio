import { Alert, Button, ColorPicker, Flex, Form, Input, Typography } from 'antd'
import AppDialog from '../../components/AppDialog'
import { useNotices } from '../../components/Notices'
import { message, request } from '../../lib/http'
import { derive, state, view } from '../../lib/viewModel'
import { type Category, projectPath } from './api'
import { categoryPalette, unusedCategoryColor } from './categoryColors'

type Props = {
  projectId: string
  category?: Category | null
  categories: Category[]
} & { onClose?: (...args: []) => void; onSaved?: (...args: [category: Category]) => void }
export default view<Props>((props) => {
  const notices = useNotices()
  const usedColors = derive(
    () =>
      new Set(
        props.categories
          .filter((item) => item.id !== props.category?.id)
          .map((item) => item.color.toLowerCase()),
      ),
  )
  const swatches = derive(() =>
    categoryPalette.filter((value) => !usedColors.value.has(value)).slice(0, 6),
  )
  const name = state(props.category?.name ?? ''),
    description = state(props.category?.description ?? ''),
    color = state(props.category?.color ?? unusedCategoryColor(usedColors.value))
  const busy = state(false),
    error = state('')
  const valid = derive(() => /^[A-Za-z0-9][A-Za-z0-9_-]{0,59}$/.test(name.value.trim()))
  async function save() {
    if (busy.value) return
    if (
      usedColors.value.has(color.value.toLowerCase()) &&
      color.value.toLowerCase() !== props.category?.color.toLowerCase()
    ) {
      error.value = '此颜色已被其他类别使用，请选择不同的颜色。'
      return
    }
    if (!valid.value) {
      error.value =
        '类别标识需以英文字母或数字开头，仅支持英文字母、数字、下划线和短横线，最多 60 个字符。'
      return
    }
    busy.value = true
    error.value = ''
    try {
      const result = await request<Category>(
        `${projectPath(props.projectId)}/categories${props.category ? `/${props.category.id}` : ''}`,
        {
          method: props.category ? 'PUT' : 'POST',
          body: JSON.stringify({
            name: name.value.trim(),
            description: description.value.trim(),
            color: color.value,
          }),
        },
      )
      notices.success(props.category ? '类别已更新' : '类别已添加')
      props.onSaved?.(result)
    } catch (cause) {
      error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  const bindings = { busy, name, description, color, swatches, error }
  return () => {
    const busy = bindings.busy.value
    const name = bindings.name.value
    const description = bindings.description.value
    const color = bindings.color.value
    const swatches = bindings.swatches.value
    const error = bindings.error.value
    const { category } = props
    return (
      <AppDialog
        title={category ? '编辑类别' : '添加类别'}
        busy={busy}
        onClose={() => {
          props.onClose?.()
        }}
      >
        <Form
          layout="vertical"
          disabled={busy}
          onFinish={() => {
            void save()
          }}
        >
          <Flex vertical gap="middle">
            <Form.Item label="类别标识" required style={{ marginBlockEnd: 0 }}>
              <Input
                value={name}
                aria-label="类别标识"
                maxLength={60}
                placeholder="例如：person、cat、A01、seal_ring"
                onChange={(event) => {
                  bindings.name.value = event.currentTarget.value
                }}
              />
            </Form.Item>
            <Typography.Text type="secondary">
              用于训练类别名称和模型输出，项目内唯一，不区分大小写；支持字母、数字、下划线和短横线。
            </Typography.Text>
            <Form.Item label="中文说明" style={{ marginBlockEnd: 0 }}>
              <Input
                value={description}
                aria-label="中文说明"
                maxLength={200}
                placeholder="例如：人员、猫、阀体、密封圈"
                onChange={(event) => {
                  bindings.description.value = event.currentTarget.value
                }}
              />
            </Form.Item>
            <Flex vertical gap={4} role="group" aria-label="显示颜色">
              <Typography.Text>显示颜色</Typography.Text>
              <Flex align="center" gap="small">
                <ColorPicker
                  value={color}
                  format="hex"
                  disabledAlpha
                  disabled={busy}
                  aria-label="选择类别颜色"
                  presets={[{ label: '可用颜色', colors: swatches }]}
                  onChange={(next) => {
                    bindings.color.value = next.toHexString()
                  }}
                />
                <Typography.Text type="secondary" code>
                  {color}
                </Typography.Text>
              </Flex>
            </Flex>
            <Typography.Text type="secondary">
              默认分配未使用的颜色；快捷色板已隐藏其他类别使用的颜色。
            </Typography.Text>
            {error ? <Alert type="error" showIcon role="alert" message={error} /> : null}
          </Flex>
          <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
            <Button
              disabled={busy}
              onClick={() => {
                props.onClose?.()
              }}
            >
              取消
            </Button>
            <Button type="primary" htmlType="submit" loading={busy} disabled={busy || !name.trim()}>
              {busy ? '正在保存…' : '保存类别'}
            </Button>
          </Flex>
        </Form>
      </AppDialog>
    )
  }
})
