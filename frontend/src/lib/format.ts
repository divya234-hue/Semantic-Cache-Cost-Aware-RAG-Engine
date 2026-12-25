// The API accepts at most 3,600 characters across 4 question/answer turns (8 messages).
export const MAX_CONTEXT_MESSAGE_LENGTH = 450

export function contextText(value: string): string {
  return Array.from(value).slice(0, MAX_CONTEXT_MESSAGE_LENGTH).join('')
}

export function formatNumber(value: number): string {
  return new Intl.NumberFormat().format(value)
}

export function formatCurrency(value: number): string {
  return new Intl.NumberFormat(undefined, {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 4,
  }).format(value)
}
