import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import type { FreeModelId, Panel } from '../types'
import { registerBridge, startBridge } from './bridge'
import { nameOf, registerLimits, shortTokens, span, startLimits } from './limits'
import { LEVELS, pickEffort, pickModel, registerModel, SHOWN, startModel, TIER_NAMES } from './model'
import { pickProvider, PROVIDER_NAMES, PROVIDERS, registerProvider, startProvider } from './provider'
import { flowLabel, rateLabel, withRate } from './speed'

const panel = atom({ plugin: 'provider-picker', key: 'panel' } as const, null)
type FreeChoice = { id: FreeModelId; label: string; available: boolean }
const freeChoices = atom({ plugin: 'provider-picker', key: 'freeChoices' } as const, [] as FreeChoice[])

const severity = (percent: number) => percent >= 90 ? 'CRIT' : percent >= 70 ? 'WARN' : ''
const percentLabel = (percent: number) => [`${percent}%`, severity(percent)].filter(Boolean).join(' ')
const fit = (text: string, columns: number) => text.length > columns ? text.slice(0, columns - 1) + '…' : text

export const register: Register = (on, options) => {
  registerProvider(on, options)
  registerModel(on, options)
  registerLimits(on, options)
  registerBridge(on, options)

  on('session.start', async ($, e, next) => {
    const result = await next(e)
    await startModel($)
    await startProvider($)
    await startLimits($)
    await startBridge($)
    return result
  })

  on('ui.render', { component: 'AbovePromptList' }, async ($, e, next) => {
    if (e.surface !== 'terminal' || e.props.hasSurvey) return next(e)

    const rows = [...e.props.rows]
    const ours = rows.findIndex(row => row.plugin === 'provider-picker')
    const ponytail = rows.findIndex(row => row.plugin === 'ponytail')
    if (ponytail < 0 || ours <= ponytail) return next(e)

    // Pass every tree through unchanged. Only lift the bridge row above Ponytail.
    rows.splice(ponytail, 0, ...rows.splice(ours, 1))
    return next({ ...e, props: { ...e.props, rows } })
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const { bodyColumns, hasSurvey, isWorking, maxRows } = e.props
    if (e.surface !== 'terminal' || hasSurvey || maxRows <= 0) return next(e)

    const provider = await read($, { plugin: 'provider-picker', key: 'current' })
    if (provider == null) return next(e)

    const { Box, Button, Text } = $.ui.resolve(e)
    const open = await read($, panel)
    const queued = await read($, { plugin: 'provider-picker', key: 'waiting' }) ?? null
    const effort = await read($, { plugin: 'provider-picker', key: 'level' })
    const isAuto = await read($, { plugin: 'provider-picker', key: 'auto' })
    const lastPick = await read($, { plugin: 'provider-picker', key: 'picked' }) ?? null
    const ownTier = await read($, { plugin: 'provider-picker', key: 'tier' }) ?? null
    const ids = await read($, { plugin: 'provider-picker', key: 'models' })
    const reading = await read($, { plugin: 'provider-picker', key: 'fill' })
    const quota = provider === 'codex' ? await read($, { plugin: 'provider-picker', key: 'plan' }) : null
    const route = provider === 'freemodels' ? await read($, { plugin: 'provider-picker', key: 'route' }) ?? null : null
    const speed = isWorking ? await read($, { plugin: 'provider-picker', key: 'speed' }) ?? null : null
    const rate = speed ? ` · ${rateLabel(speed.tokens_per_s)}` : ''
    // FreeRouter names its source and model; other providers the model of the last response.
    const routeLabel = route ? `via ${route.source} · ${route.model}${rate}` : speed ? `${speed.model}${rate}` : ''
    const worked = provider === 'freemodels' && !isWorking
      ? await read($, { plugin: 'provider-picker', key: 'worked' }) ?? [] : []
    const speeds = provider !== 'freemodels' && !isWorking
      ? await read($, { plugin: 'provider-picker', key: 'speeds' }) ?? [] : []
    const answers = [...worked.map(each => ({ ...each, name: `${each.source} · ${each.model}` })),
      ...(worked.length ? [] : speeds.map(each => ({ ...each, name: each.model })))]
      .map(each => [withRate(each.name, each.tokens_per_s, each.min, each.max), flowLabel(each)].filter(Boolean).join(' '))
    const used = isWorking ? 0 : await read($, { plugin: 'provider-picker', key: 'tokens' }) ?? 0
    const written = await read($, { plugin: 'provider-picker', key: 'output' }) ?? 0
    const workedLabel = [answers.length ? `Answered by ${answers.join('; ')}` : '', used ? `${shortTokens(used)} tokens (${flowLabel({ input_tokens: used - written, output_tokens: written })})` : '']
      .filter(Boolean).join(' · ')
    const isBroken = provider === 'broken'
    const providerLabel = isBroken ? 'Switch stopped' : PROVIDER_NAMES[provider]
    const modelTier = isAuto ? lastPick : ownTier
    const configuredModel = modelTier === null ? '' : ids?.[modelTier] || modelTier
    const sessionModel = isBroken || isAuto ? '' : await $.session.model()
    const modelId = !sessionModel || sessionModel === ownTier ? configuredModel : sessionModel
    const modelPrefix = isAuto
      ? lastPick === null ? 'Auto · no pick yet' : `Auto · last ${TIER_NAMES[lastPick]}: `
      : ownTier === null ? '' : `${TIER_NAMES[ownTier]} · `
    const effortLabel = `Effort ${effort ?? 'unknown'}`
    const effortChoice = (value: string) => value[0]?.toUpperCase() + value.slice(1)
    const status = isBroken ? 'Requests paused. Pick a provider.'
      : queued === null ? '' : `Next: ${PROVIDER_NAMES[queued]} after answer`
    const reservedStatus = bodyColumns >= 95 && status ? status.length + 1 : 0
    const modelWidth = Math.max(12, bodyColumns - providerLabel.length - effortLabel.length - 15 - reservedStatus)
    const modelLabel = isBroken ? 'model unknown' : fit(modelPrefix + modelId, modelWidth)
    const measuredContext = reading && reading.window > 0 && reading.tokens !== undefined ? reading : null
    const contextPercent = measuredContext?.tokens !== undefined
      ? Math.round(100 * measuredContext.tokens / measuredContext.window) : undefined
    const limits = quota?.limits.map(limit => {
      const left = limit.resets_at === null ? null : limit.resets_at - quota.at / 1000
      return {
        minutes: limit.window_minutes,
        percent: left !== null && left <= 0 ? undefined : Math.round(limit.used_percent),
        reset: left === null ? 'reset time unavailable' : left <= 0 ? 'reset · no new reading' : `resets in ${span(left)}`,
      }
    }) ?? []
    const brief = (percent: number | undefined) => percent === undefined ? '--' : percentLabel(percent)
    const planBrief = (minutes: number) => {
      const limit = limits.find(each => each.minutes === minutes)
      return limit && limit.percent === undefined ? 'reset' : brief(limit?.percent)
    }
    const metrics = [
      `Ctx ${brief(contextPercent)}`,
      ...(provider === 'codex' ? [`5h ${planBrief(300)}`, `7d ${planBrief(10_080)}`] : []),
      // While a turn runs, which model answers it and how fast.
      ...(isWorking && routeLabel ? [routeLabel] : []),
    ]
    if (maxRows === 1) {
      // The host reserves one row for “n more” when scrolling, so there is no body here.
      const start = `${providerLabel} · `
      const end = ` · ${effort ?? '?'} | ${metrics.join(' | ')}`
      const summaryModel = fit(isAuto ? `Auto ${modelId}`.trimEnd() : modelId || '?',
        Math.max(1, bodyColumns - start.length - end.length))
      return <Text wrap="truncate-end">{isBroken ? 'Switch stopped · model unknown · requests paused'
        : `${start}${summaryModel}${end}${status ? ` | ${status}` : ''}`}</Text>
    }

    const toggle = (nextPanel: Panel) => update($, panel, old => old === nextPanel ? null : nextPanel)
    const openModel = async () => {
      if (provider !== 'freemodels' || open === 'model') return toggle('model')
      await update($, freeChoices, () => [])
      await toggle('model')
      try {
        const base = await $.env.get('ANTHROPIC_BASE_URL')
        const origin = /^http:\/\/127\.0\.0\.1:\d+/.exec(base ?? '')?.[0]
        let rows: unknown
        if (origin && origin !== 'http://127.0.0.1:9') {
          try {
            const reply = await $.http.fetch(`${origin}/web/api/freemodels/choices`)
            if (reply.ok) rows = (JSON.parse(reply.text) as { models?: unknown }).models
          } catch {
            // An older bridge has no choices route: use the script below.
          }
        }
        if (!Array.isArray(rows)) {
          const folder = await $.env.get('CLAUDE_CODE_BRIDGE_HOME')
          const run = await $.process.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
            `${folder}\\tools\\freemodels.ps1`, '-ListModels'], { timeoutMs: 55_000 })
          rows = JSON.parse(run.stdout.trim())
        }
        if (Array.isArray(rows)) await update($, freeChoices, () => rows as FreeChoice[])
      } catch {
        $.ui.toast('Could not load the FreeRouter models. Close the picker and try again.')
      }
    }
    const freeRows = open === 'model' && provider === 'freemodels' ? await read($, freeChoices) ?? [] : []
    const close = () => update($, panel, () => null)
    const choose = async (action: () => Promise<void>) => {
      await close()
      await action()
    }
    const closeButton = <Button key="close" label="Close" onPress={close} />
    const option = (key: string, label: string, selected: boolean, action: () => Promise<void>) =>
      <Button key={key} label={selected ? `* ${label}` : label}
        variant={selected ? 'primary' : undefined} onPress={() => choose(action)} />
    const isFreeTier = (id: string) => /^(?:(?:freemodels|freerouter)-)?(?:auto|light|standard|heavy|extreme)$/.test(id)
    const tierChoices = freeRows.filter(row => isFreeTier(row.id))
    const namedChoices = freeRows.filter(row => !isFreeTier(row.id))
      .sort((a, b) => Number(b.available) - Number(a.available))
    const freeChoice = (row: FreeChoice) => row.available
      ? option(row.id, row.label, !isAuto && modelId === row.id, () => pickModel($, row.id))
      : <Text key={row.id} dimColor>{row.label} (Unavailable)</Text>
    const statusInline = providerLabel.length + modelLabel.length + effortLabel.length + status.length + 15 <= bodyColumns

    const limitLine = (label: string, percent: number | undefined, words: string, canClose = false) => {
      const used = Math.max(0, Math.min(8, Math.round((percent ?? 0) * 8 / 100)))
      const color = percent === undefined ? 'subtle' : percent >= 90 ? 'error' : percent >= 70 ? 'warning' : 'success'
      return (
        <Box key={label} columnGap={1} flexWrap="wrap">
          <Text dimColor>{label.padEnd(8)}</Text>
          <Text color={color}>{`[${'#'.repeat(used)}${'.'.repeat(8 - used)}]`}</Text>
          <Text>{words}</Text>
          {canClose ? closeButton : null}
        </Box>
      )
    }

    return (
      <Box flexDirection="column">
        <Box columnGap={1} flexWrap="wrap">
          <Button key="provider" label={providerLabel} onPress={() => toggle('provider')} />
          <Button key="model" label={modelLabel || 'model unknown'} onPress={openModel} />
          <Button key="effort" label={effortLabel} onPress={() => toggle('effort')} />
          {status && statusInline ? <Text color={isBroken ? 'error' : 'text'}>{status}</Text> : null}
        </Box>
        {status && !statusInline ? <Text color={isBroken ? 'error' : 'text'} wrap="truncate-end">{status}</Text> : null}
        <Box columnGap={1} flexWrap="wrap">
          {metrics.map((metric, index) => (
            <Box key={metric} columnGap={1}>
              {index === 0 ? null : <Text dimColor>|</Text>}
              <Text color={metric.endsWith('CRIT') ? 'error' : metric.endsWith('WARN') ? 'warning' : 'text'}>{metric}</Text>
            </Box>
          ))}
          <Button key="limits" label="Limits" onPress={() => toggle('limits')} />
        </Box>
        {workedLabel ? <Text dimColor wrap="wrap">{workedLabel}</Text> : null}
        {open === 'provider' ? (
          <Box columnGap={1} flexWrap="wrap">
            {PROVIDERS.map(value => option(`via-${value}`, PROVIDER_NAMES[value], provider === value,
              () => pickProvider($, value, isWorking)))}
            {closeButton}
          </Box>
        ) : null}
        {open === 'model' ? (
          <Box flexDirection="column">
            <Box columnGap={1} flexWrap="wrap">
              {isBroken ? <Text>Pick a provider to restore model mappings.</Text>
                : option('model-auto', 'Auto', isAuto === true, () => pickModel($, 'auto'))}
              {closeButton}
              {!isBroken && isAuto ? <Text dimColor>Press Auto again to turn off</Text> : null}
            </Box>
            {provider === 'freemodels' ? (
              <Box flexDirection="column">
                {freeRows.length === 0 ? <Text dimColor>Waiting for FreeRouter</Text> : null}
                {tierChoices.length ? (
                  <Box columnGap={1} flexWrap="wrap">{tierChoices.map(freeChoice)}</Box>
                ) : null}
                {namedChoices.length ? (
                  <Box columnGap={1} flexWrap="wrap">
                    <Text dimColor>Named models</Text>
                    {namedChoices.map(freeChoice)}
                  </Box>
                ) : null}
              </Box>
            ) : !isBroken ? SHOWN.map(value => (
              <Box key={value} columnGap={1}>
                <Box width={15} flexShrink={0}>
                  {option(`model-${value}`, TIER_NAMES[value], !isAuto && ownTier === value, () => pickModel($, value))}
                </Box>
                <Text wrap="wrap">{ids?.[value] || value}</Text>
              </Box>
            )) : null}
          </Box>
        ) : null}
        {open === 'effort' ? (
          <Box columnGap={1} flexWrap="wrap">
            {LEVELS.map(value => option(`effort-${value}`, effortChoice(value), effort === value, () => pickEffort($, value)))}
            {closeButton}
          </Box>
        ) : null}
        {open === 'limits' ? (
          <Box flexDirection="column">
            {limitLine('Context', contextPercent, contextPercent === undefined || reading?.tokens === undefined
              ? `no reading yet${reading?.window ? ` · ${shortTokens(reading.window)} window` : ''}`
              : `${percentLabel(contextPercent)} · ${shortTokens(reading.tokens)} / ${shortTokens(reading.window)}`, provider !== 'codex')}
            {provider === 'codex' && limits.length === 0 ? (
              <Box columnGap={1} flexWrap="wrap"><Text>Plan limits: waiting for first Codex reading</Text>{closeButton}</Box>
            ) : null}
            {limits.map((limit, index) => limitLine(nameOf(limit.minutes), limit.percent,
              limit.percent === undefined ? limit.reset : `${percentLabel(limit.percent)} · ${limit.reset}`,
              index === limits.length - 1))}
          </Box>
        ) : null}
      </Box>
    )
  })
}
