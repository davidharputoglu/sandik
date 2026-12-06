<!-- SPDX-License-Identifier: AGPL-3.0-or-later — Copyright (C) 2026 David HARPUTOGLU -->
<script>
  import { onMount } from 'svelte'
  import { api } from '../lib/api.js'
  import { t, i18n, errorText, locale } from '../lib/i18n.svelte.js'
  import { money, date } from '../lib/format.js'
  import { app } from '../lib/session.svelte.js'
  import { toast } from '../lib/toast.svelte.js'
  import Icon from './Icon.svelte'
  import Modal from './Modal.svelte'

  // doc : devis affiché ; client : son client ; beforeOpen : enregistre le devis si besoin ; onchange : document mis à jour
  let { doc, client, beforeOpen, onchange } = $props()
  let requests = $state([])
  let form = $state(null)
  let link = $state('')
  let busy = $state(false)
  let error = $state('')

  const enabled = $derived(app.settings.signature?.enabled !== false)
  const canRequest = $derived(enabled && ['draft', 'sent'].includes(doc.status))
  async function load() { if (doc.id) requests = await api.get(`/api/documents/${doc.id}/signatures`) }
  onMount(load)

  function fill(text) {
    const vars = { numero: doc.number || '', client: client?.name || '', objet: doc.title || '', montant: money(doc.total_ttc),
      date: date(doc.issue_date), entreprise: app.settings.company.name || '' }
    return text.replace(/\{(\w+)\}/g, (m, k) => vars[k] ?? m)
  }
  async function open() {
    if (beforeOpen && !(await beforeOpen())) return
    const tpl = app.settings.email?.templates?.signature || {}
    error = ''; link = ''
    form = { to: client?.email || '', cc: '', send_email: !!app.settings.email?.smtp_host, attach_pdf: true,
      subject: fill(tpl.subject || t('email_default.signature.subject')), body: fill(tpl.body || t('email_default.signature.body')) }
  }
  async function submit(e) {
    e.preventDefault()
    busy = true; error = ''
    try {
      const res = await api.post(`/api/documents/${doc.id}/signature`, { ...$state.snapshot(form), lang: i18n.lang })
      link = res.url
      onchange?.(res.document)
      if (form.send_email) toast(t('sign.sent', { to: form.to }))
      load()
    } catch (err) { error = errorText(err) } finally { busy = false }
  }
  async function cancel(r) {
    await api.del(`/api/documents/${doc.id}/signatures/${r.id}`)
    load()
  }
  function copy() { navigator.clipboard?.writeText(link); toast(t('settings.network.copied')) }
  const when = (iso) => (iso ? new Date(iso).toLocaleString(locale()) : '')
  const BADGE = { pending: 'info', signed: 'success', refused: 'danger', cancelled: '', expired: 'warning', changed: 'warning' }
</script>

{#if doc.type === 'quote' && doc.id}
  <section class="card card-body stack">
    <div class="row"><h3 class="grow">{t('sign.title')}</h3>
      {#if canRequest}<button class="btn sm primary" onclick={open}><Icon name="pen" size={15} />{t('sign.request')}</button>{/if}
    </div>
    {#if !enabled}<p class="muted small">{t('sign.disabled')}</p>{/if}
    {#if !requests.length}
      <p class="muted small">{t('sign.none')}</p>
    {/if}
    {#each requests as r (r.id)}
      <div class="req">
        <div class="row"><span class="badge {BADGE[r.status]}">{t(`sign.state.${r.status}`)}</span><span class="grow"></span>
          {#if r.status === 'pending'}<button class="btn sm ghost danger" onclick={() => cancel(r)}>{t('sign.cancel')}</button>{/if}</div>
        <div class="small muted">
          {t('sign.requested', { date: when(r.created_at) })}{r.email ? ` — ${r.email}` : ''}
          {#if r.opened_at}<br />{t('sign.opened', { date: when(r.opened_at) })}{/if}
          {#if r.status === 'signed'}<br /><strong>{t('sign.signed_by', { name: r.signer_name, date: when(r.signed_at) })}</strong>{#if r.signer_quality} ({r.signer_quality}){/if}{/if}
          {#if r.status === 'refused'}<br />{t('sign.refused_on', { date: when(r.signed_at) })}{#if r.comment} — « {r.comment} »{/if}{/if}
          {#if r.status === 'pending'}<br />{t('sign.expires', { date: when(r.expires_at) })}{/if}
        </div>
      </div>
    {/each}
  </section>
{/if}

{#if form}
  <Modal title={t('sign.modal_title', { number: doc.number || '' })} onclose={() => (form = null)} width="640px">
    {#if link}
      <div class="stack">
        <div class="alert info">{form.send_email ? t('sign.done_sent') : t('sign.done_link')}</div>
        <div class="row"><input class="input grow" readonly value={link} /><button class="btn" onclick={copy}><Icon name="copy" size={16} />{t('sign.copy')}</button></div>
        <p class="muted small">{t('sign.link_hint')}</p>
      </div>
    {:else}
      <form class="stack" id="sign-form" onsubmit={submit}>
        {#if error}<div class="alert danger">{error}</div>{/if}
        <p class="muted small">{t('sign.intro')}</p>
        <label class="check"><input type="checkbox" bind:checked={form.send_email} disabled={!app.settings.email?.smtp_host} />{t('sign.send_email')}</label>
        {#if !app.settings.email?.smtp_host}<div class="alert small">{t('errors.email.not_configured')} <a href="#/parametres/email">{t('settings.tabs.email')}</a></div>{/if}
        {#if form.send_email}
          <label class="field"><span>{t('doc.email.to')}</span><input class="input" bind:value={form.to} required /></label>
          <label class="field"><span>{t('doc.email.cc')}</span><input class="input" bind:value={form.cc} /></label>
          <label class="field"><span>{t('settings.email.subject')}</span><input class="input" bind:value={form.subject} required /></label>
          <label class="field"><span>{t('settings.email.body')}</span><textarea class="input" rows="8" bind:value={form.body}></textarea>
            <small class="hint">{t('sign.body_hint')}</small></label>
          <label class="check"><input type="checkbox" bind:checked={form.attach_pdf} />{t('doc.email.attach_pdf')}</label>
        {/if}
      </form>
    {/if}
    {#snippet footer()}
      {#if link}
        <button class="btn primary" onclick={() => (form = null)}>{t('common.close')}</button>
      {:else}
        <button class="btn" onclick={() => (form = null)}>{t('common.cancel')}</button>
        <button class="btn primary" type="submit" form="sign-form" disabled={busy}><Icon name={form.send_email ? 'send' : 'link'} size={16} />
          {form.send_email ? t('sign.send') : t('sign.create_link')}</button>
      {/if}
    {/snippet}
  </Modal>
{/if}

<style>
  .req { display: grid; gap: 6px; padding-top: 10px; border-top: 1px solid var(--border); }
</style>
