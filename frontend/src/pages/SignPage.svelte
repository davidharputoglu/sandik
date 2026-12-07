<!-- SPDX-License-Identifier: AGPL-3.0-or-later — Copyright (C) 2026 David HARPUTOGLU -->
<!-- Page publique : le client consulte le devis et le signe (aucun compte nécessaire). -->
<script>
  import { onMount } from 'svelte'
  import { api } from '../lib/api.js'
  import { t, i18n, LANGS, setLang, errorText, locale, unitLabel } from '../lib/i18n.svelte.js'
  import { money, number, percent, date } from '../lib/format.js'
  import Icon from '../components/Icon.svelte'

  let { token } = $props()
  let page = $state(null)
  let failed = $state('')
  let name = $state('')
  let quality = $state('')
  let email = $state('')
  let accept = $state(false)
  let error = $state('')
  let busy = $state(false)
  let refusing = $state(false)
  let comment = $state('')
  let canvas = $state()
  let hasInk = $state(false)
  let drawing = false

  async function load() {
    try {
      page = await api.get(`/api/sign/${token}`)
      name ||= page.suggested.name || ''
      email ||= page.suggested.email || ''
    } catch (err) { failed = err.status === 404 ? t('sign_page.not_found') : errorText(err) }
  }
  onMount(load)

  const pos = (e) => {
    const r = canvas.getBoundingClientRect()
    return [((e.clientX - r.left) * canvas.width) / r.width, ((e.clientY - r.top) * canvas.height) / r.height]
  }
  function ctx() {
    const c = canvas.getContext('2d')
    c.lineWidth = 3.2; c.lineCap = 'round'; c.lineJoin = 'round'; c.strokeStyle = '#17252f'
    return c
  }
  function down(e) {
    drawing = true
    canvas.setPointerCapture?.(e.pointerId)
    const c = ctx(); c.beginPath(); c.moveTo(...pos(e)); c.lineTo(...pos(e)); c.stroke()
    hasInk = true
  }
  function move(e) {
    if (!drawing) return
    const c = ctx(); c.lineTo(...pos(e)); c.stroke()
  }
  function up() { drawing = false }
  function clear() { canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height); hasInk = false }

  async function sign(e) {
    e.preventDefault()
    error = ''
    if (!hasInk) { error = t('errors.sign.image_required'); return }
    if (!accept) { error = t('errors.sign.consent_required'); return }
    busy = true
    try {
      await api.post(`/api/sign/${token}`, { name, quality, email, accept, signature: canvas.toDataURL('image/png'), lang: i18n.lang })
      await load()
    } catch (err) { error = errorText(err) } finally { busy = false }
  }
  async function refuse() {
    busy = true; error = ''
    try {
      await api.post(`/api/sign/${token}/refuse`, { comment, lang: i18n.lang })
      refusing = false
      await load()
    } catch (err) { error = errorText(err) } finally { busy = false }
  }
  const doc = $derived(page?.document)
  const co = $derived(page?.company)
  const when = (iso) => (iso ? new Date(iso).toLocaleString(locale()) : '')
</script>

