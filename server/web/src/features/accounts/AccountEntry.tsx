import { LoginForm, ProFormText } from '@ant-design/pro-components'
import { Alert, Button, Flex, Typography, theme } from 'antd'
import logo from '../../assets/brand/ivistek-icon.svg'
interface Props {
  setup: boolean
  canSetup: boolean
  invitation: boolean
  busy: boolean
  error: string
  disconnected: boolean
  reconnect: () => void
  submit: (email: string, password: string) => void
}

export function AccountEntry(p: Props) {
  const { token } = theme.useToken()
  const title = p.setup ? '创建首个所有者账号' : p.invitation ? '接受团队邀请' : '登录工作空间'
  const enabled = !p.setup || p.canSetup
  return (
    <Flex
      component="main"
      justify="center"
      align="center"
      style={{ minHeight: '100dvh', background: token.colorBgLayout }}
    >
      <LoginForm<{ email: string; password: string; confirmation?: string }>
        logo={logo}
        title="iVistek Studio"
        subTitle={<Typography.Title level={4}>{title}</Typography.Title>}
        submitter={
          enabled
            ? {
                searchConfig: {
                  submitText: p.setup
                    ? '创建账号并进入工作空间'
                    : p.invitation
                      ? '接受邀请并进入'
                      : '登录',
                },
                submitButtonProps: {
                  loading: p.busy,
                  disabled: p.disconnected || p.busy,
                  block: true,
                },
              }
            : false
        }
        onFinish={async (values) => {
          if (enabled && !p.busy) p.submit(values.email.trim(), values.password)
        }}
      >
        {p.setup && (
          <Alert
            showIcon
            type="info"
            title={
              p.canSetup
                ? '此账号将管理平台和默认工作空间。'
                : '请先在服务端本机使用所有者初始化命令创建账号，然后刷新本页登录。'
            }
          />
        )}
        {p.invitation && (
          <Alert type="info" title="使用受邀邮箱。首次加入请设置密码，已有账号请输入原密码。" />
        )}
        {enabled && (
          <>
            <ProFormText
              name="email"
              label="邮箱"
              fieldProps={{ type: 'email', autoComplete: 'username', autoFocus: true }}
              rules={[{ required: true, type: 'email', message: '请输入有效邮箱' }]}
            />
            <ProFormText.Password
              name="password"
              label="密码"
              fieldProps={{
                autoComplete: p.setup ? 'new-password' : p.invitation ? 'off' : 'current-password',
              }}
              rules={[{ required: true, min: 10, message: '密码至少 10 个字符' }]}
            />
            {p.setup && (
              <ProFormText.Password
                name="confirmation"
                label="确认密码"
                dependencies={['password']}
                fieldProps={{ autoComplete: 'new-password' }}
                rules={[
                  { required: true, message: '请确认密码' },
                  ({ getFieldValue }) => ({
                    validator: (_, v) =>
                      v === getFieldValue('password')
                        ? Promise.resolve()
                        : Promise.reject(new Error('两次输入的密码不同。')),
                  }),
                ]}
              />
            )}
          </>
        )}
        {p.error && (
          <Alert
            type="error"
            role="alert"
            title={p.error}
            action={p.disconnected ? <Button onClick={p.reconnect}>重新连接</Button> : undefined}
          />
        )}
      </LoginForm>
    </Flex>
  )
}
