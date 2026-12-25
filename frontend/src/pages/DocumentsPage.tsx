import { ApiStatus } from '../components/ApiStatus'
import { DocumentList } from '../components/DocumentList'
import type { AuthUser } from '../api'
import type { DocumentActions } from '../hooks/useDocumentActions'
import type { WorkspaceData } from '../hooks/useWorkspaceData'

interface DocumentsPageProps {
  user: AuthUser
  data: WorkspaceData
  actions: DocumentActions
}

export function DocumentsPage({ user, data, actions }: DocumentsPageProps) {
  return (
    <section className="page-section">
      <div className="page-intro">
        <div>
          <p className="eyebrow">Knowledge base</p>
          <h1>Documents</h1>
          <p className="page-intro__copy">Manage the sources your assistant can retrieve from.</p>
        </div>
        <ApiStatus readiness={data.readiness} />
      </div>
      <DocumentList
        documents={data.documents?.documents ?? []}
        canManageDocuments={user.role !== 'VIEWER'}
        loading={data.loading}
        error={data.documentsError}
        refreshing={data.refreshing}
        uploading={actions.uploading}
        uploadProgress={actions.uploadProgress}
        uploadMessage={actions.uploadMessage}
        uploadError={actions.uploadError}
        deleteMessage={actions.deleteMessage}
        deleteError={actions.deleteError}
        deletingFilename={actions.deletingFilename}
        reindexing={actions.reindexing}
        ingestionJob={actions.ingestionJob}
        onRefresh={() => void data.refreshDashboard()}
        onUpload={actions.requestUpload}
        onDelete={(document) => void actions.handleDelete(document)}
        onReindex={() => void actions.handleReindex()}
        onRetryIngestion={(jobId) => void actions.handleRetryIngestion(jobId)}
      />
      {actions.reindexMessage && <div className="notice notice--success" role="status">{actions.reindexMessage}</div>}
      {actions.reindexError && <div className="notice notice--error" role="alert">{actions.reindexError}</div>}
    </section>
  )
}
