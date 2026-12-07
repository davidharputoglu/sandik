<!-- SPDX-License-Identifier: AGPL-3.0-or-later — Copyright (C) 2026 David HARPUTOGLU -->
<script>
  import { onMount } from 'svelte'
  import { api } from '../../lib/api.js'
  import { t, errorText, locale } from '../../lib/i18n.svelte.js'
  import { app } from '../../lib/session.svelte.js'
  import { toast } from '../../lib/toast.svelte.js'
  import Icon from '../Icon.svelte'

  let state = $state(null)
  let cfg = $state({ ...$state.snapshot(app.settings.updates || {}) })
  let busy = $state('')

  async function load() { state = await api.get('/api/system/updates') }
  onMount(() => load().catch(() => {}))

  async function check() {
    busy = 'check'
    try { state = await api.post('/api/system/updates/check'); if (!state.available && !state.error) toast(t('updates.up_to_date')) }
    catch (err) { toast(errorText(err), 'error') } finally { busy = '' }
  }
  async function install() {
    if (!confirm(t('updates.confirm', { version: state.latest.version }))) return
    busy = 'install'
    try { await api.post('/api/system/updates/install'); toast(t('updates.installing')); waitBack() }
    catch (err) { toast(errorText(err), 'error'); busy = '' }
  }
  async function waitBack() {
    // l'application redémarre : on attend qu'elle réponde de nouveau
    await new Promise((ok) => setTimeout(ok, 4000))
    for (let i = 0; i < 120; i++) {
      try { await api.get('/api/health'); window.location.reload(); return } catch { await new Promise((ok) => setTimeout(ok, 2000)) }
    }
  }
  async function modules() {
    busy = 'modules'
    try {
      const r = await api.post('/api/system/updates/modules')
      if (r.updated.length) {
        toast(t('updates.modules_done', { list: r.updated.join(', ') }))
        await api.post('/api/system/restart'); waitBack()
      } else toast(t('updates.modules_none'))
    } catch (err) { toast(errorText(err), 'error') } finally { busy = '' }
  }
  async function save() {
    busy = 'save'
    try {
      const body = { ...$state.snapshot(cfg) }
      await api.put('/api/settings/updates', body)
      app.settings.updates = { ...app.settings.updates, ...body }
      toast(t('common.saved'))
    } catch (err) { toast(errorText(err), 'error') } finally { busy = '' }
  }
  const when = (iso) => (iso ? new Date(iso).toLocaleString(locale()) : '—')
</script>

<section class="card card-body stack">
  <h2>{t('updates.title')}</h2>
  <p class="muted">{t('updates.intro')}</p>
  {#if state}
    <div class="grid-3 small">
      <div><span class="muted">{t('updates.current')}</span><br /><strong>{state.current}</strong></div>
      <div><span class="muted">{t('updates.method')}</span><br /><strong>{t(`updates.method_${state.method}`)}</strong></div>
      <div><span class="muted">{t('updates.checked')}</span><br /><strong>{when(state.checked_at)}</strong></div>
    </div>
    {#if state.error}<div class="alert {state.error === 'updates.vendor' ? 'info' : ''} small">{t(`updates.err.${state.error.split(':')[0].replace('updates.', '')}`)}</div>{/if}
    {#if state.available}
      <div class="alert info stack">
        <strong>{t('updates.available', { version: state.latest.version })}</strong>
        {#if state.latest.notes}<details><summary>{t('updates.notes')}</summary><pre>{state.latest.notes}</pre></details>{/if}
        {#if state.silent && state.latest.asset}
          <p class="small">{t('updates.silent_hint')}</p>
        {:else}
          <p class="small">{t(`updates.manual_${state.method}`)}</p>
        {/if}
      </div>
    {:else if state.latest}
      <div class="alert small">{t('updates.up_to_date')}</div>
    {/if}
    <div class="row wrap">
      <button class="btn" disabled={!!busy} onclick={check}><Icon name="refresh" size={16} />{t('updates.check')}</button>
      {#if state.available && state.silent && state.latest.asset}
        <button class="btn primary" disabled={!!busy} onclick={install}><Icon name="download" size={16} />{t('updates.install', { version: state.latest.version })}</button>
      {:else if state.available}
        <a class="btn primary" href={state.latest.asset?.browser_download_url || state.latest.url} target="_blank" rel="noopener"><Icon name="download" size={16} />{t('updates.download')}</a>
      {/if}
      <button class="btn" disabled={!!busy} onclick={modules}><Icon name="module" size={16} />{t('updates.modules_now')}</button>
    </div>
    {#if busy === 'install'}<div class="alert info small">{t('updates.installing')}</div>{/if}
  {:else}
    <p class="muted small">{t('common.loading')}</p>
  {/if}
</section>

<section class="card card-body stack">
  <h2>{t('updates.settings')}</h2>
  <label class="check"><input type="checkbox" bind:checked={cfg.auto_check} />{t('updates.auto_check')}</label>
  <label class="check"><input type="checkbox" bind:checked={cfg.auto_install} disabled={!cfg.auto_check} />{t('updates.auto_install')}</label>
  <label class="check"><input type="checkbox" bind:checked={cfg.modules_auto} disabled={!cfg.auto_check} />{t('updates.modules_auto')}</label>
  {#if !app.edition.updates_vendor}<details>
    <summary class="small">{t('updates.advanced')}</summary>
    <div class="grid-2" style="margin-top:10px">
      <label class="field"><span>{t('updates.repo')}</span><input class="input" bind:value={cfg.repo} placeholder={app.edition.updates_repo || 'owner/repo'} />
        <small class="hint">{t('updates.repo_hint')}</small></label>
      <label class="field"><span>{t('updates.token')}</span><input class="input" type="password" autocomplete="off" bind:value={cfg.token} />
        <small class="hint">{t('updates.token_hint')}</small></label>
    </div>
  </details>{/if}
  <div class="row"><span class="grow"></span><button class="btn primary" disabled={!!busy} onclick={save}>{t('common.save')}</button></div>
</section>

<style>
  pre { white-space: pre-wrap; max-height: 240px; overflow: auto; margin: 6px 0 0; font-size: 12px; }
</style>
