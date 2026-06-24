import type { SessionCreateParams } from '../gatewayTypes.js'

const nonEmpty = (value: unknown) => (typeof value === 'string' && value.trim() ? value.trim() : null)

export const resolveWorkspaceCwd = (
  env: NodeJS.ProcessEnv = process.env,
  fallback = process.cwd()
) => nonEmpty(env.RAYGENT_TUI_WORKSPACE_CWD) || nonEmpty(env.RAYGENT_CWD) || fallback

export const withDefaultSessionCwd = (
  params: SessionCreateParams,
  env: NodeJS.ProcessEnv = process.env,
  fallback = process.cwd()
): SessionCreateParams => {
  if (nonEmpty(params.cwd)) {
    return params
  }

  return { ...params, cwd: resolveWorkspaceCwd(env, fallback) }
}
