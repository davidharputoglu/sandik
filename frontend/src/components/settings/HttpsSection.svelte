<!-- SPDX-License-Identifier: AGPL-3.0-or-later — Copyright (C) 2026 David HARPUTOGLU -->
<script>
  import { api } from '../../lib/api.js'
  import { t, errorText } from '../../lib/i18n.svelte.js'
  import { toast } from '../../lib/toast.svelte.js'

  let { net = $bindable() } = $props()
  const KEYS = ['https_mode', 'https_domain', 'https_port', 'http_port', 'acme_email', 'acme_dns', 'cert_file', 'key_file']
  const pick = (n) => Object.fromEntries(KEYS.map((k) => [k, n[k] ?? (k.endsWith('port') ? (k === 'http_port' ? 80 : 443) : '')]))
  let form = $state(pick(net))
  let errors = $state([])
  let busy = $state(false)
  const info = $derived(net.https || {})

  async function save() {
    errors = []; busy = true
    try {
      const body = { ...$state.snapshot(form) }
      if (body.acme_dns === 'duckdns' && net.duckdns_token) body.duckdns_token = undefined
      net = await api.put('/api/system/network', body)
      form = pick(net)
      toast(t('common.saved'))
    } catch (err) {
      errors = err.details?.length ? err.details.map((d) => t(`https_err.${d.replace('https.', '')}`)) : [errorText(err)]
    } finally { busy = false }
  }
</script>

<section class="card card-body stack">
  <h2>{t('https.title')}</h2>
  <p class="muted">{t('https.intro')}</p>
  {#if net.docker}
    <div class="alert info small">{t('https.docker')}</div>
  {:else}
    {#if !info.available}<div class="alert small">{t('https.missing')}</div>{/if}
    <div class="modes">
      {#each ['off', 'auto', 'internal', 'custom'] as m}
        <label class="mode" class:on={form.https_mode === m}>
          <input type="radio" name="https_mode" value={m} bind:group={form.https_mode} />
          <strong>{t(`https.mode_${m}`)}</strong><small class="muted">{t(`https.mode_${m}_hint`)}</small>
        </label>
      {/each}
    </div>
    {#if form.https_mode !== 'off'}
      <div class="grid-2">
        <label class="field" class:span-2={form.https_mode === 'internal'}><span>{t('https.domain')}</span>
          <input class="input" bind:value={form.https_domain} placeholder={`${t('examples.subdomain')}.duckdns.org`} />
          <small class="hint">{t(form.https_mode === 'internal' ? 'https.domain_internal_hint' : 'https.domain_hint')}</small></label>
        {#if form.https_mode === 'auto'}
          <label class="field"><span>{t('https.acme_email')}</span><input class="input" type="email" bind:value={form.acme_email} /></label>
          <label class="field span-2"><span>{t('https.validation')}</span>
            <select class="input" bind:value={form.acme_dns}>
              <option value="">{t('https.validation_http')}</option>
              <option value="duckdns">{t('https.validation_duckdns')}</option>
            </select>
            <small class="hint">{t(form.acme_dns === 'duckdns' ? 'https.validation_duckdns_hint' : 'https.validation_http_hint')}</small></label>
        {/if}
        {#if form.https_mode === 'custom'}
          <label class="field"><span>{t('https.cert_file')}</span><input class="input" bind:value={form.cert_file} placeholder="C:\certs\fullchain.pem" /></label>
          <label class="field"><span>{t('https.key_file')}</span><input class="input" bind:value={form.key_file} placeholder="C:\certs\privkey.pem" /></label>
        {/if}
        <label class="field"><span>{t('https.https_port')}</span><input class="input" type="number" min="1" max="65535" bind:value={form.https_port} /></label>
        <label class="field"><span>{t('https.http_port')}</span><input class="input" type="number" min="1" max="65535" bind:value={form.http_port} /></label>
      </div>
      <div class="alert info small">{t('https.router_help', { port: form.https_port || 443, local: net.port })}</div>
    {/if}
    {#if errors.length}<div class="alert danger small"><ul>{#each errors as e}<li>{e}</li>{/each}</ul></div>{/if}
    {#if info.running}
      <div class="alert info small">{t('https.running', { url: info.url })}</div>
    {:else if info.error && form.https_mode !== 'off'}
      <div class="alert danger small">{t('https.not_running', { error: info.error })}</div>
    {/if}
    {#if info.log?.length && form.https_mode !== 'off'}
      <details class="small"><summary>{t('https.log')}</summary><pre>{info.log.join('\n')}</pre></details>
    {/if}
    <div class="row"><span class="grow"></span><button class="btn primary" disabled={busy} onclick={save}>{t('common.save')}</button></div>
  {/if}
</section>

<style>
  .modes { display: grid; gap: 10px; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); }
  .mode { display: grid; gap: 4px; padding: 12px 14px; border: 1px solid var(--border); border-radius: var(--radius); cursor: pointer; }
  .mode.on { border-color: var(--primary); background: var(--primary-soft); }
  :global([data-mode='dark']) .mode.on { background: color-mix(in srgb, var(--primary) 14%, transparent); }
  .mode input { position: absolute; opacity: 0; pointer-events: none; }
  pre { white-space: pre-wrap; word-break: break-all; max-height: 220px; overflow: auto; background: var(--surface-2); padding: 10px; border-radius: 8px; }
</style>
