import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getApiErrorMessage, ragApi } from '../api'
import type { AuthUser } from '../api'
import type { Readiness } from '../types'

const errorMessage = (error: unknown) => (error ? getApiErrorMessage(error) : null)

/** Server state shown across the workspace pages. */
export function useWorkspaceData(user: AuthUser) {
  const queryClient = useQueryClient()
  const documentsQuery = useQuery({
    queryKey: ['documents'],
    queryFn: ragApi.listDocuments,
    retry: false,
    refetchOnWindowFocus: false,
  })
  const metricsQuery = useQuery({
    queryKey: ['metrics'],
    queryFn: ragApi.getMetrics,
    retry: false,
    refetchOnWindowFocus: false,
  })
  const settingsQuery = useQuery({
    queryKey: ['settings'],
    queryFn: ragApi.getSettings,
    enabled: user.role === 'ADMIN',
    retry: false,
    refetchOnWindowFocus: false,
  })
  const cacheQuery = useQuery({
    queryKey: ['cache-stats'],
    queryFn: ragApi.getCacheStats,
    retry: false,
    refetchOnWindowFocus: false,
  })
  const readinessQuery = useQuery({
    queryKey: ['readiness'],
    queryFn: ragApi.getReadiness,
    retry: false,
    refetchOnWindowFocus: false,
  })

  const readiness: Readiness = readinessQuery.isLoading
    ? 'checking'
    : readinessQuery.isSuccess
      ? 'ready'
      : 'unavailable'

  async function refreshDashboard() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['documents'] }),
      queryClient.invalidateQueries({ queryKey: ['metrics'] }),
      queryClient.invalidateQueries({ queryKey: ['settings'] }),
      queryClient.invalidateQueries({ queryKey: ['cache-stats'] }),
      queryClient.invalidateQueries({ queryKey: ['readiness'] }),
    ])
  }

  return {
    documents: documentsQuery.data,
    metrics: metricsQuery.data,
    settings: settingsQuery.data,
    cacheStats: cacheQuery.data,
    documentsError: errorMessage(documentsQuery.error),
    metricsError: errorMessage(metricsQuery.error),
    settingsError: errorMessage(settingsQuery.error),
    cacheError: errorMessage(cacheQuery.error),
    readiness,
    readinessError: errorMessage(readinessQuery.error),
    loading: documentsQuery.isLoading,
    refreshing:
      documentsQuery.isFetching ||
      metricsQuery.isFetching ||
      settingsQuery.isFetching ||
      cacheQuery.isFetching ||
      readinessQuery.isFetching,
    refreshDashboard,
  }
}

export type WorkspaceData = ReturnType<typeof useWorkspaceData>
