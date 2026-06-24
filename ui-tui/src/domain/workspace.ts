import type { SessionCreateParams } from '../gatewayTypes.js'

const nonEmpty = (value: unknown) => (typeof value === 'string' && value.trim() ? value.trim() : null)

export const resolveWorkspaceEnvCwd = (env: NodeJS.ProcessEnv = process.env) =>
  nonEmpty(env.RAYGENT_TUI_WORKSPACE_CWD) || nonEmpty(env.RAYGENT_CWD)

export const resolveWorkspaceCwd = (
  env: NodeJS.ProcessEnv = process.env,
  fallback = process.cwd()
) => resolveWorkspaceEnvCwd(env) || fallback

export const withDefaultSessionCwd = (
  params: SessionCreateParams,
  env: NodeJS.ProcessEnv = process.env
): SessionCreateParams => {
  if (nonEmpty(params.cwd)) {
    return params
  }

  const workspace = resolveWorkspaceEnvCwd(env)

  return workspace ? { ...params, cwd: workspace } : params
}
