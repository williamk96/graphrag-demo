import {
  Brain,
  ChevronDown,
  Database,
  FileText,
  Info,
  Plus,
  Save,
  Search,
  Settings,
  X
} from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { useEffect, useMemo, useRef, useState } from "react";

import { api } from "../api";
import { useAppState } from "../state/AppState";

const emptyOntology = {
  name: "",
  version: 1,
  entity_types: [],
  relationship_types: [],
  synonyms: {},
  cue_phrases: {},
  priority_terms: [],
  forbidden_relationships: [],
  enrichment_rules: {}
};

function normalizeToken(value) {
  return value.trim().replace(/\s+/g, " ");
}

function normalizeDomainSlug(value) {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9-]+/g, "-")
    .replace(/-{2,}/g, "-")
    .replace(/^-|-$/g, "");
}

function FieldLabel({ label, help }) {
  return (
    <div className="field-label">
      <span>{label}</span>
      <span className="info-bubble" title={help} aria-label={`${label}: ${help}`}>
        <Info size={12} />
      </span>
    </div>
  );
}

function StructuredListEditor({ label, help, value, onChange, placeholder }) {
  const [draft, setDraft] = useState("");
  const items = Array.isArray(value) ? value : [];

  function addItem() {
    const nextItem = normalizeToken(draft);
    if (!nextItem || items.some((item) => item.toLowerCase() === nextItem.toLowerCase())) {
      setDraft("");
      return;
    }
    onChange([...items, nextItem]);
    setDraft("");
  }

  function removeItem(target) {
    onChange(items.filter((item) => item !== target));
  }

  return (
    <section className="structured-field">
      <FieldLabel label={label} help={help} />
      <div className="chip-list">
        {items.map((item) => (
          <span key={item} className="editable-chip">
            {item}
            <button type="button" onClick={() => removeItem(item)} aria-label={`Remove ${item}`}>
              <X size={12} />
            </button>
          </span>
        ))}
        {!items.length ? <span className="empty-chip">None configured</span> : null}
      </div>
      <div className="structured-add-row">
        <input
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              addItem();
            }
          }}
          placeholder={placeholder}
        />
        <button type="button" className="secondary-button compact" onClick={addItem} disabled={!draft.trim()}>
          <Plus size={14} /> Add
        </button>
      </div>
    </section>
  );
}

function StructuredMapEditor({ label, help, value, onChange, keyPlaceholder, valuePlaceholder }) {
  const [keyDraft, setKeyDraft] = useState("");
  const [valueDraft, setValueDraft] = useState("");
  const entries = Object.entries(value ?? {});

  function addEntry() {
    const key = normalizeToken(keyDraft);
    const values = valueDraft
      .split(",")
      .map(normalizeToken)
      .filter(Boolean);
    if (!key || values.length === 0) {
      return;
    }
    const currentValues = Array.isArray(value?.[key]) ? value[key] : [];
    const merged = Array.from(new Set([...currentValues, ...values]));
    onChange({ ...(value ?? {}), [key]: merged });
    setKeyDraft("");
    setValueDraft("");
  }

  function removeKey(key) {
    const next = { ...(value ?? {}) };
    delete next[key];
    onChange(next);
  }

  function removeValue(key, targetValue) {
    const nextValues = (value?.[key] ?? []).filter((item) => item !== targetValue);
    const next = { ...(value ?? {}) };
    if (nextValues.length) {
      next[key] = nextValues;
    } else {
      delete next[key];
    }
    onChange(next);
  }

  return (
    <section className="structured-field">
      <FieldLabel label={label} help={help} />
      <div className="map-entry-list">
        {entries.map(([key, values]) => (
          <article key={key} className="map-entry">
            <div className="map-entry-key">
              <strong>{key}</strong>
              <button type="button" onClick={() => removeKey(key)} aria-label={`Remove ${key}`}>
                <X size={13} />
              </button>
            </div>
            <div className="chip-list">
              {(Array.isArray(values) ? values : []).map((item) => (
                <span key={`${key}-${item}`} className="editable-chip">
                  {item}
                  <button type="button" onClick={() => removeValue(key, item)} aria-label={`Remove ${item}`}>
                    <X size={12} />
                  </button>
                </span>
              ))}
            </div>
          </article>
        ))}
        {!entries.length ? <span className="empty-chip">None configured</span> : null}
      </div>
      <div className="structured-map-add">
        <input value={keyDraft} onChange={(event) => setKeyDraft(event.target.value)} placeholder={keyPlaceholder} />
        <input
          value={valueDraft}
          onChange={(event) => setValueDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              addEntry();
            }
          }}
          placeholder={valuePlaceholder}
        />
        <button type="button" className="secondary-button compact" onClick={addEntry} disabled={!keyDraft.trim() || !valueDraft.trim()}>
          <Plus size={14} /> Add
        </button>
      </div>
    </section>
  );
}

