import { createElement } from 'react'
import { HttpError, message, request } from '../../lib/http'
import { derive, state, view } from '../../lib/viewModel'
import { AccountEntry } from './AccountEntry'
import { refreshSession, session, sessionError } from './session'

type Props = { invitation: string } & {}
export default view<Props>((props) => {
  const setup = derive(() => !!session.value.setup_required)
  const busy = state(false),
    error = state('')
  async function submit(email: string, password: string) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
      await request('/account/' + (setup.value ? 'setup' : props.invitation ? 'accept' : 'login'), {
        method: 'POST',
        body: JSON.stringify({
          email,
          password,
          ...(props.invitation && !setup.value ? { token: props.invitation } : {}),
        }),
      })
      location.replace(
        setup.value
          ? '/workspace'
          : props.invitation
            ? '/projects'
            : location.pathname + location.search,
      )
    } catch (e) {
      error.value = message(e)
      if (setup.value && e instanceof HttpError && e.status === 409) await refreshSession()
    } finally {
      busy.value = false
    }
  }
  const host = () =>
    createElement(AccountEntry, {
      setup: setup.value,
      canSetup: !!session.value.can_setup,
      invitation: !!props.invitation,
      busy: busy.value,
      error: error.value || sessionError.value,
      disconnected: !!sessionError.value,
      reconnect: refreshSession,
      submit,
    })

  return () => {
    return <>{host()}</>
  }
})
