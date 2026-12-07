<template>
  <section class="page pw-page" data-testid="proxy-workflow-page">
    <header class="page-head">
      <div>
        <h2>补偿代办授权核验</h2>
        <p class="page-desc">
          县级人员从场户登记签发/收回场户代办凭据（限定场户编号与经办事项）；
          补偿经办按授权范围签出补偿经办授权回执，补偿档案凭回执办理受理续办。
          负责人交接中的在途申请并案保留，同一补偿事项仅一个有效受理，同名场户按编号严格区分。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="pw-seed-scenario" type="button" @click="seedScenario">
          载入同名两场演练数据
        </button>
        <button class="btn primary" data-testid="pw-refresh" type="button" @click="reloadAll">刷新数据</button>
      </div>
    </header>

    <p v-if="message" class="pw-message" :class="{ ok: messageOk, err: !messageOk }" data-testid="pw-message">
      {{ message }}
    </p>

    <div class="pw-grid">
      <!-- 签发凭据 -->
      <article class="pw-card" data-testid="pw-cred-card">
        <h3>① 签发场户代办凭据（县级）</h3>
        <form class="pw-form" data-testid="pw-cred-form" @submit.prevent="submitCredential">
          <label><span>凭据编号（留空自动）</span><input v-model="credForm.凭据编号" data-testid="pw-cred-no" placeholder="CJ-..." /></label>
          <label><span>场户编号 *</span><input v-model="credForm.场户编号" data-testid="pw-cred-farm" placeholder="FARM-xxxx" required /></label>
          <label><span>场户名称</span><input v-model="credForm.场户名称" data-testid="pw-cred-farm-name" /></label>
          <label><span>代办人 *</span><input v-model="credForm.代办人" data-testid="pw-cred-agent" placeholder="甲 / 乙" required /></label>
          <label><span>经办事项 *</span><input v-model="credForm.经办事项" data-testid="pw-cred-matter" required /></label>
          <label><span>事项编号</span><input v-model="credForm.事项编号" data-testid="pw-cred-matter-code" /></label>
          <label class="pw-full"><span>授权范围</span><textarea v-model="credForm.授权范围" data-testid="pw-cred-scope" rows="2" /></label>
          <label><span>签发人</span><input v-model="credForm.签发人" data-testid="pw-cred-issuer" /></label>
          <button class="btn primary pw-full" data-testid="pw-cred-submit" type="submit" :disabled="busy">签发凭据</button>
        </form>
      </article>

      <!-- 签出回执 -->
      <article class="pw-card" data-testid="pw-receipt-card">
        <h3>② 签出补偿经办授权回执</h3>
        <form class="pw-form" data-testid="pw-receipt-form" @submit.prevent="submitReceipt">
          <label><span>凭据编号 *</span><input v-model="receiptForm.凭据编号" data-testid="pw-receipt-cred" required /></label>
          <label><span>回执编号（留空自动）</span><input v-model="receiptForm.回执编号" data-testid="pw-receipt-no" /></label>
          <label><span>事项编号</span><input v-model="receiptForm.事项编号" data-testid="pw-receipt-matter-code" /></label>
          <label class="pw-full"><span>补偿事项</span><input v-model="receiptForm.补偿事项" data-testid="pw-receipt-matter" /></label>
          <label><span>签出人</span><input v-model="receiptForm.签出人" data-testid="pw-receipt-signer" /></label>
          <button class="btn primary pw-full" data-testid="pw-receipt-submit" type="submit" :disabled="busy">按授权范围签出回执</button>
        </form>
      </article>

      <!-- 提交申请 -->
      <article class="pw-card pw-span-2" data-testid="pw-app-card">
        <h3>③ 代办申请资料提交与送审</h3>
        <form class="pw-form pw-form-grid" data-testid="pw-app-form" @submit.prevent="submitApplication">
          <label><span>申请编号（留空自动）</span><input v-model="appForm.申请编号" data-testid="pw-app-no" /></label>
          <label><span>场户编号 *</span><input v-model="appForm.场户编号" data-testid="pw-app-farm" required /></label>
          <label><span>场户名称</span><input v-model="appForm.场户名称" data-testid="pw-app-farm-name" /></label>
          <label><span>代办人 *</span><input v-model="appForm.代办人" data-testid="pw-app-agent" required /></label>
          <label><span>事项编号</span><input v-model="appForm.事项编号" data-testid="pw-app-matter-code" /></label>
          <label><span>补偿事项 *</span><input v-model="appForm.补偿事项" data-testid="pw-app-matter" required /></label>
          <label><span>凭据编号</span><input v-model="appForm.凭据编号" data-testid="pw-app-cred" /></label>
          <label><span>回执编号</span><input v-model="appForm.回执编号" data-testid="pw-app-receipt" /></label>
          <label class="pw-full"><span>提交资料（分号分隔）</span><textarea v-model="appForm.提交资料" data-testid="pw-app-materials" rows="2" /></label>
          <button class="btn primary pw-full" data-testid="pw-app-submit" type="submit" :disabled="busy">提交申请资料</button>
        </form>
      </article>

      <!-- 切换受理 -->
      <article class="pw-card" data-testid="pw-switch-card">
        <h3>④ 切换到授权关联的受理记录</h3>
        <form class="pw-form" data-testid="pw-switch-form" @submit.prevent="submitSwitch">
          <label><span>授权锚点类型</span>
            <select v-model="switchType" data-testid="pw-switch-type">
              <option value="receipt">补偿经办授权回执编号</option>
              <option value="credential">场户代办凭据编号</option>
              <option value="application">代办申请编号 / ID</option>
              <option value="acceptance">受理记录编号 / ID</option>
            </select>
          </label>
          <label><span>锚点编号 *</span><input v-model="switchRef" data-testid="pw-switch-ref" required /></label>
          <label><span>受理人</span><input v-model="switchOperator" data-testid="pw-switch-operator" placeholder="钱受理" /></label>
          <button class="btn primary pw-full" data-testid="pw-switch-submit" type="submit" :disabled="busy">切换并唯一化受理</button>
        </form>
        <pre v-if="switchResult" class="pw-json" data-testid="pw-switch-result">{{ JSON.stringify(switchResult, null, 2) }}</pre>
      </article>

      <!-- 同名核验 -->
      <article class="pw-card" data-testid="pw-same-card">
        <h3>⑤ 同名场户对照核验</h3>
        <form class="pw-form" data-testid="pw-same-form" @submit.prevent="submitSameName">
          <label><span>场户名称 *</span><input v-model="sameForm.场户名称" data-testid="pw-sn-name" required /></label>
          <label><span>待核验场户编号</span><input v-model="sameForm.场户编号" data-testid="pw-sn-farm" /></label>
          <label><span>凭据编号</span><input v-model="sameForm.凭据编号" data-testid="pw-sn-cred" /></label>
          <button class="btn primary pw-full" data-testid="pw-sn-submit" type="submit" :disabled="busy">核验同名场户授权</button>
        </form>
        <pre v-if="sameNameResult" class="pw-json" data-testid="pw-same-result">{{ JSON.stringify(sameNameResult, null, 2) }}</pre>
      </article>
    </div>

    <!-- 凭据列表 -->
    <h3 class="pw-section-title">场户代办凭据（{{ creds.length }}）</h3>
    <div class="table-scroll">
      <table class="data-table" data-testid="pw-cred-table">
        <thead><tr><th>凭据编号</th><th>场户编号</th><th>场户名称</th><th>代办人</th><th>经办事项</th><th>签发人</th><th>状态</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="row in creds" :key="String(row.id)" :data-testid="`pw-cred-row-${row.id}`">
            <td>{{ row['凭据编号'] }}</td><td>{{ row['场户编号'] }}</td><td>{{ row['场户名称'] }}</td>
            <td>{{ row['代办人'] }}</td><td>{{ row['经办事项'] }}</td><td>{{ row['签发人'] }}</td>
            <td>{{ row.status }}</td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`pw-cred-revoke-${row.id}`"
                      :disabled="row.status !== '有效'" @click="revokeCred(row)">撤回/收回</button>
            </td>
          </tr>
          <tr v-if="!creds.length"><td colspan="8" class="empty-state">暂无凭据，可先在上方签发或载入演练数据</td></tr>
        </tbody>
      </table>
    </div>

    <!-- 回执列表 -->
    <h3 class="pw-section-title">补偿经办授权回执（{{ receipts.length }}）</h3>
    <div class="table-scroll">
      <table class="data-table" data-testid="pw-receipt-table">
        <thead><tr><th>回执编号</th><th>凭据编号</th><th>场户编号</th><th>代办人(原)</th><th>经办事项</th><th>办理范围</th><th>签出人</th><th>状态</th></tr></thead>
        <tbody>
          <tr v-for="row in receipts" :key="String(row.id)" :data-testid="`pw-receipt-row-${row.id}`">
            <td>{{ row['回执编号'] }}</td><td>{{ row['凭据编号'] }}</td><td>{{ row['场户编号'] }}</td>
            <td>{{ row['原代办人'] || row['代办人'] }}</td><td>{{ row['经办事项'] }}</td>
            <td class="pw-scope-cell">{{ row['办理范围'] }}</td><td>{{ row['签出人'] }}</td><td>{{ row.status }}</td>
          </tr>
          <tr v-if="!receipts.length"><td colspan="8" class="empty-state">暂无授权回执</td></tr>
        </tbody>
      </table>
    </div>

    <!-- 申请列表 -->
    <h3 class="pw-section-title">补偿代办申请（{{ apps.length }}）</h3>
    <div class="table-scroll">
      <table class="data-table" data-testid="pw-app-table">
        <thead><tr><th>申请编号</th><th>事项</th><th>场户编号</th><th>代办人</th><th>凭据编号</th><th>回执编号</th><th>受理席</th><th>状态</th><th>送审响应</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="row in apps" :key="String(row.id)" :data-testid="`pw-app-row-${row.id}`" :data-status="String(row.status)">
            <td>{{ row['申请编号'] }}</td><td>{{ row['补偿事项'] || row['经办事项'] }}</td><td>{{ row['场户编号'] }}</td>
            <td>{{ row['代办人'] }}</td><td>{{ row['凭据编号'] }}</td><td>{{ row['回执编号'] || '—' }}</td>
            <td>{{ row['受理席'] }}</td><td>{{ row.status }}</td><td>{{ row['送审响应状态'] || '—' }}</td>
            <td class="row-actions pw-row-actions">
              <button class="link" type="button" :data-testid="`pw-app-review-${row.id}`" @click="appAction(row, '送审')">送审</button>
              <button class="link" type="button" :data-testid="`pw-app-accept-${row.id}`" @click="appAction(row, '受理')">受理</button>
              <button class="link" type="button" :data-testid="`pw-app-continue-${row.id}`" @click="appAction(row, '继续办理')">继续办理</button>
              <button class="link" type="button" :data-testid="`pw-app-route-${row.id}`" @click="appAction(row, '送回受理席')">送回受理席</button>
            </td>
          </tr>
          <tr v-if="!apps.length"><td colspan="10" class="empty-state">暂无代办申请</td></tr>
        </tbody>
      </table>
    </div>

    <!-- 受理记录列表 -->
    <h3 class="pw-section-title">补偿受理记录（{{ accs.length }}）</h3>
    <div class="table-scroll">
      <table class="data-table" data-testid="pw-acceptance-table">
        <thead><tr><th>受理编号</th><th>事项</th><th>场户编号</th><th>原代办人</th><th>当前代办人</th><th>回执编号</th><th>受理席</th><th>状态</th><th>有效</th></tr></thead>
        <tbody>
          <tr v-for="row in accs" :key="String(row.id)" :data-testid="`pw-acc-row-${row.id}`">
            <td>{{ row['受理编号'] }}</td><td>{{ row['补偿事项'] || row['经办事项'] }}</td><td>{{ row['场户编号'] }}</td>
            <td>{{ row['原代办人'] }}</td><td>{{ row['当前代办人'] }}</td><td>{{ row['回执编号'] }}</td>
            <td>{{ row['受理席'] }}</td><td>{{ row.status }}</td><td>{{ row['有效受理'] === false ? '否（已撤销/重复）' : '是' }}</td>
          </tr>
          <tr v-if="!accs.length"><td colspan="9" class="empty-state">暂无受理记录</td></tr>
        </tbody>
      </table>
    </div>

    <footer class="page-foot">
      <span>代办授权核验控制台 · 接口前缀 /api</span>
      <span v-if="!messageOk && message" class="error-text">{{ message }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { request } from '@/api/client'
import { listEntries, runAction } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const message = ref('')
const messageOk = ref(true)
const busy = ref(false)
const creds = ref<EntryRow[]>([])
const receipts = ref<EntryRow[]>([])
const apps = ref<EntryRow[]>([])
const accs = ref<EntryRow[]>([])
const switchResult = ref<unknown>(null)
const sameNameResult = ref<unknown>(null)

const credForm = ref<Record<string, string>>({
  凭据编号: '', 场户编号: '', 场户名称: '', 代办人: '', 经办事项: '',
  事项编号: '', 授权范围: '', 签发人: 'A县县级经办员',
})
const receiptForm = ref<Record<string, string>>({
  回执编号: '', 凭据编号: '', 事项编号: '', 补偿事项: '', 签出人: '县补偿经办-钱受理',
})
const appForm = ref<Record<string, string>>({
  申请编号: '', 场户编号: '', 场户名称: '', 代办人: '', 事项编号: '',
  补偿事项: '', 凭据编号: '', 回执编号: '', 提交资料: '',
})
const switchType = ref<'receipt' | 'credential' | 'application' | 'acceptance'>('receipt')
const switchRef = ref('')
const switchOperator = ref('钱受理')
const sameForm = ref<Record<string, string>>({ 场户名称: '', 场户编号: '', 凭据编号: '' })

function flash(ok: boolean, text: string) {
  messageOk.value = ok
  message.value = text
}

async function apiPost(path: string, body: Record<string, unknown>): Promise<any> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return await response.json()
}

