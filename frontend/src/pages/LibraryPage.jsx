import {
  ExternalLink,
  FileText,
  Search,
  SlidersHorizontal,
  Trash2,
  Upload,
  X
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { api } from "../api";
import { useAppState } from "../state/AppState";

const sortOptions = [
  { label: "Newest", value: "uploaded_desc" },
  { label: "Oldest", value: "uploaded_asc" },
  { label: "Title A-Z", value: "title_asc" },
  { label: "Title Z-A", value: "title_desc" }
];

const documentStatusOptions = [
  { label: "All statuses", value: "all" },
  { label: "Ready", value: "ready" },
  { label: "Indexing", value: "indexing" },
  { label: "Uploaded", value: "uploaded" },
  { label: "Failed", value: "failed" }
];

function formatStatusLabel(value = "") {
  return value.replaceAll("_", " ");
}

export function LibraryPage() {
  const { domains, selectedDomainId, refreshJobs } = useAppState();
  const [documents, setDocuments] = useState([]);
  const [sort, setSort] = useState("uploaded_desc");
  const [statusFilter, setStatusFilter] = useState("all");
  const [dragActive, setDragActive] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState([]);
  const [resultsOpen, setResultsOpen] = useState(false);

  const selectedDomain = useMemo(
    () => domains.find((domain) => domain.id === selectedDomainId),
    [domains, selectedDomainId]
  );

  const visibleDocuments = useMemo(
    () => statusFilter === "all" ? documents : documents.filter((document) => document.status === statusFilter),
    [documents, statusFilter]
  );

  useEffect(() => {
    if (!selectedDomainId) {
      setDocuments([]);
      return;
    }
    api.documents(selectedDomainId, sort).then(setDocuments).catch(() => setDocuments([]));
  }, [selectedDomainId, sort]);

  useEffect(() => {
    if (!selectedDomainId) {
      setSearchResults([]);
      return;
    }
    const trimmed = searchQuery.trim();
    if (!trimmed) {
      setSearchResults([]);
      return;
    }
    const timer = window.setTimeout(() => {
      api.search(trimmed, [selectedDomainId]).then((results) => {
        setSearchResults(results);
        setResultsOpen(true);
      }).catch(() => {
        setSearchResults([]);
        setResultsOpen(true);
      });
    }, 180);
    return () => window.clearTimeout(timer);
  }, [searchQuery, selectedDomainId]);

  async function refreshDocuments() {
    if (!selectedDomainId) {
      setDocuments([]);
      return;
    }
    const refreshed = await api.documents(selectedDomainId, sort);
    setDocuments(refreshed);
  }

  async function handleUpload(files) {
    const pdfs = files.filter((file) => file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf"));
    if (!selectedDomain || pdfs.length === 0) {
      return;
    }
    await api.uploadDocuments(selectedDomain.slug, pdfs);
    await Promise.all([refreshDocuments(), refreshJobs(selectedDomain.id)]);
  }

  async function handleDeleteDocument(document) {
    const confirmed = window.confirm(`Delete "${document.title}" and its job records?`);
    if (!confirmed) {
      return;
    }
    await api.deleteDocument(document.id);
    await Promise.all([refreshDocuments(), refreshJobs(selectedDomainId)]);
  }

  function openDocument(documentId) {
    window.open(api.documentDownloadUrl(documentId), "_blank", "noopener,noreferrer");
  }

  if (!selectedDomain) {
    return (
      <section className="workspace-page library-page">
        <div className="panel empty-state">
          <h1>Documents</h1>
          <p>Create or select a domain to start building the knowledge corpus.</p>
        </div>
      </section>
    );
  }

  return (
    <section
      className={`workspace-page library-page ${dragActive ? "drag-active" : ""}`}
      onDragEnter={(event) => {
        event.preventDefault();
        setDragActive(true);
      }}
      onDragOver={(event) => {
        event.preventDefault();
        setDragActive(true);
      }}
      onDragLeave={(event) => {
        event.preventDefault();
        if (event.currentTarget === event.target) {
          setDragActive(false);
        }
      }}
      onDrop={async (event) => {
        event.preventDefault();
        setDragActive(false);
        await handleUpload(Array.from(event.dataTransfer.files));
      }}
    >
      {dragActive ? (
        <div className="viewport-drop-overlay">
          <Upload size={24} />
          <strong>Drop PDFs to upload to {selectedDomain.name}</strong>
        </div>
      ) : null}

      <section className="library-search-row" aria-label="Document search">
        <div className="large-search compact-search">
          <Search size={18} />
          <input
            value={searchQuery}
            onChange={(event) => setSearchQuery(event.target.value)}
            onFocus={() => {
              if (searchQuery.trim()) {
                setResultsOpen(true);
              }
            }}
            placeholder={`Search documents in ${selectedDomain.name}`}
          />
        </div>
        <button
          type="button"
          className="secondary-button compact"
          onClick={() => setResultsOpen(true)}
          disabled={!searchQuery.trim()}
        >
          Results {searchQuery.trim() ? `(${searchResults.length})` : ""}
        </button>
      </section>

      <section className="panel documents-container">
        <div className="section-heading">
          <div>
            <span className="eyebrow">Documents</span>
            <h1>{selectedDomain.name}</h1>
          </div>
          <div className="filter-row">
            <SlidersHorizontal size={16} />
            <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
              {documentStatusOptions.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
            <select value={sort} onChange={(event) => setSort(event.target.value)}>
              {sortOptions.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
            <label className="secondary-button compact upload-inline">
              <Upload size={15} /> Upload
              <input
                type="file"
                accept="application/pdf"
                multiple
                hidden
                onChange={async (event) => handleUpload(Array.from(event.target.files ?? []))}
              />
            </label>
          </div>
        </div>

        {visibleDocuments.length > 0 ? (
          <div className="document-card-grid">
            {visibleDocuments.map((document) => (
              <article key={document.id} className="document-card">
                <div className="document-card-icon">
                  <FileText size={20} />
                </div>
                <div className="document-card-main">
                  <strong>{document.title}</strong>
                  <span>{document.filename}</span>
                  <small>{new Date(document.uploaded_at).toLocaleString()}</small>
                </div>
                <div className="document-card-footer">
                  <span className={`status status-${document.status}`}>{formatStatusLabel(document.status)}</span>
                  <div className="row-actions">
                    <button type="button" className="secondary-button compact" onClick={() => openDocument(document.id)}>
                      <ExternalLink size={15} /> Open
                    </button>
                    <button type="button" className="danger-pill" onClick={() => handleDeleteDocument(document)}>
                      <Trash2 size={15} /> <span>Delete</span>
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        ) : (
          <div className="empty-subsection">
            Drag PDFs anywhere in this viewport to upload documents to {selectedDomain.name}.
          </div>
        )}
      </section>

      {resultsOpen ? (
        <div className="drawer-backdrop search-results-backdrop" role="presentation" onMouseDown={() => setResultsOpen(false)}>
          <aside className="side-drawer search-results-drawer" aria-label="Search results" onMouseDown={(event) => event.stopPropagation()}>
            <div className="drawer-header">
              <div>
                <span className="eyebrow">Search Results</span>
                <h2>{searchQuery.trim() || "Document search"}</h2>
                <p>{searchResults.length} matches in {selectedDomain.name}</p>
              </div>
              <button type="button" className="icon-button" onClick={() => setResultsOpen(false)} aria-label="Close search results">
                <X size={18} />
              </button>
            </div>
            <div className="result-list drawer-result-list">
              {searchQuery.trim() && searchResults.length > 0 ? searchResults.map((result) => (
                <button
                  key={`${result.document_id}-${result.title}`}
                  className="result-row"
                  type="button"
                  onClick={() => openDocument(result.document_id)}
                >
                  <FileText size={18} />
                  <span>
                    <strong>{result.title}</strong>
                    <small>{result.preview || "Preview unavailable."}</small>
                  </span>
                  <ExternalLink size={16} />
                </button>
              )) : null}
              {searchQuery.trim() && searchResults.length === 0 ? (
                <div className="empty-subsection">No matching excerpts found in this domain.</div>
              ) : null}
              {!searchQuery.trim() ? (
                <div className="empty-subsection">Enter a search query to find source material.</div>
              ) : null}
            </div>
          </aside>
        </div>
      ) : null}
    </section>
  );
}
