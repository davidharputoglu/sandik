// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
//
// Outils pour les pages des modules (servis par l'application à l'adresse /sdk/module.js).
//
//   <link rel="stylesheet" href="/sdk/module.css">
//   <script src="/sdk/module.js"></script>
//   <script>
//     const t = sandik.i18n({ fr: { hello: 'Bonjour {name}' }, en: { hello: 'Hello {name}' } })
//     const items = await sandik.get(sandik.moduleApi('/items'))
//   </script>
//
// La page reprend automatiquement les styles, le thème (clair, sombre, noir, personnalisé),
// la langue et le sens d'écriture de l'application.
(function () {
  'use strict'
  const parentDoc = (() => { try { return window.parent !== window ? window.parent.document : null } catch { return null } })()
  const root = document.documentElement
  const moduleId = (location.pathname.match(/^\/modules\/([a-z0-9-]+)/) || [])[1] || ''

  function syncRoot () {
    if (!parentDoc) return
    const src = parentDoc.documentElement
    for (const name of ['lang', 'dir', 'data-mode', 'data-density', 'style']) {
      const v = src.getAttribute(name)
      if (v === null) root.removeAttribute(name); else root.setAttribute(name, v)
    }
  }

  function copyStyles () {
    if (!parentDoc) return
    for (const el of parentDoc.querySelectorAll('link[rel="stylesheet"], style')) {
      const clone = el.cloneNode(true)
      clone.setAttribute('data-from-app', '')
      document.head.insertBefore(clone, document.head.firstChild)
    }
  }

  syncRoot()
  copyStyles()
  if (parentDoc) {
    new MutationObserver(syncRoot).observe(parentDoc.documentElement, { attributes: true })
  }
  if (!root.getAttribute('lang')) root.setAttribute('lang', (navigator.language || 'fr').slice(0, 2))
  root.classList.add('sandik-module')

  class ApiError extends Error {
    constructor (status, detail) {
      const d = detail && typeof detail === 'object' && !Array.isArray(detail) ? detail : { message: typeof detail === 'string' ? detail : 'Erreur' }
      super(d.message || 'Erreur')
      Object.assign(this, { status, code: d.code || null, details: d.details || [], params: d.params || {} })
    }
  }

  async function request (method, url, body) {
    const res = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: body !== undefined ? { 'Content-Type': 'application/json' } : {},
      body: body !== undefined ? JSON.stringify(body) : undefined
    })
    if (res.status === 204) return null
    const data = await res.json().catch(() => null)
    if (!res.ok) throw new ApiError(res.status, data && data.detail)
    return data
  }

  const lang = () => (root.getAttribute('lang') || 'fr').slice(0, 3).replace(/-$/, '')
  const LOCALES = { fr: 'fr-FR', en: 'en-GB', tr: 'tr-TR', ar: 'ar', es: 'es-ES', pt: 'pt-PT', it: 'it-IT', az: 'az-Latn',
    uz: 'uz-Latn', kk: 'kk', ky: 'ky', tk: 'tk', tt: 'tt', ba: 'ba', ug: 'ug', cv: 'cv', sah: 'sah', crh: 'crh', gag: 'gag', kaa: 'kaa' }
  const locale = () => {
    const code = LOCALES[lang()] || lang()
    try { return Intl.NumberFormat.supportedLocalesOf([code]).length ? code : 'en-GB' } catch { return 'en-GB' }
  }

  function i18n (dict) {
    dict = dict || {}
    const find = (key) => {
      for (const d of [dict[lang()], dict.en, dict.fr]) {
        if (d && typeof d[key] === 'string') return d[key]
      }
      return null
    }
    const t = function t (key, params) {
      let text = find(key) ?? key
      if (params) for (const [k, v] of Object.entries(params)) text = text.split('{' + k + '}').join(String(v))
      return text
    }
    t.has = (key) => find(key) !== null
    return t
  }

  function app () { try { return window.parent && window.parent.sandikApp } catch { return null } }

  window.sandik = {
    module: moduleId,
    get lang () { return lang() },
    get locale () { return locale() },
    get dir () { return root.getAttribute('dir') || 'ltr' },
    ApiError,
    get: (url) => request('GET', url),
    post: (url, body) => request('POST', url, body ?? {}),
    put: (url, body) => request('PUT', url, body ?? {}),
    del: (url) => request('DELETE', url),
    moduleApi: (path = '') => `/api/modules/${moduleId}${path}`,
    i18n,
    money (value, currency = 'EUR') {
      const n = Number(value || 0)
      return new Intl.NumberFormat(locale(), { style: 'currency', currency }).format(n)
    },
    number (value, digits = 2) {
      return new Intl.NumberFormat(locale(), { minimumFractionDigits: 0, maximumFractionDigits: digits }).format(Number(value || 0))
    },
    date (value) {
      if (!value) return ''
      const d = new Date(String(value).length === 10 ? value + 'T12:00:00' : value)
      return new Intl.DateTimeFormat(locale()).format(d)
    },
    today () { return new Date().toISOString().slice(0, 10) },
    /** Unité dans la langue de l'utilisateur (« forfait » → « lump sum »…) ; unitCode fait l'inverse. */
    unit (code) {
      const a = app()
      return a && a.unitLabel ? a.unitLabel(code) : String(code ?? '')
    },
    unitCode (text) {
      const a = app()
      return a && a.unitCode ? a.unitCode(text) : String(text ?? '').trim()
    },
    // messages et navigation dans l'application
    toast (message, kind = 'success') {
      const a = app()
      if (a && a.toast) a.toast(message, kind); else console.log(message)
    },
    /** Message d'erreur traduit. t : dictionnaire de la page ; les erreurs du module (ModuleError avec
     *  une clé) y sont cherchées sous err_<clé>, les autres sont traduites par l'application. */
    errorText (err, t) {
      const key = err && err.params && err.params.key
      if (t && key && t.has && t.has('err_' + key)) return t('err_' + key, err.params)
      const a = app()
      return (a && a.errorText && a.errorText(err)) || (err && err.message) || String(err)
    },
    navigate (hash) {
      try { window.parent.location.hash = hash } catch { location.hash = hash }
    },
    openDocument (id) { this.navigate(`#/documents/${id}`) },
    escape (text) {
      return String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
    }
  }
})()