<div class="sign-wrap">
  {#if failed}
    <div class="card card-body center-msg"><Icon name="alert" size={28} /><h2>{failed}</h2></div>
  {:else if !page}
    <div class="center-msg muted">{t('common.loading')}</div>
  {:else}
    <header class="top">
      {#if co.has_logo}<img class="logo" src={`/api/sign/${token}/logo`} alt="" />{/if}
      <div class="grow">
        <strong class="co">{co.name}</strong>
        <div class="muted small">{[co.address_line1, co.address_line2, [co.postal_code, co.city].filter(Boolean).join(' ')].filter(Boolean).join(' · ')}</div>
        <div class="muted small">{[co.phone, co.email].filter(Boolean).join(' · ')}</div>
      </div>
      {#if i18n.available.length > 1}
        <select class="input lang" value={i18n.lang} onchange={(e) => setLang(e.currentTarget.value)} aria-label={t('nav.language')}>
          {#each i18n.available as code}<option value={code}>{LANGS[code]?.name || code}</option>{/each}
        </select>
      {/if}
    </header>

    <section class="card">
      <div class="card-head">
        <div class="grow">
          <h1>{t('doc.types.quote')} {doc.number}</h1>
          {#if doc.title}<div class="muted">{doc.title}</div>{/if}
        </div>
        <a class="btn" href={`/api/sign/${token}/pdf?lang=${i18n.lang}`} target="_blank" rel="noopener"><Icon name="download" size={16} />{t('sign_page.pdf')}</a>
      </div>
      <div class="card-body stack">
        <div class="meta small">
          <span>{t('doc.issue_date')} : <strong>{date(doc.issue_date)}</strong></span>
          {#if doc.valid_until}<span>{t('doc.valid_until')} : <strong>{date(doc.valid_until)}</strong></span>{/if}
          <span>{t('doc.client')} : <strong>{doc.client?.name || doc.client_name}</strong></span>
        </div>
        {#if doc.intro}<p class="pre">{doc.intro}</p>{/if}
        <div class="table-wrap">
          <table class="table">
            <thead><tr><th>{t('print.description')}</th><th class="num">{t('print.qty')}</th><th class="num">{t('print.unit_price')}</th><th class="num">{t('print.vat')}</th><th class="num">{t('print.total_ht')}</th></tr></thead>
            <tbody>
              {#each doc.lines as l}
                {#if l.kind === 'section'}<tr class="section"><td colspan="5"><strong>{l.label}</strong></td></tr>
                {:else if l.kind === 'text'}<tr><td colspan="5" class="muted pre">{l.label}</td></tr>
                {:else}
                  <tr><td><strong>{l.label}</strong>{#if l.description}<div class="muted small pre">{l.description}</div>{/if}</td>
                    <td class="num">{number(l.quantity)} {unitLabel(l.unit)}</td><td class="num">{money(l.unit_price)}</td>
                    <td class="num">{percent(l.vat_rate)}</td><td class="num">{money(l.total_ht)}</td></tr>
                {/if}
              {/each}
            </tbody>
          </table>
        </div>
        <div class="totals">
          <div><span>{t('doc.total_ht')}</span><strong class="num">{money(doc.total_ht)}</strong></div>
          {#each doc.vat_breakdown || [] as b}<div class="muted"><span>{t('doc.vat_at', { rate: percent(b.rate) })}</span><span class="num">{money(b.vat)}</span></div>{/each}
          <div class="ttc"><span>{t('doc.total_ttc')}</span><strong class="num">{money(doc.total_ttc)}</strong></div>
        </div>
        {#if doc.vat_exemption_text}<p class="small"><strong>{doc.vat_exemption_text}</strong></p>{/if}
        {#if doc.notes}<p class="pre small">{doc.notes}</p>{/if}
      </div>
    </section>

    {#if page.state === 'signed'}
      <div class="card card-body done ok"><Icon name="check" size={26} />
        <div><h2>{t('sign_page.signed_title')}</h2><p>{t('sign_page.signed_text', { name: page.signer_name, date: when(page.signed_at) })}</p></div></div>
    {:else if page.state === 'refused'}
      <div class="card card-body done"><Icon name="x" size={26} /><div><h2>{t('sign_page.refused_title')}</h2><p>{t('sign_page.refused_text')}</p></div></div>
    {:else if page.state !== 'pending'}
      <div class="card card-body done"><Icon name="alert" size={26} /><div><h2>{t(`sign_page.state_${page.state}`)}</h2><p>{t('sign_page.contact', { company: co.name })}</p></div></div>
    {:else}
      <form class="card card-body stack" onsubmit={sign}>
        <h2>{t('sign_page.title')}</h2>
        <p class="muted small">{t('sign_page.intro', { date: when(page.expires_at) })}</p>
        <div class="grid-2">
          <label class="field"><span>{t('sign_page.name')} *</span><input class="input" bind:value={name} required minlength="2" autocomplete="name" /></label>
          {#if page.ask_quality}
            <label class="field"><span>{t('sign_page.quality')}</span><input class="input" bind:value={quality} placeholder={t('sign_page.quality_placeholder')} /></label>
          {/if}
          <label class="field"><span>{t('sign_page.email')}</span><input class="input" type="email" bind:value={email} autocomplete="email" />
            <small class="hint">{t('sign_page.email_hint')}</small></label>
        </div>
        <div class="field"><span>{t('sign_page.draw')} *</span>
          <div class="pad">
            <canvas bind:this={canvas} width="720" height="220" onpointerdown={down} onpointermove={move} onpointerup={up}
              onpointerleave={up} aria-label={t('sign_page.draw')}></canvas>
            {#if !hasInk}<span class="ph">{t('sign_page.draw_hint')}</span>{/if}
          </div>
          <div class="row"><span class="grow"></span><button type="button" class="btn sm ghost" onclick={clear}>{t('sign_page.clear')}</button></div>
        </div>
        <label class="check consent"><input type="checkbox" bind:checked={accept} />
          <span>{page.consent_text || t('sign_page.consent', { number: doc.number, total: money(doc.total_ttc) })}</span></label>
        {#if error}<div class="alert danger">{error}</div>{/if}
        <div class="row wrap">
          <button type="button" class="btn ghost danger" onclick={() => (refusing = true)}>{t('sign_page.refuse')}</button>
          <span class="grow"></span>
          <button class="btn primary big" disabled={busy}><Icon name="pen" size={18} />{t('sign_page.sign')}</button>
        </div>
        <p class="muted small legal">{t('sign_page.legal')}</p>
      </form>
      {#if refusing}
        <div class="card card-body stack">
          <h3>{t('sign_page.refuse_title')}</h3>
          <textarea class="input" rows="3" bind:value={comment} placeholder={t('sign_page.refuse_reason')}></textarea>
          <div class="row"><span class="grow"></span>
            <button class="btn" onclick={() => (refusing = false)}>{t('common.cancel')}</button>
            <button class="btn danger" disabled={busy} onclick={refuse}>{t('sign_page.refuse_confirm')}</button></div>
        </div>
      {/if}
    {/if}
    <footer class="muted small foot">{t('sign_page.powered')}</footer>
  {/if}
</div>

<style>
  .sign-wrap { max-width: 920px; margin: 0 auto; padding: 24px 16px 48px; display: grid; gap: 16px; }
  .top { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
  .logo { max-height: 56px; max-width: 160px; object-fit: contain; }
  .co { font-family: var(--font-head); font-size: 18px; }
  .lang { width: auto; }
  .meta { display: flex; gap: 18px; flex-wrap: wrap; }
  .pre { white-space: pre-line; margin: 0; }
  .section td { background: var(--surface-2); }
  .totals { margin-inline-start: auto; width: min(320px, 100%); display: grid; gap: 4px; }
  .totals div { display: flex; justify-content: space-between; gap: 12px; }
  .totals .ttc { border-top: 2px solid var(--primary-strong); padding-top: 6px; font-size: 16px; color: var(--primary-strong); }
  .pad { position: relative; border: 1.5px dashed var(--border); border-radius: var(--radius); background: #fff; }
  canvas { display: block; width: 100%; height: auto; aspect-ratio: 720 / 220; touch-action: none; cursor: crosshair; }
  .ph { position: absolute; inset: 0; display: grid; place-items: center; color: #8a98a3; pointer-events: none; }
  .consent { align-items: flex-start; }
  .consent input { margin-top: 3px; }
  .big { height: 44px; padding: 0 20px; font-size: 15px; }
  .done { display: flex; gap: 14px; align-items: flex-start; }
  .done.ok { border-color: color-mix(in srgb, var(--success) 40%, var(--border)); }
  .done p { margin: 4px 0 0; }
  .center-msg { min-height: 60vh; display: grid; place-items: center; text-align: center; gap: 10px; }
  .foot { text-align: center; }
  .legal { margin: 0; }
</style>