function DomainManagementDrawer({ open, onClose }) {
  const { domains, selectedDomainId, refreshDomains } = useAppState();
  const [tab, setTab] = useState("overview");
  const [stats, setStats] = useState(null);
  const [ontology, setOntology] = useState(emptyOntology);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [advancedJson, setAdvancedJson] = useState("");
  const [starterPrompts, setStarterPrompts] = useState([]);
  const [insights, setInsights] = useState([]);
  const [status, setStatus] = useState("");
  const [domainNameDraft, setDomainNameDraft] = useState("");
  const [domainHandleDraft, setDomainHandleDraft] = useState("");
  const [domainSaveStatus, setDomainSaveStatus] = useState("");
  const selectedDomain = domains.find((domain) => domain.id === selectedDomainId);
  const normalizedDomainHandle = normalizeDomainSlug(domainHandleDraft);
  const handleConflict = Boolean(
    normalizedDomainHandle &&
    domains.some((domain) => domain.id !== selectedDomainId && domain.slug === normalizedDomainHandle)
  );
  const nameConflict = Boolean(
    domainNameDraft.trim() &&
    domains.some((domain) => domain.id !== selectedDomainId && domain.name.toLowerCase() === domainNameDraft.trim().toLowerCase())
  );
  const handleChanged = Boolean(selectedDomain && normalizedDomainHandle && normalizedDomainHandle !== selectedDomain.slug);
  const nameChanged = Boolean(selectedDomain && domainNameDraft.trim() && domainNameDraft.trim() !== selectedDomain.name);
  const canSaveDomainProfile = Boolean(
    selectedDomainId &&
    domainNameDraft.trim() &&
    normalizedDomainHandle &&
    !handleConflict &&
    !nameConflict &&
    (handleChanged || nameChanged)
  );

  useEffect(() => {
    if (!open || !selectedDomainId) {
      return;
    }
    setStatus("");
    Promise.all([
      api.domainStats(selectedDomainId).catch(() => null),
      api.domainOntology(selectedDomainId).catch(() => ({ ontology: emptyOntology })),
      api.starterPrompts(selectedDomainId).catch(() => []),
      api.domainInsights(selectedDomainId).catch(() => [])
    ]).then(([nextStats, ontologyResponse, nextPrompts, nextInsights]) => {
      const nextOntology = { ...emptyOntology, ...(ontologyResponse?.ontology ?? {}) };
      setStats(nextStats);
      setOntology(nextOntology);
      setAdvancedJson(JSON.stringify(nextOntology, null, 2));
      setStarterPrompts(nextPrompts);
      setInsights(nextInsights);
    });
  }, [open, selectedDomainId]);

  useEffect(() => {
    if (!open || !selectedDomain) {
      return;
    }
    setDomainNameDraft(selectedDomain.name);
    setDomainHandleDraft(selectedDomain.slug);
    setDomainSaveStatus("");
  }, [open, selectedDomain?.id, selectedDomain?.name, selectedDomain?.slug]);

  function updateOntology(partial) {
    const next = { ...ontology, ...partial };
    setOntology(next);
    setAdvancedJson(JSON.stringify(next, null, 2));
  }

  function applyAdvancedJson() {
    try {
      const parsed = JSON.parse(advancedJson);
      setOntology({ ...emptyOntology, ...parsed });
      setStatus("Advanced JSON applied locally.");
    } catch {
      setStatus("Advanced JSON is not valid.");
    }
  }

  async function saveOntology() {
    if (!selectedDomainId) {
      return;
    }
    setStatus("Saving ontology...");
    try {
      const response = await api.updateDomainOntology(selectedDomainId, ontology);
      const nextOntology = { ...emptyOntology, ...(response?.ontology ?? {}) };
      setOntology(nextOntology);
      setAdvancedJson(JSON.stringify(nextOntology, null, 2));
      await refreshDomains(selectedDomainId);
      setStatus("Ontology saved.");
    } catch {
      setStatus("Ontology save failed.");
    }
  }

  async function saveDomainProfile() {
    if (!canSaveDomainProfile) {
      return;
    }
    setDomainSaveStatus("Saving domain...");
    try {
      const updated = await api.updateDomain(selectedDomainId, {
        name: domainNameDraft.trim(),
        slug: normalizedDomainHandle
      });
      await refreshDomains(updated.id);
      setDomainNameDraft(updated.name);
      setDomainHandleDraft(updated.slug);
      setDomainSaveStatus("Domain saved.");
    } catch (error) {
      setDomainSaveStatus(error?.message || "Domain save failed.");
    }
  }

  if (!open) {
    return null;
  }

  return (
    <div className="drawer-backdrop" role="presentation">
      <aside className="side-drawer" aria-label="Domain management">
        <div className="drawer-header">
          <div>
            <span className="eyebrow">Domain Management</span>
            <h2>{selectedDomain?.name ?? "No domain selected"}</h2>
            <p>{selectedDomain ? `@${selectedDomain.slug}` : "Select a domain to manage ontology settings."}</p>
          </div>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close domain management">
            <X size={18} />
          </button>
        </div>

        <div className="drawer-tabs" role="tablist" aria-label="Domain management sections">
          <button type="button" className={tab === "overview" ? "active" : ""} onClick={() => setTab("overview")}>
            <Database size={16} /> Overview
          </button>
          <button type="button" className={tab === "ontology" ? "active" : ""} onClick={() => setTab("ontology")}>
            <Settings size={16} /> Ontology
          </button>
          <button type="button" className={tab === "signals" ? "active" : ""} onClick={() => setTab("signals")}>
            <Brain size={16} /> Signals
          </button>
        </div>

        <div className="drawer-body">
          {tab === "overview" ? (
            <div className="overview-panel">
              <section className="domain-profile-card">
                <FieldLabel
                  label="Domain name"
                  help="The readable name shown in navigation, Library, Chat, and domain management."
                />
                <input value={domainNameDraft} onChange={(event) => setDomainNameDraft(event.target.value)} />
                <FieldLabel
                  label="Handle"
                  help="The unique URL/storage-safe identifier used for uploads and domain lookup."
                />
                <input value={domainHandleDraft} onChange={(event) => setDomainHandleDraft(event.target.value)} />
                <div className={`domain-validation ${handleConflict || nameConflict || !normalizedDomainHandle || !domainNameDraft.trim() ? "error" : handleChanged || nameChanged ? "success" : ""}`}>
                  {nameConflict
                    ? "Name already exists."
                    : !domainNameDraft.trim()
                      ? "Name is required."
                      : !normalizedDomainHandle
                        ? "Handle is required."
                        : handleConflict
                          ? `@${normalizedDomainHandle} is already taken.`
                          : handleChanged || nameChanged
                            ? `Ready to save as ${domainNameDraft.trim()} @${normalizedDomainHandle}.`
                            : `Current handle @${selectedDomain?.slug ?? ""} is active.`}
                </div>
                {domainHandleDraft && normalizedDomainHandle !== domainHandleDraft ? (
                  <small className="muted-text">Will normalize to @{normalizedDomainHandle || "handle"}.</small>
                ) : null}
                <div className="profile-actions">
                  <span>{domainSaveStatus}</span>
                  <button type="button" className="primary-button compact" disabled={!canSaveDomainProfile} onClick={saveDomainProfile}>
                    <Save size={15} /> Save domain
                  </button>
                </div>
              </section>
              <div className="metric-grid">
                <div className="metric-card">
                  <span>Documents</span>
                  <strong>{stats?.document_count ?? "-"}</strong>
                </div>
                <div className="metric-card">
                  <span>Indexed</span>
                  <strong>{stats?.indexed_document_count ?? "-"}</strong>
                </div>
                <div className="metric-card">
                  <span>Ontology version</span>
                  <strong>{selectedDomain?.ontology_version ?? ontology.version ?? "-"}</strong>
                </div>
                <div className="metric-card">
                  <span>Entity types</span>
                  <strong>{ontology.entity_types?.length ?? 0}</strong>
                </div>
                <div className="drawer-section">
                  <h3>Coverage</h3>
                  <div className="compact-list">
                    {Object.entries(stats?.coverage_counts ?? {}).map(([key, value]) => (
                      <span key={key}>{key}: {value}</span>
                    ))}
                    {!Object.keys(stats?.coverage_counts ?? {}).length ? <span>No coverage records yet.</span> : null}
                  </div>
                </div>
              </div>
            </div>
          ) : null}

          {tab === "ontology" ? (
            <div className="ontology-editor">
              <label className="field-stack">
                <FieldLabel
                  label="Ontology name"
                  help="Names the domain model used in prompts, stats, and future indexing context."
                />
                <input value={ontology.name ?? ""} onChange={(event) => updateOntology({ name: event.target.value })} />
              </label>
              <StructuredListEditor
                label="Entity types"
                help="Defines the node categories the graph extractor should look for."
                value={ontology.entity_types}
                onChange={(entity_types) => updateOntology({ entity_types })}
                placeholder="Add entity type, e.g. Capability"
              />
              <StructuredListEditor
                label="Relationship types"
                help="Defines allowed edge labels between extracted entities."
                value={ontology.relationship_types}
                onChange={(relationship_types) => updateOntology({ relationship_types })}
                placeholder="Add relationship, e.g. MITIGATES"
              />
              <StructuredListEditor
                label="Priority terms"
                help="Terms that make documents more important for graph extraction and starter prompts."
                value={ontology.priority_terms}
                onChange={(priority_terms) => updateOntology({ priority_terms })}
                placeholder="Add priority term, e.g. capability gap"
              />
              <StructuredListEditor
                label="Forbidden relationships"
                help="Edge labels that should not be emitted for this domain."
                value={ontology.forbidden_relationships}
                onChange={(forbidden_relationships) => updateOntology({ forbidden_relationships })}
                placeholder="Add relationship to block"
              />
              <StructuredMapEditor
                label="Synonyms"
                help="Maps a canonical term to alternate names the system should treat as equivalent."
                value={ontology.synonyms}
                onChange={(synonyms) => updateOntology({ synonyms })}
                keyPlaceholder="Canonical term, e.g. Counter-UAS"
                valuePlaceholder="Synonyms, comma-separated"
              />
              <StructuredMapEditor
                label="Cue phrases"
                help="Maps relationship labels to phrases that signal that relationship in source text."
                value={ontology.cue_phrases}
                onChange={(cue_phrases) => updateOntology({ cue_phrases })}
                keyPlaceholder="Relationship, e.g. MITIGATES"
                valuePlaceholder="Cue phrases, comma-separated"
              />
              <details className="advanced-json" open={advancedOpen} onToggle={(event) => setAdvancedOpen(event.currentTarget.open)}>
                <summary>Advanced JSON</summary>
                <textarea rows={10} value={advancedJson} onChange={(event) => setAdvancedJson(event.target.value)} />
                <button type="button" className="secondary-button" onClick={applyAdvancedJson}>Apply JSON locally</button>
              </details>
            </div>
          ) : null}

          {tab === "signals" ? (
            <div className="signals-panel">
              <div className="drawer-section">
                <h3>Starter prompts</h3>
                {starterPrompts.map((prompt) => (
                  <article key={prompt.label} className="signal-row">
                    <strong>{prompt.label}</strong>
                    <span>{prompt.prompt}</span>
                  </article>
                ))}
              </div>
              <div className="drawer-section">
                <h3>Insights</h3>
                {insights.map((insight) => (
                  <article key={`${insight.kind}-${insight.title}`} className="signal-row">
                    <strong>{insight.title}</strong>
                    <span>{insight.detail}</span>
                  </article>
                ))}
                {!insights.length ? <p className="muted-text">No insight signals yet.</p> : null}
              </div>
            </div>
          ) : null}
        </div>

        <div className="drawer-footer">
          <span>{status}</span>
          <button type="button" className="primary-button" disabled={!selectedDomainId} onClick={saveOntology}>
            <Save size={16} /> Save ontology
          </button>
        </div>
      </aside>
    </div>
  );
}

