import { Alert, Badge, Button, Card, Flex, Skeleton, Table, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { Pencil, Plus, Tags, Trash2 } from 'lucide-react'
import { message, request } from '../../lib/http'
import { afterMount, state, view } from '../../lib/viewModel'
import { managesProject, platformAdmin } from '../accounts/session'
import ReferenceEditor from '../ai/ReferenceEditor'
import { type Category, type Project, projectPath } from './api'
import CategoryDeleteDialog from './CategoryDeleteDialog'
import CategoryEditor from './CategoryEditor'

type Props = { project: Project } & { onChanged?: (...args: []) => void }
export default view<Props>((props) => {
  const referenceCategory = state<Category>()
  const items = state<Category[]>([]),
    loading = state(true),
    error = state('')
  const editing = state<Category | null | undefined>(),
    deleting = state<Category | null>(null)
  async function load() {
    loading.value = true
    error.value = ''
    try {
      items.value = await request<Category[]>(`${projectPath(props.project.id)}/categories`)
    } catch (cause) {
      error.value = message(cause)
    } finally {
      loading.value = false
    }
  }
  function saved(item: Category) {
    const index = items.value.findIndex((current) => current.id === item.id)
    if (index < 0) items.value.push(item)
    else items.value[index] = item
    editing.value = undefined
    props.onChanged?.()
  }
  function deleted(id: string) {
    items.value = items.value.filter((item) => item.id !== id)
    deleting.value = null
    props.onChanged?.()
  }
  afterMount(load)
  const bindings = { items, loading, error, editing, platformAdmin, referenceCategory, deleting }
  return () => {
    const items = bindings.items.value

    const loading = bindings.loading.value
    const error = bindings.error.value
    const editing = bindings.editing.value
    const platformAdmin = bindings.platformAdmin.value
    const referenceCategory = bindings.referenceCategory.value
    const deleting = bindings.deleting.value
    const { project } = props
    const editable = !project.archived && managesProject(project)
    const columns: ColumnsType<Category> = [
      {
        title: '类别标识',
        dataIndex: 'name',
        key: 'name',
        width: 220,
        render: (name: string, item) => <Badge color={item.color} text={name} />,
      },
      {
        title: '中文说明',
        dataIndex: 'description',
        key: 'description',
        render: (description: string) =>
          description ? description : <Typography.Text type="secondary">未填写</Typography.Text>,
      },
      {
        title: '显示颜色',
        dataIndex: 'color',
        key: 'color',
        width: 140,
        render: (color: string) => <Typography.Text code>{color}</Typography.Text>,
      },
      {
        title: '操作',
        key: 'actions',
        width: 300,
        render: (_, item) => (
          <Flex gap="small" wrap>
            {platformAdmin ? (
              <Button
                type="link"
                size="small"
                disabled={!editable}
                onClick={() => {
                  bindings.referenceCategory.value = item
                }}
              >
                AI 参考资料
              </Button>
            ) : null}
            <Button
              type="link"
              size="small"
              icon={<Pencil size={14} />}
              disabled={!editable}
              aria-label={`编辑类别 ${item.name}`}
              onClick={() => {
                bindings.editing.value = item
              }}
            >
              编辑
            </Button>
            <Button
              type="link"
              size="small"
              danger
              icon={<Trash2 size={14} />}
              disabled={!editable}
              aria-label={`删除类别 ${item.name}`}
              onClick={() => {
                bindings.deleting.value = item
              }}
            >
              删除
            </Button>
          </Flex>
        ),
      },
    ]
    return (
      <Flex vertical gap="middle">
        <Flex align="center" justify="space-between" wrap gap="middle">
          <div>
            <Typography.Title level={4} style={{ marginBlock: 0 }}>
              标注类别
              <Typography.Text type="secondary" style={{ marginInlineStart: 8 }}>
                {items.length}
              </Typography.Text>
            </Typography.Title>
            <Typography.Text type="secondary">
              使用英文或编号作为类别标识，中文填写在说明中。修改标识或说明不改变已有标注关联。
            </Typography.Text>
          </div>
          {!(project.archived || !managesProject(project)) ? (
            <Button
              type="primary"
              icon={<Plus size={16} />}
              disabled={loading || !!error}
              onClick={() => {
                bindings.editing.value = null
              }}
            >
              添加类别
            </Button>
          ) : null}
        </Flex>
        {error ? (
          <Alert
            type="error"
            showIcon
            role="alert"
            message={error}
            action={
              <Button size="small" onClick={load}>
                重试
              </Button>
            }
          />
        ) : null}
        {loading ? (
          <Card size="small">
            <Skeleton active title={{ width: '28%' }} paragraph={{ rows: 4 }} />
          </Card>
        ) : !error && !items.length ? (
          <Card size="small">
            <Flex vertical align="center" gap="small" style={{ paddingBlock: 24 }}>
              <Tags size={34} strokeWidth={1.4} aria-hidden="true" />
              <Typography.Title level={5} style={{ marginBlock: 0 }}>
                还没有类别
              </Typography.Title>
              <Typography.Text type="secondary" style={{ textAlign: 'center' }}>
                例如标识 seal_ring，中文说明“密封圈”；或标识 A01，中文说明“阀体”。
              </Typography.Text>
              {!(project.archived || !managesProject(project)) ? (
                <Button
                  type="primary"
                  icon={<Plus size={16} />}
                  onClick={() => {
                    bindings.editing.value = null
                  }}
                >
                  添加第一个类别
                </Button>
              ) : null}
            </Flex>
          </Card>
        ) : !error ? (
          <Table<Category>
            rowKey="id"
            size="middle"
            columns={columns}
            dataSource={items}
            pagination={false}
            scroll={{ x: 'max-content' }}
          />
        ) : null}
        {editing !== undefined ? (
          <CategoryEditor
            projectId={project.id}
            category={editing}
            categories={items}
            onClose={() => {
              bindings.editing.value = undefined
            }}
            onSaved={saved}
          />
        ) : null}
        {referenceCategory ? (
          <ReferenceEditor
            projectId={project.id}
            category={referenceCategory}
            onClose={() => {
              bindings.referenceCategory.value = undefined
            }}
          />
        ) : null}
        {deleting ? (
          <CategoryDeleteDialog
            projectId={project.id}
            category={deleting}
            onClose={() => {
              bindings.deleting.value = null
            }}
            onDeleted={deleted}
          />
        ) : null}
      </Flex>
    )
  }
})
