import { useState } from 'react'
import { getApiErrorMessage, ragApi } from '../api'
import type { DocumentInfo, DocumentListResponse, IngestionJob } from '../api'
import { formatNumber } from '../lib/format'
import type { ActivityItem } from '../types'

interface Options {
  documents: DocumentListResponse | undefined
  refreshDashboard: () => Promise<void>
  recordActivity: (title: string, detail: string, icon: ActivityItem['icon']) => void
}

/** Upload, delete, re-index and ingestion-job polling for the documents page. */
export function useDocumentActions({ documents, refreshDashboard, recordActivity }: Options) {
  const [uploading, setUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState<number | null>(null)
  const [uploadMessage, setUploadMessage] = useState<string | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [deleteMessage, setDeleteMessage] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [deletingFilename, setDeletingFilename] = useState<string | null>(null)
  const [reindexing, setReindexing] = useState(false)
  const [reindexMessage, setReindexMessage] = useState<string | null>(null)
  const [reindexError, setReindexError] = useState<string | null>(null)
  const [ingestionJob, setIngestionJob] = useState<IngestionJob | null>(null)

  async function startIngestionJob(jobId?: string): Promise<IngestionJob> {
    let job = jobId
      ? await ragApi.retryIngestionJob(jobId)
      : await ragApi.createIngestionJob()
    setIngestionJob(job)
    while (job.status === 'pending' || job.status === 'processing') {
      await new Promise((resolve) => window.setTimeout(resolve, 750))
      job = await ragApi.getIngestionJob(job.id)
      setIngestionJob(job)
    }
    if (job.status === 'failed') {
      throw new Error(`Ingestion failed after ${job.attempt_count} attempts (${job.error_code ?? 'unknown error'}).`)
    }
    await refreshDashboard()
    return job
  }

  async function handleUpload(file: File) {
    let uploadSaved = false
    setUploading(true)
    setUploadProgress(0)
    setUploadMessage(null)
    setUploadError(null)
    setIngestionJob(null)
    setDeleteMessage(null)
    setDeleteError(null)

    try {
      const uploaded = await ragApi.uploadDocument(file, setUploadProgress)
      uploadSaved = true
      recordActivity('Document uploaded', uploaded.filename, 'upload')
      setUploadMessage(`${uploaded.filename} uploaded. Queuing tenant corpus indexing…`)
      setUploading(false)
      setReindexing(true)
      const completedJob = await startIngestionJob()
      setUploadMessage(
        `${uploaded.filename} uploaded. Indexed ${formatNumber(completedJob.documents_ingested ?? 0)} documents and ${formatNumber(completedJob.chunks_indexed ?? 0)} chunks.`,
      )
    } catch (error) {
      setUploadError(
        uploadSaved
          ? `The file was uploaded, but ingestion could not be confirmed: ${getApiErrorMessage(error)}`
          : getApiErrorMessage(error),
      )
    } finally {
      setUploadProgress(null)
      setUploading(false)
      setReindexing(false)
      await refreshDashboard()
    }
  }

  function requestUpload(file: File) {
    if (!/\.(txt|pdf|docx)$/i.test(file.name)) {
      setUploadMessage(null)
      setUploadError('Unsupported file format. Choose a PDF, DOCX, or TXT file.')
      return
    }
    const alreadyExists = documents?.documents.some(
      (document) => document.name.toLowerCase() === file.name.toLowerCase(),
    )
    if (
      alreadyExists &&
      !window.confirm(`"${file.name}" already exists in the corpus. Replace it and re-index?`)
    ) {
      return
    }
    void handleUpload(file)
  }

  async function handleReindex() {
    setReindexing(true)
    setReindexMessage(null)
    setReindexError(null)
    setIngestionJob(null)
    try {
      const result = await startIngestionJob()
      setReindexMessage(
        `Indexed ${formatNumber(result.documents_ingested ?? 0)} documents and ${formatNumber(result.chunks_indexed ?? 0)} chunks.`,
      )
      await refreshDashboard()
    } catch (error) {
      setReindexError(getApiErrorMessage(error))
    } finally {
      setReindexing(false)
    }
  }

  async function handleDelete(document: DocumentInfo) {
    if (!window.confirm(`Delete "${document.name}" from this corpus? This cannot be undone.`)) {
      return
    }
    setDeletingFilename(document.name)
    setDeleteMessage(null)
    setDeleteError(null)
    setUploadError(null)

    try {
      const result = await ragApi.deleteDocument(document.name)
      setDeleteMessage(result.message)
      recordActivity('Document deleted', result.filename, 'upload')
      setDeletingFilename(null)
      // Deleting invalidates the whole tenant index, so rebuild it for the remaining documents.
      if (result.reindex_required) await handleReindex()
    } catch (error) {
      setDeleteError(getApiErrorMessage(error))
    } finally {
      setDeletingFilename(null)
      await refreshDashboard()
    }
  }

  async function handleRetryIngestion(jobId: string) {
    setReindexing(true)
    setUploadError(null)
    try {
      await startIngestionJob(jobId)
    } catch (error) {
      setUploadError(getApiErrorMessage(error))
    } finally {
      setReindexing(false)
      await refreshDashboard()
    }
  }

  return {
    uploading,
    uploadProgress,
    uploadMessage,
    uploadError,
    deleteMessage,
    deleteError,
    deletingFilename,
    reindexing,
    reindexMessage,
    reindexError,
    ingestionJob,
    requestUpload,
    handleDelete,
    handleReindex,
    handleRetryIngestion,
  }
}

export type DocumentActions = ReturnType<typeof useDocumentActions>
