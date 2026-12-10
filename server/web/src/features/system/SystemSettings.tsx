import { Flex, Typography } from 'antd'
import AISettings from '../ai/AISettings'

export default function SystemSettings() {
  return (
    <Flex vertical gap={20}>
      <Typography.Title level={2} style={{ margin: 0 }}>
        系统设置
      </Typography.Title>
      <AISettings />
    </Flex>
  )
}
