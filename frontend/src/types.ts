import type { AskResponse } from './api'

export type Page = 'dashboard' | 'documents' | 'chat' | 'system' | 'profile' | 'team' | 'evaluation'
export type Theme = 'light' | 'dark'
export type Readiness = 'checking' | 'ready' | 'unavailable'
export type MessageStatus = 'loading' | 'answered' | 'failed'

export interface ChatMessage {
  id: string
  question: string
  status: MessageStatus
  answer?: AskResponse
  error?: string
}

export interface ActivityItem {
  id: string
  title: string
  detail: string
  time: Date
  icon: 'upload' | 'ask'
}

export const PAGE_TITLES: Record<Page, string> = {
  dashboard: 'Overview',
  documents: 'Documents',
  chat: 'Ask your corpus',
  system: 'System & settings',
  evaluation: 'RAG evaluation',
  team: 'Team & access',
  profile: 'Your profile',
}
