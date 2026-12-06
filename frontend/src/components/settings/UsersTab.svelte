<!-- SPDX-License-Identifier: AGPL-3.0-or-later — Copyright (C) 2026 David HARPUTOGLU -->
<script>
  import { onMount } from 'svelte'
  import { api } from '../../lib/api.js'
  import { t, errorText, locale } from '../../lib/i18n.svelte.js'
  import { app } from '../../lib/session.svelte.js'
  import { toast } from '../../lib/toast.svelte.js'
  import Icon from '../Icon.svelte'
  import Modal from '../Modal.svelte'

  let users = $state([])
  let edit = $state(null)
  let error = $state('')
  const authOn = $derived(app.auth?.auth_enabled)
  const ROLES = ['admin', 'user', 'viewer']

  async function load() { if (authOn) users = await api.get('/api/users') }
  function open(u) {
    error = ''
    edit = u ? { ...u, password: '' } : { name: '', email: '', role: 'user', active: true, password: '' }
  }
  async function save(e) {
    e.preventDefault()
    error = ''
    const body = { name: edit.name, email: edit.email, role: edit.role, active: edit.active }
    if (edit.password) body.password = edit.password
    try {
      if (edit.id) await api.put(`/api/users/${edit.id}`, body)
      else await api.post('/api/users', body)
      edit = null
      toast(t('common.saved'))
      load()
    } catch (err) { error = errorText(err) }
  }
  async function remove(u) {
    if (!confirm(t('users.confirm_delete', { name: u.name || u.email }))) return
    try { await api.del(`/api/users/${u.id}`); toast(t('common.deleted')); load() } catch (err) { toast(errorText(err), 'error') }
  }
  const when = (iso) => (iso ? new Date(iso).toLocaleString(locale()) : '—')
  onMount(load)
</script>

{#if !authOn}
  <section class="card card-body stack">
    <h2>{t('users.title')}</h2>
    <div class="alert info">{t('users.desktop')}</div>
  </section>
{:else}
  <section class="card card-body stack">
    <div class="row wrap">
      <div class="grow"><h2>{t('users.title')}</h2><p class="muted small">{t('users.intro')}</p></div>
      <button class="btn primary" onclick={() => open(null)}><Icon name="plus" size={16} />{t('users.add')}</button>
    </div>
    <ul class="roles small muted">
      {#each ROLES as r}<li><strong>{t(`users.role_${r}`)}</strong> — {t(`users.role_${r}_hint`)}</li>{/each}
    </ul>
  </section>
  <section class="card">
    <div class="table-wrap">
      <table class="table">
        <thead><tr><th>{t('users.name')}</th><th>{t('users.email')}</th><th>{t('users.role')}</th><th>{t('users.last_login')}</th><th></th></tr></thead>
        <tbody>
          {#each users as u (u.id)}
            <tr>
              <td><strong>{u.name}</strong>{#if u.id === app.auth?.user?.id} <span class="badge primary">{t('users.you')}</span>{/if}</td>
              <td>{u.email}</td>
              <td><span class="badge {u.active ? (u.role === 'admin' ? 'primary' : 'success') : ''}">{u.active ? t(`users.role_${u.role}`) : t('users.inactive')}</span></td>
              <td class="small muted">{when(u.last_login_at)}</td>
              <td class="num">
                <button class="btn sm ghost" onclick={() => open(u)} aria-label={t('common.edit')}><Icon name="edit" size={15} /></button>
                {#if u.id !== app.auth?.user?.id}
                  <button class="btn sm ghost danger" onclick={() => remove(u)} aria-label={t('common.delete')}><Icon name="trash" size={15} /></button>
                {/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  </section>
{/if}

{#if edit}
  <Modal title={edit.id ? t('users.edit') : t('users.add')} onclose={() => (edit = null)} width="560px">
    <form class="stack" id="user-form" onsubmit={save}>
      {#if error}<div class="alert danger">{error}</div>{/if}
      <div class="grid-2">
        <label class="field"><span>{t('users.name')}</span><input class="input" bind:value={edit.name} required /></label>
        <label class="field"><span>{t('users.email')}</span><input class="input" type="email" bind:value={edit.email} required /></label>
        <label class="field"><span>{t('users.role')}</span>
          <select class="input" bind:value={edit.role}>{#each ROLES as r}<option value={r}>{t(`users.role_${r}`)}</option>{/each}</select></label>
        <label class="field"><span>{edit.id ? t('users.new_password') : t('users.password')}</span>
          <input class="input" type="password" minlength="8" autocomplete="new-password" bind:value={edit.password} required={!edit.id} />
          <small class="hint">{edit.id ? t('users.password_keep') : t('users.password_hint')}</small></label>
      </div>
      <label class="check"><input type="checkbox" bind:checked={edit.active} />{t('users.active')}</label>
    </form>
    {#snippet footer()}
      <button class="btn" onclick={() => (edit = null)}>{t('common.cancel')}</button>
      <button class="btn primary" type="submit" form="user-form">{t('common.save')}</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .roles { margin: 0; padding-inline-start: 18px; display: grid; gap: 3px; }
</style>
