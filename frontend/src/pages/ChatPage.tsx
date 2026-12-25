import { ArrowRight, CircleHelp, RefreshCw, Sparkles } from 'lucide-react'
import { AnswerCard } from '../components/AnswerCard'
import type { ChatState } from '../hooks/useChat'

const SUGGESTIONS = [
  'What are the main topics in my documents?',
  'Summarize the key recommendations.',
  'Which sources are most relevant to this topic?',
]

export function ChatPage({ chat }: { chat: ChatState }) {
  const { messages, asking, query } = chat
  return (
    <section className="chat-page">
      <div className="page-intro">
        <div>
          <p className="eyebrow">Retrieval assistant</p>
          <h1>Ask your corpus</h1>
          <p className="page-intro__copy">Get grounded answers with citations from your indexed documents.</p>
        </div>
        {messages.length > 0 && (
          <button
            className="button button--secondary"
            type="button"
            onClick={chat.clearConversation}
            disabled={asking}
          >
            Clear conversation
          </button>
        )}
      </div>

      <div className="chat-shell">
        {messages.length === 0 ? (
          <div className="chat-welcome">
            <span className="chat-welcome__icon"><Sparkles size={22} /></span>
            <h2>What would you like to know?</h2>
            <p>Answers are grounded in your indexed documents and include source citations.</p>
            <div className="prompt-list">
              {SUGGESTIONS.map((suggestion) => (
                <button
                  className="prompt-chip"
                  type="button"
                  key={suggestion}
                  onClick={() => chat.setQuery(suggestion)}
                >
                  {suggestion}<ArrowRight size={14} />
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="conversation" aria-live="polite">
            {messages.map((message) => (
              <article className="conversation-turn" key={message.id}>
                <div className="user-message">
                  <span className="user-message__avatar">Y</span>
                  <div><span className="message-label">You</span><p>{message.question}</p></div>
                </div>
                {message.status === 'loading' && (
                  <div className="assistant-pending" role="status">
                    <span className="assistant-avatar"><Sparkles size={16} /></span>
                    <span className="loader" /> Searching your indexed documents…
                  </div>
                )}
                {message.status === 'failed' && (
                  <div className="assistant-error" role="alert">
                    <span className="assistant-avatar assistant-avatar--error"><CircleHelp size={16} /></span>
                    <div>
                      <strong>Couldn’t complete that request</strong>
                      <p>{message.error}</p>
                      <button
                        className="button button--secondary"
                        type="button"
                        onClick={() => void chat.askQuestion(message.question, message.id)}
                        disabled={asking}
                      >
                        <RefreshCw size={14} /> Retry
                      </button>
                    </div>
                  </div>
                )}
                {message.status === 'answered' && message.answer && (
                  <div className="assistant-message">
                    <span className="assistant-avatar"><Sparkles size={16} /></span>
                    <div className="assistant-message__content">
                      <span className="message-label">RAG Studio</span>
                      <AnswerCard
                        result={message.answer}
                        onCopy={() => void chat.copyAnswer(message.id, message.answer!.answer)}
                        copied={chat.copiedMessageId === message.id}
                      />
                    </div>
                  </div>
                )}
              </article>
            ))}
          </div>
        )}

        {chat.copyError && <div className="notice notice--error" role="alert">{chat.copyError}</div>}
        <form className="chat-composer" onSubmit={(event) => void chat.handleAsk(event)}>
          <label className="visually-hidden" htmlFor="chat-question">Message your knowledge base</label>
          <textarea
            id="chat-question"
            value={query}
            onChange={(event) => chat.setQuery(event.target.value)}
            placeholder="Ask a question about your documents…"
            rows={2}
            minLength={4}
            maxLength={2000}
            required
            disabled={asking}
          />
          <div className="chat-composer__footer">
            <span>Up to 2,000 characters · answers use up to 5 passages</span>
            <button className="button button--primary" type="submit" disabled={asking || query.trim().length < 4}>
              {asking ? <span className="loader loader--small" /> : <ArrowRight size={16} />}
              {asking ? 'Searching…' : 'Send'}
            </button>
          </div>
        </form>
        <p className="chat-disclaimer">Conversation history stays in this tab and is not saved by the backend.</p>
      </div>
    </section>
  )
}
