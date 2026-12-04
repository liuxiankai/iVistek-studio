import { defineConfig, mergeConfig } from 'vite'
import appConfig from '../../vite.config'

// Page-level API mocks in the component suites normally consume every /api/** route.
// Supply their signed-in owner session before those mocks; live runs use the actual gateway.
export default mergeConfig(
  appConfig,
  defineConfig({
    plugins: [
      {
        name: 'test-owner-session',
        transformIndexHtml() {
          return [
            {
              tag: 'script',
              injectTo: 'head-prepend' as const,
              children: `const fixtureFetch = window.fetch.bind(window);
          window.fetch = (input, init) => input === '/api/account/session'
            ? Promise.resolve(Response.json({user:'owner@example.test',user_id:'test-owner',
                workspace:'default',spaces:[{id:'default',name:'默认工作空间',role:'owner'}],
                manages_platform:true}))
            : fixtureFetch(input, init);`,
            },
          ]
        },
      },
    ],
    server: { proxy: { '/api': { target: 'http://127.0.0.1:1' } } },
  }),
)
