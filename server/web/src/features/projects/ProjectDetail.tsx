import { ProjectNavigation } from './ProjectNavigation'
import {
  Alert,
  Button,
  Card,
  Col,
  Row,
  Descriptions,
  Divider,
  Flex,
  Input,
  Skeleton,
  Tag,
  Typography,
} from 'antd'
import { Archive, Download, Pencil, RotateCcw, Trash2, Upload } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import { useNotices } from '../../components/Notices'
import { HttpError, message, request } from '../../lib/http'
import { activeRoute, navigationService, RouteLink } from '../../lib/navigation'
import { derive, observe, state, view } from '../../lib/viewModel'
import WorkspacePage from '../accounts/WorkspacePage'
import { managesProject, platformAdmin } from '../accounts/session'
import AIJobsPage from '../ai/AIJobsPage'
import QualityPanel from '../annotations/QualityPanel'
import DatasetsPanel from '../datasets/DatasetsPanel'
import TrainingPanel from '../training/TrainingPanel'
import ValidationPanel from '../validation/ValidationPanel'
import CategoriesPanel from './CategoriesPanel'
import ImagesPanel from './ImagesPanel'
import ImportsPanel from './ImportsPanel'
import ProjectForm from './ProjectForm'
import ProjectTransferDialog from './ProjectTransferDialog'
import RecycleBin from './RecycleBin'
import { dateLabel, getProject, type Project, projectPath } from './api'
import { forgetProject, rememberProject } from './navigation'
import { projectPageTitle, projectSection } from './sections'

