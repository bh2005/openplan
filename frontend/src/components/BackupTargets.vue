<script setup lang="ts">
// Verwaltung → Backup → Externe Sicherungsziele (Verzeichnis/NAS, S3, WebDAV): anlegen, testen, Sicherungen ansehen und auf den Server holen.
import { computed, onMounted, ref } from 'vue'
import { api, type BackupTarget } from '../lib/api'
import { toast } from '../lib/store'
import { t as tr, locale } from '../lib/i18n'

const emit = defineEmits<{ (e: 'fetched'): void }>()
const items = ref<BackupTarget[]>([])
const types = ref<Record<string, string>>({})
const busy = ref('')
const form = ref<Record<string, any> | null>(null)
const remote = ref<{ t: BackupTarget; items: { name: string; size: number; modified: number; encrypted: boolean }[]; loading: boolean; error: string } | null>(null)

async function load() { try { const r = await api.backupTargets(); items.value = r.items; types.value = r.types } catch (e) { toast((e as Error).message, 'error') } }
onMounted(load)
defineExpose({ load })

const httpsUrl = computed(() => !!form.value && form.value.type !== 'path' && /^https/i.test(form.value.type === 's3' ? form.value.endpoint || 'https' : form.value.url || ''))
const size = (n: number) => (n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB')
const time = (s: number | null) => (s ? new Date(s * 1000).toLocaleString(locale()) : '')
const where = (t: BackupTarget) => (t.type === 'path' ? t.path : t.type === 's3' ? `${t.endpoint || 'Amazon S3'} · ${t.bucket}${t.prefix ? '/' + t.prefix : ''}` : `${t.url}${t.prefix ? '/' + t.prefix : ''}`)

function openForm(t?: BackupTarget) {
  form.value = t ? { ...t, secret_key: '', password: '', passphrase: '', error: '' }
    : { type: 'path', name: '', enabled: true, keep: 14, encrypt: false, passphrase: '', verify_tls: true, ca_pem: '', path: '', endpoint: '', region: 'us-east-1', bucket: '', prefix: '',
        access_key: '', secret_key: '', path_style: true, url: '', user: '', password: '', error: '' }
}
async function save() {
  if (!form.value) return
  const { id, error, type_label, last_at, last_ok, last_msg, last_name, secret_key_set, password_set, passphrase_set, ...body } = form.value
  busy.value = 'save'; form.value.error = ''
  try { id ? await api.updateBackupTarget(id, body) : await api.createBackupTarget(body); form.value = null; toast(tr('Gespeichert')); await load() }
  catch (e) { form.value!.error = (e as Error).message } finally { busy.value = '' }
}
async function test(t: BackupTarget) {
  busy.value = 'test' + t.id
  try { const r = await api.testBackupTarget(t.id); toast(`${t.name}: ${r.message}`) } catch (e) { toast(`${t.name}: ${(e as Error).message}`, 'error') } finally { busy.value = '' }
}
async function remove(t: BackupTarget) {
  if (!confirm(tr('Sicherungsziel „{1}“ entfernen? Bereits abgelegte Sicherungen auf dem Ziel bleiben dort erhalten.', { 1: t.name }))) return
  try { await api.deleteBackupTarget(t.id); await load() } catch (e) { toast((e as Error).message, 'error') }
}
async function openItems(t: BackupTarget) {
  remote.value = { t, items: [], loading: true, error: '' }
  try { remote.value.items = await api.backupTargetItems(t.id) } catch (e) { remote.value.error = (e as Error).message } finally { remote.value.loading = false }
}
async function fetchOne(name: string) {
  const t = remote.value!.t
  busy.value = 'fetch'
  try { const r = await api.fetchBackupTarget(t.id, name); toast(tr('Auf den Server geholt: {1}', { 1: r.name })); emit('fetched') } catch (e) { remote.value!.error = (e as Error).message } finally { busy.value = '' }
}
</script>

<template>
  <fieldset class="bt">
    <legend>{{ $t('Externe Sicherungsziele') }}</legend>
    <p class="dim">{{ $t('Nach jeder Sicherung (automatisch und manuell) werden die aktiven Ziele bedient. Ein Fehler an einem Ziel stört die Sicherung nicht, er steht im Status. Möglich sind Verzeichnis (NAS/NFS/SMB, eingehängt), S3 und WebDAV; je Ziel bleiben die neuesten n Sicherungen erhalten. Die Wiederherstellung bleibt offline: „Auf den Server holen“ legt die (entschlüsselte) Sicherung in den Sicherungsordner.') }}</p>
    <div><button class="primary" @click="openForm()">+ {{ $t('Ziel hinzufügen') }}</button></div>
    <p v-if="!items.length" class="dim">{{ $t('Noch kein externes Ziel eingerichtet.') }}</p>
    <table v-else class="tbl">
      <thead><tr><th>{{ $t('Ziel') }}</th><th>{{ $t('Typ') }}</th><th>{{ $t('Ablage') }}</th><th>{{ $t('Behalten') }}</th><th>{{ $t('Letzte Übertragung') }}</th><th /></tr></thead>
      <tbody>
        <tr v-for="t in items" :key="t.id" :class="{ off: !t.enabled }">
          <td><b>{{ t.name }}</b> <span v-if="!t.enabled" class="tag">{{ $t('aus') }}</span> <span v-if="t.encrypt" class="tag enc" title="AES-256-GCM">{{ $t('verschlüsselt') }}</span></td>
          <td>{{ t.type_label }}</td>
          <td><code>{{ where(t) }}</code></td>
          <td>{{ t.keep }}</td>
          <td>
            <span v-if="t.last_ok === null" class="dim">{{ $t('noch nie') }}</span>
            <template v-else>
              <span :class="t.last_ok ? 'ok' : 'bad'">{{ t.last_ok ? '✓' : '✗' }} {{ time(t.last_at) }}</span>
              <div v-if="!t.last_ok" class="bad">{{ t.last_msg }}</div><div v-else class="dim"><code>{{ t.last_name }}</code></div>
            </template>
          </td>
          <td class="act">
            <button :disabled="!!busy" @click="test(t)">{{ busy === 'test' + t.id ? $t('Teste …') : $t('Testen') }}</button>
            <button @click="openItems(t)">{{ $t('Sicherungen') }}</button>
            <button @click="openForm(t)">{{ $t('Bearbeiten') }}</button>
            <button class="danger" :disabled="!!busy" @click="remove(t)">×</button>
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="form" class="panel">
      <b>{{ form.id ? $t('Sicherungsziel bearbeiten') : $t('Sicherungsziel hinzufügen') }}</b>
      <div class="grid">
        <label>{{ $t('Typ') }}<select v-model="form.type" :disabled="!!form.id"><option v-for="(l, k) in types" :key="k" :value="k">{{ l }}</option></select></label>
        <label>{{ $t('Name') }}<input v-model="form.name" maxlength="80" placeholder="NAS Rechenzentrum" /></label>
        <template v-if="form.type === 'path'">
          <label class="wide">{{ $t('Verzeichnis im Container') }}<input v-model="form.path" placeholder="/backup-extern" />
            <small class="dim">{{ $t('NAS-Freigaben (NFS/SMB) werden auf dem Docker-Host als Volume eingehängt und hier als Pfad angegeben.') }}</small></label>
        </template>
        <template v-else-if="form.type === 's3'">
          <label class="wide">{{ $t('Endpunkt') }}<input v-model="form.endpoint" :placeholder="$t('leer = Amazon S3, sonst z. B. https://minio.example.test:9000')" /></label>
          <label>Bucket<input v-model="form.bucket" /></label>
          <label>{{ $t('Region') }}<input v-model="form.region" placeholder="us-east-1" /></label>
          <label class="wide">{{ $t('Ordner im Bucket (optional)') }}<input v-model="form.prefix" placeholder="openplan/prod" /></label>
          <label>{{ $t('Zugangsschlüssel') }}<input v-model="form.access_key" autocomplete="off" /></label>
          <label>Secret<input v-model="form.secret_key" type="password" autocomplete="new-password" :placeholder="form.secret_key_set ? $t('(gesetzt – leer = unverändert)') : ''" /></label>
          <label v-if="form.endpoint" class="chk wide"><input v-model="form.path_style" type="checkbox" /> {{ $t('Pfad-Stil (host/bucket, bei MinIO und den meisten Eigenbauten nötig)') }}</label>
        </template>
        <template v-else>
          <label class="wide">{{ $t('WebDAV-Adresse') }}<input v-model="form.url" placeholder="https://cloud.example.test/remote.php/dav/files/benutzer" /></label>
          <label>{{ $t('Benutzer') }}<input v-model="form.user" autocomplete="off" /></label>
          <label>{{ $t('Passwort') }}<input v-model="form.password" type="password" autocomplete="new-password" :placeholder="form.password_set ? $t('(gesetzt – leer = unverändert)') : ''" /></label>
          <label class="wide">{{ $t('Ordner (optional)') }}<input v-model="form.prefix" placeholder="Sicherungen/openplan" /></label>
        </template>
        <template v-if="httpsUrl">
          <label class="chk wide"><input v-model="form.verify_tls" type="checkbox" /> {{ $t('Zertifikat prüfen') }}</label>
          <label class="wide">{{ $t('CA-Zertifikat (PEM, optional)') }}<textarea v-model="form.ca_pem" rows="3" placeholder="-----BEGIN CERTIFICATE-----" /></label>
        </template>
        <label>{{ $t('Neueste behalten') }}<input v-model.number="form.keep" type="number" min="1" max="365" /></label>
        <label class="chk"><input v-model="form.enabled" type="checkbox" /> {{ $t('Ziel aktiv') }}</label>
        <label class="chk wide"><input v-model="form.encrypt" type="checkbox" /> {{ $t('Vor der Übertragung verschlüsseln (AES-256-GCM)') }}</label>
        <label v-if="form.encrypt" class="wide">{{ $t('Passphrase') }}<input v-model="form.passphrase" type="password" autocomplete="new-password" :placeholder="form.passphrase_set ? $t('(gesetzt – leer = unverändert)') : ''" />
          <small class="warn">{{ $t('Ohne die Passphrase sind die Sicherungen auf dem Ziel nicht lesbar. Sie liegt in der OpenPlan-Datenbank (die ihrerseits in der Sicherung steckt) – bewahren Sie sie zusätzlich getrennt auf, sonst ist eine Wiederherstellung auf einem neuen Server nicht möglich.') }}</small></label>
        <p v-else class="dim wide">{{ $t('Die Sicherung enthält Passwort-Hashes, Zugangsdaten und Dokumente. Ohne Verschlüsselung muss das Ziel entsprechend geschützt sein.') }}</p>
      </div>
      <p v-if="form.error" class="bad">{{ form.error }}</p>
      <div class="actions"><button class="primary" :disabled="busy === 'save' || !form.name?.trim()" @click="save">{{ $t('Speichern') }}</button> <button @click="form = null">{{ $t('Abbrechen') }}</button></div>
    </div>

    <div v-if="remote" class="panel">
      <b>{{ $t('Sicherungen auf {1}', { 1: remote.t.name }) }}</b> <button @click="remote = null">×</button>
      <p v-if="remote.error" class="bad">{{ remote.error }}</p>
      <p v-else-if="remote.loading" class="dim">{{ $t('Lade …') }}</p>
      <p v-else-if="!remote.items.length" class="dim">{{ $t('Auf diesem Ziel liegt noch keine Sicherung.') }}</p>
      <table v-else class="tbl">
        <tbody>
          <tr v-for="i in remote.items" :key="i.name">
            <td><code>{{ i.name }}</code> <span v-if="i.encrypted" class="tag enc">{{ $t('verschlüsselt') }}</span></td>
            <td>{{ size(i.size) }}</td><td>{{ time(i.modified) }}</td>
            <td class="act"><button :disabled="!!busy" @click="fetchOne(i.name)">{{ $t('Auf den Server holen') }}</button></td>
          </tr>
        </tbody>
      </table>
    </div>
  </fieldset>
</template>

<style scoped>
.bt { border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px 12px; display: flex; flex-direction: column; gap: 10px; } legend { font-weight: 600; padding: 0 6px; }
.dim { color: var(--fg-dim); font-size: 12px; margin: 0; } .ok { color: var(--ok); } .bad { color: var(--bar-critical); font-size: 12px; } .warn { color: #b45309; font-size: 12px; }
.tbl { border-collapse: collapse; width: 100%; font-size: 13px; } .tbl th, .tbl td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--border); vertical-align: top; } .act { white-space: nowrap; text-align: right !important; }
tr.off td { opacity: .6; } .tag { font-size: 10px; padding: 1px 6px; border-radius: 4px; background: var(--bg-head); } .tag.enc { background: color-mix(in srgb, #6d28d9 18%, transparent); color: #6d28d9; }
.panel { border: 1px solid var(--border); border-left: 4px solid #4d7c0f; border-radius: 8px; padding: 10px 14px; display: flex; flex-direction: column; gap: 8px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; align-items: end; } .grid label { display: flex; flex-direction: column; gap: 3px; font-size: 13px; } .grid .wide { grid-column: 1 / -1; }
.grid .chk { flex-direction: row; align-items: center; gap: 6px; } input[type=checkbox] { width: auto; } .actions { display: flex; gap: 8px; }
</style>
