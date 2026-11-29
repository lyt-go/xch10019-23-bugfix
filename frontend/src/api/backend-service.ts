import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  values: Record<string, string> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, values }),
  })
  return await response.json()
}

export async function fetchEntry(key: string, id: number): Promise<EntryRow> {
  const response = await request(`/api/${key}/${id}`)
  if (!response.ok) throw new Error('业务记录读取失败')
  return await response.json()
}

export type CensusCredential = {
  普查记录: number
  轮次: number
  状态: string
  当前确认状态?: string
  执行记录: Record<string, unknown> | null
  本轮确认: Record<string, unknown> | null
  次日重查: Record<string, unknown> | null
}

export async function fetchCensusCredential(id: number): Promise<CensusCredential> {
  const response = await request(`/api/population_census/${id}/credential`)
  if (!response.ok) throw new Error('普查确认凭据读取失败')
  return await response.json()
}

export type AnnualSources = {
  试算状态: string
  来源数量: number
  采用数值: number
  来源详情: Record<string, unknown>[]
  待办确认: Record<string, unknown>[]
  次日重查待办: Record<string, unknown>[]
  缺失来源: Record<string, unknown>[]
}

export async function fetchAnnualSources(id: number): Promise<AnnualSources> {
  const response = await request(`/api/annual_summary/${id}/sources`)
  if (!response.ok) throw new Error('年度普查来源读取失败')
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