async function reloadAll() {
  const [credPage, receiptPage, appPage, accPage] = await Promise.all([
    listEntries('proxy_credential'),
    listEntries('compensation_auth_receipt'),
    listEntries('compensation_application'),
    listEntries('compensation_acceptance'),
  ])
  creds.value = credPage.items
  receipts.value = receiptPage.items
  apps.value = appPage.items
  accs.value = accPage.items
}

async function guard(task: () => Promise<unknown>, successText?: string) {
  busy.value = true
  try {
    const result = await task() as { ok?: boolean; message?: string } | undefined
    if (result && result.ok === false) {
      flash(false, result.message || '操作被业务规则拒绝')
    } else {
      flash(true, successText || result?.message || '操作成功')
      await reloadAll()
    }
  } catch (error) {
    flash(false, error instanceof Error ? error.message : '请求失败')
  } finally {
    busy.value = false
  }
}

function clean(form: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(form).filter(([, value]) => String(value || '').trim() !== ''))
}

function seedScenario() {
  void guard(() => apiPost('/api/proxy-workflow/seed-scenario', {}), '同名两场演练数据已就绪（FARM-TM-001 / FARM-TM-002）')
}

function submitCredential() {
  void guard(() => apiPost('/api/proxy-credentials', clean(credForm.value)))
}