type Props = {} & {}
export default view<Props>(() => {
  const route = activeRoute()
  const router = navigationService()
  const deleteDialog = state(false),
    deleteName = state(''),
    deleteError = state(''),
    deleting = state(false)
  function openDelete() {
    deleteName.value = ''
    deleteError.value = ''
    deleteDialog.value = true
  }
  async function removeProject() {
    if (!project.value || deleting.value || deleteName.value !== project.value.name) return
    const id = project.value.id
    deleting.value = true
    deleteError.value = ''
    try {
      await request(`${projectPath(id)}`, {
        method: 'DELETE',
        body: JSON.stringify({ name: deleteName.value }),
      })
      forgetProject(id)
      deleteDialog.value = false
      notices.success('项目已删除，相关文件正在后台清理')
      await router.push('/projects')
    } catch (cause) {
      deleteError.value =
        cause instanceof HttpError && cause.status === 405
          ? '当前后端尚未加载项目删除功能，请在运行中的任务结束后重启平台服务。'
          : message(cause)
    } finally {
      deleting.value = false
    }
  }
  const exporting = state(false)
  const notices = useNotices()
  const project = state<Project | null>(null),
    error = state(''),
    loading = state(true),
    editing = state(false),
    archiveDialog = state(false),
    busy = state(false),
    archiveError = state('')
  const lead = derive(() => !!project.value && managesProject(project.value))
  const engineer = derive(() => lead.value || project.value?.access_role === 'engineer')
  const tab = derive(() => String(route.params.tab || 'images'))
  const section = derive(() => projectSection(tab.value))
  function openArchive() {
    archiveDialog.value = true
    archiveError.value = ''
  }
  function saved(value: Project) {
    project.value = { ...value, access_role: project.value?.access_role }
    rememberProject(value)
    editing.value = false
  }
  async function load(quiet = false) {
    const id = String(route.params.projectId)
    if (!quiet) {
      loading.value = true
      error.value = ''
      project.value = null
    }
    try {
      const result = await getProject(id)
      if (String(route.params.projectId) === id) {
        project.value = result
        rememberProject(result)
        error.value = ''
      }
    } catch (cause) {
      if (String(route.params.projectId) === id) {
        error.value = message(cause)
        if (cause instanceof HttpError && [403, 404].includes(cause.status)) {
          project.value = null
          forgetProject(id)
        }
      }
    } finally {
      if (String(route.params.projectId) === id) loading.value = false
    }
  }
  async function archive() {
    if (!project.value || busy.value) return
    busy.value = true
    archiveError.value = ''
    try {
      const role = project.value.access_role
      project.value = await request<Project>(`${projectPath(project.value.id)}/archive`, {
        method: 'PUT',
        body: JSON.stringify({ archived: !project.value.archived }),
      })
      project.value.access_role = role
      notices.success(project.value.archived ? '项目已归档' : '项目已恢复')
      rememberProject(project.value)
      archiveDialog.value = false
    } catch (cause) {
      archiveError.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  observe(
    () => route.params.projectId,
    () => {
      deleteDialog.value = false
      void load()
    },
    { immediate: true },
  )
  const bindings = {
    error,
    loading,
    project,
    tab,
    lead,
    exporting,
    section,
    engineer,
    platformAdmin,
    editing,
    deleteDialog,
    deleting,
    deleteName,
    deleteError,
    archiveDialog,
    busy,
    archiveError,
  }
  return () => {
    const error = bindings.error.value
    const loading = bindings.loading.value
    const project = bindings.project.value
    const tab = bindings.tab.value
    const lead = bindings.lead.value
    const exporting = bindings.exporting.value
    const section = bindings.section.value

    const engineer = bindings.engineer.value
    const platformAdmin = bindings.platformAdmin.value

    const editing = bindings.editing.value
    const deleteDialog = bindings.deleteDialog.value
    const deleting = bindings.deleting.value
    const deleteName = bindings.deleteName.value
    const deleteError = bindings.deleteError.value
    const archiveDialog = bindings.archiveDialog.value
    const busy = bindings.busy.value
    const archiveError = bindings.archiveError.value

    return (
      <>
        {error ? (
          <Alert
            type="error"
            showIcon
            role="alert"
            message={error}
            action={
              <Button
                size="small"
                onClick={() => {
                  load()
                }}
              >
                重试
              </Button>
            }
          />
        ) : null}
        {loading ? (
          <Card styles={{ body: { padding: 24 } }}>
            <Skeleton active title={{ width: '32%' }} paragraph={{ rows: 2 }} />
          </Card>
        ) : project ? (
          <>
            <Flex vertical gap={24} style={{ minWidth: 0, overflowWrap: 'anywhere' }}>
              <Card styles={{ body: { padding: '16px 24px' } }}>
                <Flex vertical gap={16}>
                  <Flex align="flex-start" justify="space-between" wrap gap="middle">
                    <Flex vertical gap={6} style={{ minWidth: 0 }}>
                      <Flex align="center" gap="small" wrap>
                        <Typography.Title level={2} style={{ margin: 0 }}>
                          {project.name}
                        </Typography.Title>
                        <Tag>{projectPageTitle(tab)}</Tag>
                        {project.archived ? <Tag color="warning">已归档</Tag> : null}
                      </Flex>
                      <Flex wrap align="center" gap={4}>
                        <Typography.Text type="secondary">
                          {project.image_count.toLocaleString()} 张图片
                        </Typography.Text>
                        <Divider type="vertical" />
                        <Typography.Text type="secondary">
                          {project.category_count} 个类别
                        </Typography.Text>
                        <Divider type="vertical" />
                        <Typography.Text type="secondary">
                          更新于 {dateLabel(project.updated_at)}
                        </Typography.Text>
                      </Flex>
                    </Flex>
                    <Flex wrap align="center" gap="small">
                      {lead ? (
                        <Button
                          icon={<Download size={14} />}
                          onClick={() => {
                            bindings.exporting.value = true
                          }}
                        >
                          导出项目
                        </Button>
                      ) : null}
                      {section?.id === 'data' ? (
                        <>
                          {project.image_count ? (
                            <RouteLink to={`/projects/${project.id}/annotate`}>
                              {({ href, navigate }) => (
                                <Button
                                  type="primary"
                                  href={href}
                                  onClick={navigate}
                                  icon={<Pencil size={14} />}
                                >
                                  {project.archived || project.access_role === 'viewer'
                                    ? '查看标注'
                                    : '开始标注'}
                                </Button>
                              )}
                            </RouteLink>
                          ) : null}
                          {engineer && !project.archived && tab !== 'imports' ? (
                            <RouteLink to={`/projects/${project.id}/imports`}>
                              {({ href, navigate }) => (
                                <Button href={href} onClick={navigate} icon={<Upload size={14} />}>
                                  导入数据
                                </Button>
                              )}
                            </RouteLink>
                          ) : null}
                        </>
                      ) : null}
                    </Flex>
                  </Flex>
                  <ProjectNavigation
                    projectId={project.id}
                    tab={tab}
                    admin={platformAdmin}
                    lead={lead}
                  />
                </Flex>
              </Card>
              <Flex vertical gap="middle">
                {project.archived ? (
                  <Alert type="info" showIcon message="此项目已归档，可在项目设置中恢复编辑。" />
                ) : null}

                <div key={tab}>
                  {tab === 'recycle-bin' ? (
                    <RecycleBin
                      project={project}
                      onChanged={() => {
                        load(true)
                      }}
                    />
                  ) : tab === 'images' ? (
                    <ImagesPanel
                      key={`${project.id}-images`}
                      project={project}
                      onChanged={() => {
                        load(true)
                      }}
                    />
                  ) : tab === 'categories' ? (
                    <CategoriesPanel
                      key={`${project.id}-categories`}
                      project={project}
                      onChanged={() => {
                        load(true)
                      }}
                    />
                  ) : tab === 'imports' ? (
                    <ImportsPanel
                      key={`${project.id}-imports`}
                      project={project}
                      onChanged={() => {
                        load(true)
                      }}
                    />
                  ) : tab === 'quality' ? (
                    <QualityPanel key={`${project.id}-quality`} projectId={project.id} />
                  ) : tab === 'datasets' ? (
                    <DatasetsPanel
                      key={`${project.id}-datasets`}
                      project={project}
                      onChanged={() => {
                        load(true)
                      }}
                    />
                  ) : tab === 'training' ? (
                    <TrainingPanel key={`${project.id}-training`} project={project} />
                  ) : tab === 'validation' ? (
                    <ValidationPanel key={`${project.id}-validation`} project={project} />
                  ) : tab === 'ai-tasks' && platformAdmin ? (
                    <AIJobsPage
                      key={`${project.id}-ai`}
                      project={project}
                      onSaved={() => {
                        load(true)
                      }}
                    />
                  ) : tab === 'settings' && lead ? (
                    <Row gutter={[16, 16]}>
                      <Col xs={24} xl={15} xxl={16}>
                        <WorkspacePage project={project.id} />
                      </Col>
                      <Col xs={24} xl={9} xxl={8}>
                        <Card
                          title="项目信息"
                          style={{ height: '100%' }}
                          extra={
                            <Button
                              size="small"
                              icon={<Pencil size={14} />}
                              disabled={project.archived}
                              onClick={() => {
                                bindings.editing.value = true
                              }}
                            >
                              编辑项目
                            </Button>
                          }
                        >
                          <Descriptions
                            size="small"
                            column={1}
                            items={[
                              {
                                key: 'name',
                                label: '项目名称',
                                children: <Typography.Text strong>{project.name}</Typography.Text>,
                              },
                              {
                                key: 'description',
                                label: '项目描述',
                                children: project.description || '暂无项目描述',
                              },
                              {
                                key: 'created',
                                label: '创建时间',
                                children: dateLabel(project.created_at),
                              },
                              {
                                key: 'updated',
                                label: '更新时间',
                                children: dateLabel(project.updated_at),
                              },
                            ]}
                          />
                        </Card>
                      </Col>
                      <Col span={24}>
                        <Card title="项目管理">
                          <Row gutter={[32, 16]}>
                            <Col xs={24} lg={12}>
                              <Flex justify="space-between" align="center" wrap gap={12}>
                                <Flex vertical gap={4} style={{ flex: '1 1 200px' }}>
                                  <Typography.Text strong>项目状态</Typography.Text>
                                  <Typography.Text type="secondary">
                                    {project.archived
                                      ? '已归档。恢复后可继续编辑项目。'
                                      : '进行中。归档后将保留数据并停止编辑。'}
                                  </Typography.Text>
                                </Flex>
                                <Button
                                  icon={
                                    project.archived ? (
                                      <RotateCcw size={14} />
                                    ) : (
                                      <Archive size={14} />
                                    )
                                  }
                                  onClick={openArchive}
                                >
                                  {project.archived ? '恢复项目' : '归档项目'}
                                </Button>
                              </Flex>
                            </Col>
                            <Col xs={24} lg={12}>
                              <Flex justify="space-between" align="center" wrap gap={12}>
                                <Flex vertical gap={4} style={{ flex: '1 1 200px' }}>
                                  <Typography.Text strong>永久删除</Typography.Text>
                                  <Typography.Text type="secondary">
                                    同时删除图片、标注、数据集、模型和任务记录，无法恢复。
                                  </Typography.Text>
                                </Flex>
                                <Button danger icon={<Trash2 size={14} />} onClick={openDelete}>
                                  删除项目
                                </Button>
                              </Flex>
                            </Col>
                          </Row>
                        </Card>
                      </Col>
                    </Row>
                  ) : null}
                </div>
              </Flex>
            </Flex>
            {editing ? (
              <ProjectForm
                project={project}
                onClose={() => {
                  bindings.editing.value = false
                }}
                onSaved={saved}
              />
            ) : null}
            {deleteDialog ? (
              <AppDialog
                title="删除项目"
                busy={deleting}
                onClose={() => {
                  bindings.deleteDialog.value = false
                }}
              >
                <Flex vertical gap="middle">
                  <Alert
                    type="warning"
                    showIcon
                    message={`将永久删除「${project.name}」及其 ${project.image_count.toLocaleString()} 张图片、${project.category_count} 个类别，以及标注、数据集、模型和项目任务记录。此操作无法撤销。`}
                  />
                  <Typography.Paragraph style={{ margin: 0 }}>
                    需要保留数据时，请先导出项目；模型权重需要单独下载。
                  </Typography.Paragraph>
                  <Typography.Paragraph style={{ margin: 0 }}>
                    请等项目中的任务结束后再删除。训练节点的工作缓存由训练服务单独管理。
                  </Typography.Paragraph>
                  <Flex component="label" vertical gap={4}>
                    <span>输入项目名称「{project.name}」确认</span>
                    <Input
                      value={deleteName}
                      onChange={(event) => {
                        bindings.deleteName.value = event.target.value
                      }}
                      disabled={deleting}
                      aria-label="确认删除的项目名称"
                      autoComplete="off"
                      placeholder={project.name}
                    />
                  </Flex>
                  {deleteError ? (
                    <Alert type="error" showIcon role="alert" message={deleteError} />
                  ) : null}
                </Flex>
                <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
                  <Button
                    disabled={deleting}
                    onClick={() => {
                      bindings.deleteDialog.value = false
                    }}
                  >
                    取消
                  </Button>
                  <Button
                    danger
                    type="primary"
                    loading={deleting}
                    disabled={deleting || deleteName !== project.name}
                    onClick={removeProject}
                  >
                    永久删除
                  </Button>
                </Flex>
              </AppDialog>
            ) : null}
            {exporting ? (
              <ProjectTransferDialog
                key={project.id}
                project={project}
                onClose={() => {
                  bindings.exporting.value = false
                }}
              />
            ) : null}
            {archiveDialog ? (
              <AppDialog
                title={project.archived ? '恢复项目' : '归档项目'}
                busy={busy}
                onClose={() => {
                  bindings.archiveDialog.value = false
                }}
              >
                <Flex vertical gap="middle">
                  <Typography.Paragraph style={{ margin: 0 }}>
                    {project.archived
                      ? '恢复后，项目将回到进行中列表，可以继续编辑。'
                      : '归档后项目变为只读，图片和类别都会保留，可随时恢复。'}
                  </Typography.Paragraph>
                  {archiveError ? (
                    <Alert type="error" showIcon role="alert" message={archiveError} />
                  ) : null}
                </Flex>
                <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
                  <Button
                    disabled={busy}
                    onClick={() => {
                      bindings.archiveDialog.value = false
                    }}
                  >
                    取消
                  </Button>
                  <Button type="primary" loading={busy} disabled={busy} onClick={archive}>
                    {busy ? '正在保存…' : '确认'}
                  </Button>
                </Flex>
              </AppDialog>
            ) : null}
          </>
        ) : null}
      </>
    )
  }
})
