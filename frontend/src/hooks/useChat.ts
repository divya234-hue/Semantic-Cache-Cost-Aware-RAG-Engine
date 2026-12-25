import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { getApiErrorMessage, ragApi } from '../api'
import { contextText } from '../lib/format'
import type { ActivityItem, ChatMessage } from '../types'

/** Conversation state for the chat page; it lives in this tab only. */
export function useChat(
  recordActivity: (title: string, detail: string, icon: ActivityItem['icon']) => void,
) {
  const queryClient = useQueryClient()
  const [query, setQuery] = useState('')
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [asking, setAsking] = useState(false)
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null)
  const [copyError, setCopyError] = useState<string | null>(null)

  async function askQuestion(question: string, messageId: string = crypto.randomUUID()) {
    setAsking(true)
    setCopyError(null)
    setCopiedMessageId(null)
    setMessages((current) => [
      ...current.filter((message) => message.id !== messageId),
      { id: messageId, question, status: 'loading' },
    ])
    try {
      const conversationContext = messages
        .filter((message) => message.status === 'answered' && message.answer)
        .slice(-4)
        .flatMap((message) => [
          { role: 'user' as const, content: contextText(message.question) },
          { role: 'assistant' as const, content: contextText(message.answer?.answer ?? '') },
        ])
      const answer = await ragApi.ask(question, conversationContext)
      setMessages((current) =>
        current.map((message) =>
          message.id === messageId ? { ...message, status: 'answered', answer } : message,
        ),
      )
      recordActivity('Question answered', question, 'ask')
    } catch (error) {
      setMessages((current) =>
        current.map((message) =>
          message.id === messageId
            ? { ...message, status: 'failed', error: getApiErrorMessage(error) }
            : message,
        ),
      )
    } finally {
      setAsking(false)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['metrics'] }),
        queryClient.invalidateQueries({ queryKey: ['cache-stats'] }),
      ])
    }
  }

  async function handleAsk(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const cleanQuery = query.trim()
    if (cleanQuery.length < 4 || asking) return
    setQuery('')
    await askQuestion(cleanQuery)
  }

  async function copyAnswer(messageId: string, answer: string) {
    try {
      await navigator.clipboard.writeText(answer)
      setCopiedMessageId(messageId)
      setCopyError(null)
    } catch {
      setCopyError('Clipboard access is unavailable in this browser. Select and copy the answer text instead.')
    }
  }

  function clearConversation() {
    setMessages([])
    setQuery('')
    setCopyError(null)
    setCopiedMessageId(null)
  }

  return {
    query,
    setQuery,
    messages,
    asking,
    copiedMessageId,
    copyError,
    askQuestion,
    handleAsk,
    copyAnswer,
    clearConversation,
  }
}

export type ChatState = ReturnType<typeof useChat>
