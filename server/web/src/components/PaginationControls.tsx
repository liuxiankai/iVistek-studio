import { Button, Flex, Pagination, Typography } from 'antd'
interface Props {
  page: number
  pageSize: number
  total: number
  busy?: boolean
  maxPageSize: number
  change: (page: number) => void
  resize: (size: number) => void
}
export function PaginationControls({
  page,
  pageSize,
  total,
  busy,
  maxPageSize,
  change,
  resize,
}: Props) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  const sizes = [...new Set([12, 20, 24, 48, 50, 100, pageSize])]
    .filter((size) => size <= maxPageSize)
    .sort((a, b) => a - b)
  return (
    <Flex vertical gap="small">
      <Typography.Text type="secondary">
        共 {total.toLocaleString()} 条 · 第 {page} / {pages} 页
      </Typography.Text>
      <Pagination
        current={page}
        pageSize={pageSize}
        total={total}
        disabled={busy}
        size="small"
        showLessItems
        pageSizeOptions={sizes}
        showQuickJumper={pages > 1}
        showSizeChanger={{ virtual: false, 'aria-label': '每页数量' }}
        style={{ flexWrap: 'wrap', rowGap: 8 }}
        itemRender={(n, type, original) => {
          if (type === 'prev' || type === 'next')
            return (
              <Button
                type="text"
                size="small"
                aria-label={type === 'prev' ? '上一页' : '下一页'}
                disabled={busy || (type === 'prev' ? page <= 1 : page >= pages)}
              >
                {type === 'prev' ? '‹' : '›'}
              </Button>
            )
          if (type === 'page' && (n === 1 || n === pages))
            return (
              <Button
                type="text"
                size="small"
                aria-label={n === 1 ? '第一页' : '最后一页'}
                disabled={busy || n === page}
              >
                {n}
              </Button>
            )
          return original
        }}
        onChange={(next, size) => {
          if (size !== pageSize) resize(size)
          else if (next !== page) change(next)
        }}
      />
    </Flex>
  )
}
