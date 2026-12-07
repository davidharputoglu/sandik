<!-- SPDX-License-Identifier: AGPL-3.0-or-later — Copyright (C) 2026 David HARPUTOGLU -->
<script>
  import { api } from '../../lib/api.js'
  import { t, i18n, errorText } from '../../lib/i18n.svelte.js'
  import { toast } from '../../lib/toast.svelte.js'
  import Icon from '../Icon.svelte'

  let { oninstalled } = $props()
  let items = $state(null)
  let error = $state('')
  let busy = $state('')
  let category = $state('')

  async function load() {
    error = ''; items = null
    try { items = (await api.get('/api/modules-admin/catalog')).modules } catch (err) { error = errorText(err); items = [] }
  }
  async function install(m) {
    busy = m.id
    try {
      await api.post(`/api/modules-admin/catalog/${m.id}/install`)
      toast(t('settings.modules.imported', { name: m.name }))
      oninstalled?.()
      load()
    } catch (err) { toast(errorText(err), 'error') } finally { busy = '' }
  }
  const categories = $derived([...new Set((items || []).flatMap((m) => m.categories || []))].sort())
  const shown = $derived((items || []).filter((m) => !category || (m.categories || []).includes(category)))
  const newer = (a, b) => (a || '').localeCompare(b || '', undefined, { numeric: true }) > 0
</script>

<section class="card card-body stack">
  <div class="row wrap">
    <div class="grow"><h2>{t('catalog.title')}</h2><p class="muted small">{t('catalog.intro')}</p></div>
    {#if items === null && !error}
      <span class="muted small">{t('common.loading')}</span>
    {:else}
      {#if categories.length}
        <select class="input cat" bind:value={category}>
          <option value="">{t('catalog.all')}</option>
          {#each categories as c}<option value={c}>{t(`catalog.cat.${c}`)}</option>{/each}
        </select>
      {/if}
      <button class="btn" onclick={load}><Icon name="refresh" size={16} />{t('catalog.refresh')}</button>
    {/if}
  </div>
  {#if items === null && !error}
    <button class="btn" onclick={load}>{t('catalog.show')}</button>
  {/if}
  {#if error}<div class="alert small">{error}</div>{/if}
  {#if items?.length}
    <div class="cards">
      {#each shown as m (m.id)}
        <article class="mod">
          <div class="row"><strong class="grow">{m.names?.[i18n.lang] || m.name}</strong><span class="muted small">v{m.version}</span></div>
          <p class="small">{m.descriptions?.[i18n.lang] || m.description}</p>
          <div class="row wrap small">{#each m.categories || [] as c}<span class="badge">{t(`catalog.cat.${c}`)}</span>{/each}</div>
          <div class="row">
            <span class="grow"></span>
            {#if m.installed_version && !newer(m.version, m.installed_version)}
              <span class="badge success">{t('catalog.installed')}</span>
            {:else}
              <button class="btn sm primary" disabled={busy === m.id} onclick={() => install(m)}>
                {m.installed_version ? t('catalog.update') : t('catalog.install')}</button>
            {/if}
          </div>
        </article>
      {/each}
    </div>
  {/if}
</section>

<style>
  .cards { display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); }
  .mod { display: grid; gap: 8px; align-content: start; padding: 14px; border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface); }
  .mod p { margin: 0; color: var(--muted); }
  .cat { width: auto; }
</style>
