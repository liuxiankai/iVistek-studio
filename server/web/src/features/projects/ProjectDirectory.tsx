import {
  Alert,
  Avatar,
  Button,
  Card,
  Col,
  Empty,
  Flex,
  Input,
  Pagination,
  Row,
  Segmented,
  Skeleton,
  Space,
  Statistic,
  Tag,
  Typography,
  theme,
} from 'antd'

import { FolderOpen, Images, Plus, Search, Tags, Upload } from 'lucide-react'
import { useState } from 'react'
import { RouteLink } from '../../lib/navigation'
import { dateLabel, projectPath, type Project } from './api'
import ProjectCover from './ProjectCover'
interface Props {
  projects: Project[]
  total: number
  images?: number
  categories?: number
  page: number
  pageSize: number
  loadingStats: boolean
  onPageChange: (page: number, pageSize: number) => void
  loading: boolean
  error: string
  manager: boolean
  archived: boolean
  search: string
  onSearch: (search: string) => void
  onArchiveFilter: (archived: boolean) => void
  onImport: () => void
  onCreate: () => void
  onRetry: () => void
}

function ProjectCard({ project }: { project: Project }) {
  return (
    <RouteLink
      style={{ display: 'block', height: '100%', minWidth: 0 }}
      to={projectPath(project.id) + '/images'}
      aria-label={project.name}
    >
      <Card
        hoverable
        size="small"
        style={{ height: '100%', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}
        styles={{ body: { flex: 1, minWidth: 0, padding: 16 } }}
        cover={<ProjectCover project={project} />}
        actions={[
          <Space key="images" size={6}>
            <Images size={14} />
            <span>
              <Typography.Text strong>{project.image_count.toLocaleString()}</Typography.Text>{' '}
              张图片
            </span>
          </Space>,
          <Space key="tags" size={6}>
            <Tags size={14} />
            <span>
              <Typography.Text strong>{project.category_count.toLocaleString()}</Typography.Text>{' '}
              个类别
            </span>
          </Space>,
        ]}
      >
        <Card.Meta
          title={project.name}
          description={
            <Flex vertical gap={6}>
              {project.description && (
                <Typography.Text type="secondary" ellipsis title={project.description}>
                  {project.description}
                </Typography.Text>
              )}
              <Space size={6}>
                <Tag color="blue">目标检测</Tag>
                <Typography.Text type="secondary">
                  {dateLabel(project.updated_at)} 更新
                </Typography.Text>
              </Space>
            </Flex>
          }
        />
      </Card>
    </RouteLink>
  )
}

function ProjectSkeleton() {
  return (
    <Card
      size="small"
      style={{ height: '100%', overflow: 'hidden' }}
      styles={{ body: { padding: 16 } }}
      cover={<Skeleton.Image active style={{ width: '100%', height: 96, display: 'block' }} />}
    >
      <Skeleton active title={{ width: '60%' }} paragraph={{ rows: 2 }} />
    </Card>
  )
}

export function ProjectDirectory(props: Props) {
  const [draft, setDraft] = useState(props.search)
  const { token } = theme.useToken()
  const statistics = [
    {
      label: '项目数',
      value: props.total,
      icon: FolderOpen,
      color: token.colorPrimary,
      background: token.colorPrimaryBg,
    },
    {
      label: '图片数',
      value: props.images,
      icon: Images,
      color: token.colorSuccess,
      background: token.colorSuccessBg,
    },
    {
      label: '类别数',
      value: props.categories,
      icon: Tags,
      color: token.purple,
      background: token.purple1,
    },
  ]
  const emptyTitle = props.search
    ? '没有匹配的项目'
    : props.archived
      ? '暂无归档项目'
      : props.manager
        ? '从第一个项目开始'
        : '尚未分配项目'
  return (
    <Flex component="section" vertical gap={token.marginLG}>
      <Flex justify="space-between" align="center" wrap gap="middle">
        <Typography.Title level={2} style={{ margin: 0 }}>
          项目管理
        </Typography.Title>
        {props.manager && (
          <Space>
            <Button icon={<Upload size={15} />} onClick={props.onImport}>
              导入项目
            </Button>
            <Button type="primary" icon={<Plus size={15} />} onClick={props.onCreate}>
              创建项目
            </Button>
          </Space>
        )}
      </Flex>
      <Row role="region" aria-label="项目统计" gutter={[16, 16]}>
        {statistics.map(({ label, value, icon: Icon, color, background }) => (
          <Col key={label} xs={24} sm={8}>
            <Card size="small">
              <Flex justify="space-between" align="center" gap="small">
                <Statistic
                  title={label}
                  loading={props.loadingStats}
                  value={props.error ? '—' : (value ?? '—')}
                />
                <Avatar
                  shape="square"
                  size={44}
                  aria-hidden="true"
                  style={{ color, backgroundColor: background }}
                  icon={<Icon size={22} />}
                />
              </Flex>
            </Card>
          </Col>
        ))}
      </Row>
      <Flex vertical gap="middle" aria-label="项目列表">
        <Card size="small">
          <Flex justify="space-between" align="center" wrap gap="middle">
            <Segmented
              aria-label="项目状态"
              value={props.archived ? 'archived' : 'active'}
              options={[
                { label: '进行中', value: 'active' },
                { label: '已归档', value: 'archived' },
              ]}
              onChange={(value) => props.onArchiveFilter(value === 'archived')}
            />
            <form
              role="search"
              onSubmit={(event) => {
                event.preventDefault()
                props.onSearch(draft.trim())
              }}
            >
              <Input
                placeholder="搜索项目名称"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                aria-label="搜索项目"
                maxLength={80}
                allowClear
                style={{ width: 280 }}
                suffix={
                  <Button
                    type="text"
                    htmlType="submit"
                    aria-label="搜索"
                    icon={<Search size={16} />}
                  />
                }
              />
            </form>
          </Flex>
        </Card>
        {props.loading ? (
          <Row role="status" aria-label="正在加载项目" gutter={[24, 24]}>
            {[0, 1, 2, 3].map((index) => (
              <Col key={index} xs={24} sm={12} lg={8} xl={6} xxl={4}>
                <ProjectSkeleton />
              </Col>
            ))}
          </Row>
        ) : props.error ? (
          <Alert
            type="error"
            showIcon
            role="alert"
            message={props.error}
            action={
              <Button size="small" onClick={props.onRetry}>
                重试
              </Button>
            }
          />
        ) : props.projects.length ? (
          <Row role="list" aria-label="工作空间项目" gutter={[24, 24]}>
            {props.projects.map((project) => (
              <Col role="listitem" key={project.id} xs={24} sm={12} lg={8} xl={6} xxl={4}>
                <ProjectCard project={project} />
              </Col>
            ))}
          </Row>
        ) : (
          <Card size="small">
            <Flex vertical align="center" gap="small" style={{ paddingBlock: token.paddingLG }}>
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={null} />
              <Typography.Title level={4} style={{ marginBlock: 0 }}>
                {emptyTitle}
              </Typography.Title>
              {props.search ? (
                <Button
                  onClick={() => {
                    setDraft('')
                    props.onSearch('')
                  }}
                >
                  清空搜索
                </Button>
              ) : (
                !props.archived && (
                  <Typography.Text type="secondary">
                    {props.manager
                      ? '点击右上角「创建项目」开始导入图片和配置类别。'
                      : '请联系工作空间管理员或项目负责人分配项目。'}
                  </Typography.Text>
                )
              )}
            </Flex>
          </Card>
        )}
        {props.total > 0 && !props.error && (
          <Flex component="nav" justify="end" aria-label="项目分页">
            <Pagination
              current={props.page}
              pageSize={props.pageSize}
              total={props.total}
              disabled={props.loading}
              showTotal={(total, [start, end]) =>
                total <= props.pageSize
                  ? `共 ${total.toLocaleString()} 个项目`
                  : `第 ${start}–${end} 个，共 ${total.toLocaleString()} 个项目`
              }
              pageSizeOptions={[12, 20, 24, 48, 50, 60]}
              showQuickJumper={props.total > props.pageSize}
              showSizeChanger={{ 'aria-label': '每页项目数', virtual: false }}
              onChange={props.onPageChange}
              style={{ flexWrap: 'wrap', rowGap: token.marginXS }}
            />
          </Flex>
        )}
      </Flex>
    </Flex>
  )
}
