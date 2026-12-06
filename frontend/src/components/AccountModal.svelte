<!-- SPDX-License-Identifier: AGPL-3.0-or-later — Copyright (C) 2026 David HARPUTOGLU -->
<script>
  import { api } from '../lib/api.js'
  import { t, errorText } from '../lib/i18n.svelte.js'
  import { app } from '../lib/session.svelte.js'
  import { toast } from '../lib/toast.svelte.js'
  import Modal from './Modal.svelte'

  let { onclose } = $props()
  let name = $state(app.auth?.user?.name || '')
  let current = $state('')
  let next = $state('')
  let confirmPw = $state('')
  let error = $state('')

  async function save(e) {
    e.preventDefault()
    error = ''
    if (next && next !== confirmPw) { error = t('account.mismatch'); return }
    try {
      const body = { name }
      if (next) Object.assign(body, { current_password: current, new_password: next })
      const res = await api.put('/api/auth/me', body)
      app.auth.user = res.user
      toast(next ? t('account.password_changed') : t('common.saved'))
      onclose()
    } catch (err) { error = errorText(err) }
  }
</script>

<Modal title={t('account.title')} {onclose} width="480px">
  <form id="account-form" class="stack" onsubmit={save}>
    {#if error}<div class="alert danger">{error}</div>{/if}
    <p class="muted small">{app.auth?.user?.email} · {t(`users.role_${app.auth?.user?.role}`)}</p>
    <label class="field"><span>{t('users.name')}</span><input class="input" bind:value={name} required /></label>
    <h3>{t('account.change_password')}</h3>
    <label class="field"><span>{t('account.current')}</span><input class="input" type="password" autocomplete="current-password" bind:value={current} required={!!next} /></label>
    <label class="field"><span>{t('account.new')}</span><input class="input" type="password" minlength="8" autocomplete="new-password" bind:value={next} /></label>
    <label class="field"><span>{t('account.confirm')}</span><input class="input" type="password" minlength="8" autocomplete="new-password" bind:value={confirmPw} required={!!next} /></label>
    <small class="hint">{t('account.hint')}</small>
  </form>
  {#snippet footer()}
    <button class="btn" onclick={onclose}>{t('common.cancel')}</button>
    <button class="btn primary" type="submit" form="account-form">{t('common.save')}</button>
  {/snippet}
</Modal>