function submitReceipt() {
  void guard(() => apiPost('/api/compensation-auth-receipts', clean(receiptForm.value)))
}

function submitApplication() {
  const values = clean(appForm.value)
  if (values['提交资料']) {
    values['提交资料'] = values['提交资料']
  }
  void guard(() => apiPost('/api/compensation-applications', values))
}

function revokeCred(row: EntryRow) {
  void guard(async () => {
    const result = await runAction('proxy_credential', Number(row.id), '撤回凭据', {
      撤回原因: '控制台撤回：负责人交接或核验需要',
    })
    return result
  })
}

function appAction(row: EntryRow, action: string) {
  const values: Record<string, string> = action === '送回受理席'
    ? { 受理席: String(row['所在区域'] ? `${row['所在区域']}县级补偿受理席` : '县级补偿受理席') }
    : {}
  void guard(() => runAction('compensation_application', Number(row.id), action, values))
}

function submitSwitch() {
  const keyMap = {
    receipt: '回执编号',
    credential: '凭据编号',
    application: '申请编号',
    acceptance: '受理编号',
  } as const
  const body: Record<string, unknown> = { [keyMap[switchType.value]]: switchRef.value }
  if (switchOperator.value) body['受理人'] = switchOperator.value
  busy.value = true
  apiPost('/api/compensation-workflow/switch', body)
    .then((result) => {
      switchResult.value = result
      flash(result.ok !== false, result.message || '切换完成')
      return reloadAll()
    })
    .catch((error) => flash(false, error instanceof Error ? error.message : '切换失败'))
    .finally(() => { busy.value = false })
}

