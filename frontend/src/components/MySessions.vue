<script setup lang="ts">
// „Mein Konto“ → Meine Anmeldungen: aktive Sitzungen (Gerät, IP, seit wann, zuletzt aktiv), einzeln oder alle anderen beenden.
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, type SessionInfo } from '../lib/api'
import { logout, toast } from '../lib/store'
import { t as tr, locale } from '../lib/i18n'

const router = useRouter()
const items = ref<SessionInfo[]>([])
const busy = ref(false)

async function load() { try { items.value = (await api.mySessions()).sessions } catch (e) { toast((e as Error).message, 'error') } }
onMounted(load)

const when = (s: string) => new Date(s.replace(' ', 'T') + 'Z').toLocaleString(locale())
async function end(s: SessionInfo) {
  if (s.current) {
    if (!confirm(tr('Diese Anmeldung beenden? Du wirst abgemeldet.'))) return
    try { await api.endSession(s.id); logout(); router.push('/login') } catch (e) { toast((e as Error).message, 'error') }
    return
  }
  busy.value = true
  try { items.value = (await api.endSession(s.id)).sessions; toast(tr('Anmeldung beendet')) } catch (e) { toast((e as Error).message, 'error') } finally { busy.value = false }
}
async function others() {
  if (!confirm(tr('Alle anderen Anmeldungen beenden? Diese hier bleibt bestehen.'))) return
  busy.value = true
  try { const r = await api.logoutOtherSessions(); items.value = r.sessions; toast(tr('{1} andere Anmeldung(en) beendet', { 1: r.ended })) } catch (e) { toast((e as Error).message, 'error') } finally { busy.value = false }
}
</script>

<template>
  <section class="ses">
    <div class="head"><b>{{ $t('Meine Anmeldungen') }}</b>
      <button :disabled="busy || items.filter(s => !s.current).length === 0" @click="others">{{ $t('Alle anderen abmelden') }}</button></div>
    <table class="tbl">
      <thead><tr><th>{{ $t('Gerät') }}</th><th>IP</th><th>{{ $t('Angemeldet seit') }}</th><th>{{ $t('Zuletzt aktiv') }}</th><th /></tr></thead>
      <tbody>
        <tr v-for="s in items" :key="s.id" :class="{ cur: s.current }">
          <td>{{ s.device }} <span v-if="s.current" class="tag">{{ $t('diese Sitzung') }}</span></td>
          <td><code>{{ s.ip || '–' }}</code></td><td>{{ when(s.created_at) }}</td><td>{{ when(s.last_seen) }}</td>
          <td class="act"><button :disabled="busy" @click="end(s)">{{ s.current ? $t('Abmelden') : $t('Beenden') }}</button></td>
        </tr>
        <tr v-if="!items.length"><td colspan="5" class="dim">{{ $t('Keine Sitzungsdaten – bitte einmal neu anmelden.') }}</td></tr>
      </tbody>
    </table>
  </section>
</template>

<style scoped>
.ses { margin: 12px 0; } .head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 6px; }
.tbl { border-collapse: collapse; width: 100%; font-size: 13px; } .tbl th, .tbl td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--border); } .act { text-align: right !important; white-space: nowrap; }
tr.cur td { background: color-mix(in srgb, var(--accent) 8%, transparent); } .tag { font-size: 10px; padding: 1px 6px; border-radius: 4px; background: var(--accent-emph); color: #fff; margin-left: 4px; } .dim { color: var(--fg-dim); }
</style>
