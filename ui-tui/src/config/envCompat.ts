const LEGACY_PREFIX = 'HERMES_'
const RAYGENT_PREFIX = 'RAYGENT_'

for (const [key, value] of Object.entries(process.env)) {
  if (!key.startsWith(LEGACY_PREFIX) || value === undefined) {
    continue
  }

  const raygentKey = `${RAYGENT_PREFIX}${key.slice(LEGACY_PREFIX.length)}`

  if (process.env[raygentKey] === undefined) {
    process.env[raygentKey] = value
  }
}

export {}
