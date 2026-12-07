<script>
  // SPDX-License-Identifier: AGPL-3.0-or-later
  // Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
  // Logo de l'édition. Si l'édition le demande (edition.toml : logo_tagline = true), le slogan est écrit
  // sous le nom, dans la langue choisie, à la place laissée libre dans l'image.
  import { app } from '../lib/session.svelte.js'
  import { t, i18n } from '../lib/i18n.svelte.js'
  import { themes } from '../lib/theme.svelte.js'

  /** dark : 'sidebar' (suit la barre latérale), 'page' (suit le thème) */
  let { dark = 'page', class: cls = '', style = '' } = $props()
  const ed = $derived(app.edition)
  const isDark = $derived(dark === 'sidebar' ? themes.active?.sidebar_mode === 'dark' : themes.active?.mode === 'dark')
  const src = $derived(isDark && ed.assets.logo_dark ? ed.assets.logo_dark : ed.assets.logo)
  const tagline = $derived(ed.logo_tagline ? t('brand.tagline') : '')

  let box = $state()
  let inner = $state()

  // Taille du slogan : proportionnelle au logo, réduite si la traduction est plus longue que la place.
  function fit() {
    if (!box || !inner) return
    const width = box.clientWidth
    const room = width * 0.69
    let s = width * 0.034
    inner.parentElement.style.fontSize = `${s}px`
    const natural = inner.getBoundingClientRect().width
    if (natural > room) inner.parentElement.style.fontSize = `${s * room / natural}px`
  }

  $effect(() => {
    i18n.lang
    tagline
    if (!box) return
    const ro = new ResizeObserver(fit)
    ro.observe(box)
    fit()
    // les polices (et leurs parties cyrilliques ou arabes) se chargent après coup : on remesure
    const fonts = document.fonts
    fonts?.ready.then(fit)
    fonts?.addEventListener?.('loadingdone', fit)
    return () => { ro.disconnect(); fonts?.removeEventListener?.('loadingdone', fit) }
  })
</script>

<span class="logo-box {cls}" {style} bind:this={box}>
  <img {src} alt={ed.name} />
  {#if tagline}
    <span class="tagline" class:dark={isDark} lang={i18n.lang}><span bind:this={inner}>{tagline}</span></span>
  {/if}
</span>

<style>
  .logo-box { position: relative; display: block; }
  .logo-box img { display: block; width: 100%; height: auto; }
  .tagline {
    position: absolute; left: 29.3%; width: 69.6%; top: 81%;
    display: flex; justify-content: center; white-space: nowrap; overflow: visible;
    font-family: var(--font-head); font-weight: 500; letter-spacing: 0.28em; line-height: 1;
    color: #8c9196; text-transform: uppercase; direction: ltr; unicode-bidi: plaintext;
  }
  .tagline > span { display: inline-block; white-space: nowrap; }
  .tagline.dark { color: rgba(236, 240, 242, 0.62); }
  .tagline:is([lang='ar'], [lang='ug']) { letter-spacing: 0.04em; font-weight: 600; }
</style>
