import type { SessionCreateParams } from '../gatewayTypes.js'

let draftCreateParams: SessionCreateParams = {}

const cloneCreateParams = (params: SessionCreateParams): SessionCreateParams => ({
  ...params,
  overlays: params.overlays ? [...params.overlays] : undefined,
  preset_options: params.preset_options
    ? {
        ...params.preset_options,
        acknowledgements: params.preset_options.acknowledgements
          ? { ...params.preset_options.acknowledgements }
          : undefined
      }
    : undefined,
  runtime_profile: params.runtime_profile ? { ...params.runtime_profile } : undefined
})

export const clearSessionDraftCreateParams = () => {
  draftCreateParams = {}
}

export const getSessionDraftCreateParams = (): SessionCreateParams => cloneCreateParams(draftCreateParams)

export const setSessionDraftCreateParams = (params: SessionCreateParams) => {
  draftCreateParams = cloneCreateParams(params)
}

export const describeSessionDraftCreateParams = (params: SessionCreateParams) => {
  const parts = [
    params.provider_profile ? `provider ${params.provider_profile}` : '',
    params.model ? `model ${params.model}` : '',
    params.preset ? `preset ${params.preset.replace(/[-_]+/g, ' ')}` : '',
    params.runtime_profile?.tools ? `tools ${params.runtime_profile.tools}` : '',
    params.runtime_profile?.context ? `context ${params.runtime_profile.context}` : '',
    params.runtime_profile?.permission_mode ? `permission ${params.runtime_profile.permission_mode}` : ''
  ].filter(Boolean)

  return parts.length ? parts.join(' · ') : 'workspace defaults'
}