function isIndexingJob(job) {
  return job.status === "queued" || job.status === "running";
}

export function AppShell({ children }) {
  const location = useLocation();
  const {
    domains,
    createDomain,
    selectedDomainId,
    setSelectedDomainId,
    jobs
  } = useAppState();
  const [domainMenuOpen, setDomainMenuOpen] = useState(false);
  const [domainDrawerOpen, setDomainDrawerOpen] = useState(false);
  const [domainSearch, setDomainSearch] = useState("");
  const [newDomainMode, setNewDomainMode] = useState(false);
  const [newDomainSlug, setNewDomainSlug] = useState("");
  const [newDomainError, setNewDomainError] = useState("");
  const [savingDomain, setSavingDomain] = useState(false);
  const [indexingBatchTotal, setIndexingBatchTotal] = useState(0);
  const domainMenuRef = useRef(null);

  useEffect(() => {
    function handleClickOutside(event) {
      if (domainMenuRef.current && !domainMenuRef.current.contains(event.target)) {
        setDomainMenuOpen(false);
        setNewDomainMode(false);
        setNewDomainError("");
      }
    }

    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const indexingJobCount = useMemo(
    () => jobs.filter(isIndexingJob).length,
    [jobs]
  );
  useEffect(() => {
    if (indexingJobCount === 0) {
      setIndexingBatchTotal(0);
      return;
    }
    setIndexingBatchTotal((current) => Math.max(current, indexingJobCount));
  }, [indexingJobCount]);
  const indexingTotal = Math.max(indexingBatchTotal, indexingJobCount);
  const indexedCount = indexingTotal > 0 ? Math.max(0, indexingTotal - indexingJobCount) : 0;
  const selectedDomain = domains.find((domain) => domain.id === selectedDomainId);
  const filteredDomains = useMemo(() => {
    const query = domainSearch.trim().toLowerCase();
    const items = query
      ? domains.filter((domain) => domain.name.toLowerCase().includes(query) || domain.slug.toLowerCase().includes(query))
      : domains;
    return items.slice(0, 10);
  }, [domainSearch, domains]);

  const normalizedNewDomainSlug = newDomainSlug
    ? normalizeDomainSlug(newDomainSlug)
    : "";
  const domainExists = domains.some((domain) => domain.slug === normalizedNewDomainSlug);
  const canSaveDomain = Boolean(normalizedNewDomainSlug) && !domainExists && !savingDomain;

  useEffect(() => {
    if (!newDomainMode) {
      return;
    }
    if (!normalizedNewDomainSlug) {
      setNewDomainError("");
      return;
    }
    setNewDomainError(domainExists ? "Domain already exists" : "");
  }, [newDomainMode, normalizedNewDomainSlug, domainExists]);

  async function saveDomain() {
    if (!canSaveDomain) {
      return;
    }
    setSavingDomain(true);
    try {
      const domain = await createDomain(normalizedNewDomainSlug);
      setSelectedDomainId(domain.id);
      setDomainMenuOpen(false);
      setNewDomainMode(false);
      setNewDomainSlug("");
      setNewDomainError("");
      setDomainSearch("");
      setDomainDrawerOpen(true);
    } catch {
      setNewDomainError("Domain already exists");
    } finally {
      setSavingDomain(false);
    }
  }

  return (
    <div className="app-shell">
      <header className="top-nav">
        <div className="brand">GraphRAG MVP</div>
        <nav className="nav-icons">
          <div className="domain-picker" ref={domainMenuRef}>
            <button
              type="button"
              className={`domain-trigger ${domainMenuOpen ? "active" : ""}`}
              onClick={() => setDomainMenuOpen((current) => !current)}
            >
              <Database size={16} />
              <span className="domain-trigger-label">{selectedDomain?.name ?? "Default"}</span>
              <ChevronDown size={15} />
            </button>
            {domainMenuOpen ? (
              <div className="domain-menu">
                <div className="input-with-icon">
                  <Search size={16} />
                  <input
                    className="domain-search-input"
                    value={domainSearch}
                    onChange={(event) => setDomainSearch(event.target.value)}
                    placeholder="Search domains"
                  />
                </div>
                <div className="domain-list">
                  {filteredDomains.map((domain) => (
                    <button
                      key={domain.id}
                      type="button"
                      className={`domain-option ${domain.id === selectedDomainId ? "active" : ""}`}
                      onClick={() => {
                        setSelectedDomainId(domain.id);
                        setDomainMenuOpen(false);
                      }}
                    >
                      <span>{domain.name}</span>
                      <small>@{domain.slug} · ontology v{domain.ontology_version}</small>
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="menu-action-button"
                  onClick={() => {
                    setDomainDrawerOpen(true);
                    setDomainMenuOpen(false);
                  }}
                >
                  <Settings size={16} /> Manage domains
                </button>
                {newDomainMode ? (
                  <div className="new-domain-panel">
                    <input
                      className="domain-search-input"
                      value={newDomainSlug}
                      onChange={(event) => setNewDomainSlug(event.target.value)}
                      placeholder="New domain slug"
                    />
                    <div className={`domain-validation ${newDomainError ? "error" : canSaveDomain ? "success" : ""}`}>
                      <span>
                        {newDomainError
                          ? newDomainError
                          : canSaveDomain
                            ? `Ready: @${normalizedNewDomainSlug}`
                            : "Use lowercase letters, numbers, and hyphens"}
                      </span>
                    </div>
                    <div className="new-domain-actions">
                      <button type="button" className="secondary-button" onClick={() => {
                        setNewDomainMode(false);
                        setNewDomainSlug("");
                        setNewDomainError("");
                      }}>
                        Cancel
                      </button>
                      <button type="button" className="primary-button compact" disabled={!canSaveDomain} onClick={saveDomain}>
                        <Plus size={15} /> Create
                      </button>
                    </div>
                  </div>
                ) : (
                  <button type="button" className="new-domain-button" onClick={() => setNewDomainMode(true)}>
                    <Plus size={16} /> New domain
                  </button>
                )}
              </div>
            ) : null}
          </div>
          <Link className={`nav-link ${location.pathname === "/library" ? "active" : ""}`} to="/library">
            <FileText size={16} /> Library
          </Link>
          <Link className={`nav-link ${location.pathname === "/chat" ? "active" : ""}`} to="/chat">
            <Brain size={16} /> Chat
          </Link>
          <button type="button" className="icon-button nav-settings" onClick={() => setDomainDrawerOpen(true)} aria-label="Manage domains">
            <Settings size={18} />
          </button>
          {indexingJobCount > 0 ? (
            <span className="pipeline-pill">
              <span className="spinner" />
              {indexedCount} of {indexingTotal} indexing
            </span>
          ) : null}
        </nav>
      </header>
      <main className="page-shell">{children}</main>
      <DomainManagementDrawer open={domainDrawerOpen} onClose={() => setDomainDrawerOpen(false)} />
    </div>
  );
}