function submitSameName() {
  busy.value = true
  apiPost('/api/proxy-workflow/same-name-check', clean(sameForm.value))
    .then((result) => {
      sameNameResult.value = result
      flash(result.ok !== false, result.message || '核验完成')
    })
    .catch((error) => flash(false, error instanceof Error ? error.message : '核验失败'))
    .finally(() => { busy.value = false })
}

onMounted(() => {
  void reloadAll().catch((error) => flash(false, error instanceof Error ? error.message : '数据加载失败'))
})
</script>

<style scoped>
.pw-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin: 12px 0 18px;
}
.pw-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
}
.pw-span-2 { grid-column: span 2; }
.pw-card h3 { margin: 0 0 10px; font-size: 15px; }
.pw-form { display: flex; flex-wrap: wrap; gap: 10px; }
.pw-form label { flex: 1 1 200px; display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.pw-form-grid label { flex: 1 1 160px; }
.pw-form input, .pw-form textarea, .pw-form select {
  border: 1px solid var(--border); border-radius: 6px; padding: 7px 9px; font-size: 13px; color: #1f2937;
}
.pw-full { flex-basis: 100% !important; }
.pw-message { padding: 8px 12px; border-radius: 6px; font-size: 13px; margin: 8px 0; }
.pw-message.ok { background: #ecfdf5; color: #047857; border: 1px solid #a7f3d0; }
.pw-message.err { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
.pw-section-title { margin: 18px 0 8px; font-size: 15px; }
.pw-json {
  margin-top: 10px; background: #0f172a; color: #e2e8f0; border-radius: 8px;
  padding: 10px; font-size: 11px; max-height: 260px; overflow: auto; white-space: pre-wrap; word-break: break-all;
}
.pw-scope-cell { max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pw-row-actions { white-space: nowrap; }
.pw-row-actions .link { margin-right: 8px; }
@media (max-width: 900px) { .pw-grid { grid-template-columns: 1fr; } .pw-span-2 { grid-column: span 1; } }
</style>
