<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th v-for="column in meta.extraColumns ?? []" :key="column" class="derived">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td v-for="column in meta.extraColumns ?? []" :key="column" class="derived">
            {{ row[column] ?? '—' }}
          </td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="startAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.key === 'population_census'"
              class="link"
              type="button"
              :data-testid="`credential-${row.id}`"
              @click="openCensusCredential(row)"
            >
              核对凭据
            </button>
            <button
              v-if="meta.key === 'annual_summary'"
              class="link"
              type="button"
              :data-testid="`sources-${row.id}`"
              @click="openAnnualSources(row)"
            >
              来源详情
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2 + (meta.extraColumns?.length ?? 0)" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showAction" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitAction">
        <h3>{{ actionTitle }}</h3>
        <p v-if="actionError" class="error-text" data-testid="action-error">{{ actionError }}</p>
        <label v-for="field in actionFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="actionValues[field]" :data-testid="`action-${field}`" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showAction = false">取消</button>
          <button class="btn primary" data-testid="submit-action" type="submit" :disabled="acting">
            {{ acting ? '办理中…' : '确认办理' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="credential" class="modal-backdrop" data-testid="credential-modal">
      <section class="modal">
        <h3>本轮普查确认凭据</h3>
        <dl class="dag-detail">
          <dt>普查记录</dt><dd>{{ credential.普查记录 }}</dd>
          <dt>轮次</dt><dd>{{ credential.轮次 }}</dd>
          <dt>当前状态</dt><dd>{{ credential.当前确认状态 ?? credential.状态 }}</dd>
          <dt>调查方法</dt><dd>{{ credential.本轮确认?.调查方法 ?? credential.执行记录?.调查方法 ?? '—' }}</dd>
          <dt>实际数量</dt><dd>{{ credential.本轮确认?.实际数量 ?? credential.执行记录?.目击数量 ?? '—' }}</dd>
          <dt>凭据编号</dt><dd>{{ credential.本轮确认?.凭据编号 ?? '尚未确认' }}</dd>
          <dt>次日重查</dt>
          <dd>{{ credential.次日重查 ? `${credential.次日重查.轮次}：${credential.次日重查.状态}` : '未申请' }}</dd>
        </dl>
        <div class="page-actions">
          <button class="btn" type="button" @click="credential = null">关闭</button>
        </div>
      </section>
    </div>

    <div v-if="annualSources" class="modal-backdrop" data-testid="sources-modal">
      <section class="modal">
        <h3>年度普查来源详情</h3>
        <p data-testid="sources-status">
          {{ annualSources.试算状态 }}：来源 {{ annualSources.来源数量 }} 条，采用数值 {{ annualSources.采用数值 }}
        </p>
        <div class="table-scroll"><table class="data-table">
          <thead><tr><th>凭据编号</th><th>普查记录</th><th>调查方法</th><th>实际数量</th><th>确认状态</th></tr></thead>
          <tbody>
            <tr v-for="source in annualSources.来源详情" :key="String(source.凭据编号)">
              <td>{{ source.凭据编号 }}</td>
              <td>{{ source.普查记录 }}</td>
              <td>{{ source.调查方法 }}</td>
              <td>{{ source.实际数量 }}</td>
              <td>{{ source.确认状态 }}</td>
            </tr>
            <tr v-if="!annualSources.来源详情.length"><td colspan="5" class="empty-state">暂无可入账来源</td></tr>
          </tbody>
        </table></div>
        <p v-if="annualSources.待办确认.length" data-testid="sources-pending">
          有待办理的确认：{{ annualSources.待办确认.map((item) => item.普查记录).join('、') }}
        </p>
        <p v-if="annualSources.次日重查待办.length" data-testid="sources-recheck">
          次日重查待办：{{ annualSources.次日重查待办.map((item) => `${item.普查记录}（轮次 ${item.轮次}）`).join('、') }}
        </p>
        <div class="page-actions">
          <button class="btn" type="button" @click="annualSources = null">关闭</button>
        </div>
      </section>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  fetchAnnualSources,
  fetchCensusCredential,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { AnnualSources, CensusCredential } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const showAction = ref(false)
const acting = ref(false)
const actionTitle = ref('')
const actionError = ref('')
const actionValues = ref<Record<string, string>>({})
const actionFields = ref<string[]>([])
const pendingAction = ref<{ action: string; row: EntryRow } | null>(null)
const credential = ref<CensusCredential | null>(null)
const annualSources = ref<AnnualSources | null>(null)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

// 执行普查需要录入调查方法和目击数量；年度试算需要指定关联的普查记录。
// 其余动作没有额外字段，直接提交。
const FIELD_ACTIONS: Record<string, Record<string, string[]>> = {
  population_census: { 执行普查: ['调查方法', '目击数量'] },
  annual_summary: { 提交试算: ['普查记录'], 提交报告: ['普查记录'] },
}

function startAction(action: string, row: EntryRow) {
  const fields = FIELD_ACTIONS[meta.key]?.[action] ?? []
  if (!fields.length) {
    void runAction(action, row)
    return
  }
  pendingAction.value = { action, row }
  actionTitle.value = `${action}（记录 ${row.id}）`
  actionError.value = ''
  actionValues.value = Object.fromEntries(
    fields.map((field) => [field, String(row[field] ?? '')]),
  )
  actionFields.value = fields
  showAction.value = true
}

async function submitAction() {
  const pending = pendingAction.value
  if (!pending) return
  acting.value = true
  actionError.value = ''
  try {
    const result = await applyAction(
      meta.key,
      Number(pending.row.id),
      pending.action,
      actionValues.value,
    )
    if (!result.ok) throw new Error(result.message)
    showAction.value = false
    await reload()
  } catch (error) {
    actionError.value = error instanceof Error ? error.message : '操作失败'
  } finally {
    acting.value = false
  }
}

async function openCensusCredential(row: EntryRow) {
  errorMessage.value = ''
  try {
    credential.value = await fetchCensusCredential(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '凭据读取失败'
  }
}

async function openAnnualSources(row: EntryRow) {
  errorMessage.value = ''
  try {
    annualSources.value = await fetchAnnualSources(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '来源读取失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
