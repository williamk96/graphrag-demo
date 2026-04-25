import {
  Brain,
  Check,
  Copy,
  Edit3,
  Plus,
  RotateCcw,
  Send,
  Square,
  Trash2,
  X
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { api } from "../api";
import { MarkdownMessage } from "../components/MarkdownMessage";
import { useAppState } from "../state/AppState";

function uniqueCitationsFromMessage(message) {
  const citations = Array.isArray(message?.citations) ? message.citations : [];
  const citationMap = new Map(citations.map((citation) => [citation.doc_id, citation]));
  const inlineDocIds = Array.from(
    new Set(
      Array.from((message?.content ?? "").matchAll(/\[([A-Za-z0-9_.-]+)\](?!\()/g), (match) => match[1])
    )
  );
  const resolvedInlineCitations = inlineDocIds
    .map((docId) => citationMap.get(docId))
    .filter(Boolean);

  if (resolvedInlineCitations.length > 0) {
    return resolvedInlineCitations;
  }

  return Array.from(new Map(citations.map((citation) => [citation.document_id, citation])).values());
}

export function ChatPage() {
  const { selectedDomainId, domains } = useAppState();
  const [conversations, setConversations] = useState([]);
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [conversationId, setConversationId] = useState(null);
  const [pendingPrompt, setPendingPrompt] = useState(null);
  const [copiedMessageId, setCopiedMessageId] = useState(null);
  const [starterPrompts, setStarterPrompts] = useState([]);
  const [insights, setInsights] = useState([]);
  const [memories, setMemories] = useState([]);
  const [memoryDraft, setMemoryDraft] = useState("");
  const [memoryDrawerOpen, setMemoryDrawerOpen] = useState(false);
  const requestControllerRef = useRef(null);
  const messageListRef = useRef(null);
  const isMacLike = useMemo(
    () => typeof navigator !== "undefined" && /Mac|iPhone|iPad|iPod/.test(navigator.platform),
    []
  );
  const shortcutLabel = isMacLike ? "Cmd+Enter" : "Ctrl+Enter";
  const scopedDomainIds = useMemo(() => (selectedDomainId ? [selectedDomainId] : []), [selectedDomainId]);
  const selectedDomain = useMemo(
    () => domains.find((domain) => domain.id === selectedDomainId),
    [domains, selectedDomainId]
  );
  const currentConversation = useMemo(
    () => conversations.find((conversation) => conversation.id === conversationId),
    [conversations, conversationId]
  );
  const activeMemoryCount = useMemo(() => memories.filter((memory) => memory.enabled).length, [memories]);

  useEffect(() => {
    if (!selectedDomainId) {
      setConversations([]);
      setConversationId(null);
      setMessages([]);
      setStarterPrompts([]);
      setInsights([]);
      setMemories([]);
      return;
    }
    api.conversations(selectedDomainId).then((items) => {
      setConversations(items);
      setConversationId((current) => (current && items.some((item) => item.id === current) ? current : (items[0]?.id ?? null)));
    }).catch(() => setConversations([]));
    refreshDomainIntelligence(selectedDomainId).catch(() => undefined);
  }, [selectedDomainId]);

  useEffect(() => {
    const hasPendingTitles = conversations.some((conversation) => conversation.title_status === "pending");
    if (!selectedDomainId || !hasPendingTitles) {
      return undefined;
    }
    const timer = window.setInterval(() => {
      refreshConversations().catch(() => undefined);
    }, 4000);
    return () => window.clearInterval(timer);
  }, [conversations, selectedDomainId]);

  useEffect(() => {
    if (!conversationId) {
      setMessages([]);
      return;
    }
    api.conversation(conversationId).then((conversation) => {
      setMessages(conversation.messages);
    }).catch(() => setMessages([]));
  }, [conversationId]);

  useEffect(() => {
    const container = messageListRef.current;
    if (!container) {
      return;
    }
    container.scrollTop = container.scrollHeight;
  }, [messages, pendingPrompt]);

  async function refreshConversations(nextConversationId = conversationId) {
    if (!selectedDomainId) {
      setConversations([]);
      return;
    }
    const items = await api.conversations(selectedDomainId);
    setConversations(items);
    if (!nextConversationId && items.length > 0) {
      setConversationId(items[0].id);
    }
  }

  async function refreshDomainIntelligence(domainId = selectedDomainId) {
    if (!domainId) {
      return;
    }
    const [nextPrompts, nextInsights, nextMemories] = await Promise.all([
      api.starterPrompts(domainId).catch(() => []),
      api.domainInsights(domainId).catch(() => []),
      api.memories(domainId).catch(() => [])
    ]);
    setStarterPrompts(nextPrompts);
    setInsights(nextInsights);
    setMemories(nextMemories);
  }

  function startNewConversation() {
    setConversationId(null);
    setMessages([]);
    setDraft("");
  }

  async function renameConversation(targetConversationId) {
    const conversation = conversations.find((item) => item.id === targetConversationId);
    if (!conversation) {
      return;
    }
    const nextTitle = window.prompt("Rename conversation", conversation.title);
    if (!nextTitle || !nextTitle.trim()) {
      return;
    }
    await api.renameConversation(targetConversationId, nextTitle.trim());
    await refreshConversations(targetConversationId);
  }

  async function sendMessage() {
    if (!draft.trim() || pendingPrompt) {
      return;
    }
    const nextDraft = draft;
    const pendingId = crypto.randomUUID();
    const controller = new AbortController();
    requestControllerRef.current = controller;
    setMessages((current) => [
      ...current.slice(-24),
      { id: crypto.randomUUID(), role: "user", content: nextDraft, citations: [] },
      { id: pendingId, role: "assistant", content: "", citations: [], pending: true }
    ]);
    setPendingPrompt(nextDraft);
    setDraft("");

    try {
      const response = await api.sendMessage({
        conversation_id: conversationId,
        domain_id: selectedDomainId,
        content: nextDraft,
        retrieval_mode: "hybrid",
        scope_mode: "single_domain",
        scoped_domain_ids: scopedDomainIds
      }, { signal: controller.signal });

      setConversationId(response.conversation_id);
      const refreshedConversation = await api.conversation(response.conversation_id);
      setMessages(refreshedConversation.messages);
      await refreshConversations(response.conversation_id);
      await refreshDomainIntelligence();
    } catch (error) {
      if (error?.name === "AbortError") {
        setMessages((current) => current.map((message) => (
          message.id === pendingId
            ? {
                id: pendingId,
                role: "assistant",
                content: "This message was cancelled.",
                citations: [],
                cancelled: true
              }
            : message
        )));
        return;
      }
      setMessages((current) => current.map((message) => (
        message.id === pendingId
          ? {
              id: pendingId,
              role: "assistant",
              content: "The request failed. Retry when ready.",
              citations: [],
              failed: true,
              retryContent: nextDraft
            }
          : message
      )));
    } finally {
      requestControllerRef.current = null;
      setPendingPrompt(null);
    }
  }

  function retryMessage(content) {
    setDraft(content);
  }

  function usePrompt(prompt) {
    setDraft(prompt);
  }

  async function addMemory() {
    if (!selectedDomainId || !memoryDraft.trim()) {
      return;
    }
    await api.createMemory(selectedDomainId, { text: memoryDraft.trim(), rank_score: 0.7, enabled: true });
    setMemoryDraft("");
    await refreshDomainIntelligence();
  }

  async function toggleMemory(memory) {
    await api.updateMemory(memory.id, { enabled: !memory.enabled });
    await refreshDomainIntelligence();
  }

  async function removeMemory(memoryId) {
    await api.deleteMemory(memoryId);
    await refreshDomainIntelligence();
  }

  function cancelMessage() {
    requestControllerRef.current?.abort();
  }

  function handleComposerKeyDown(event) {
    if (event.key !== "Enter") {
      return;
    }
    if (!(event.metaKey || event.ctrlKey)) {
      return;
    }
    event.preventDefault();
    if (pendingPrompt) {
      cancelMessage();
      return;
    }
    if (draft.trim() && selectedDomainId) {
      sendMessage();
    }
  }

  async function copyMessage(messageId, content) {
    if (!content) {
      return;
    }
    try {
      await navigator.clipboard.writeText(content);
      setCopiedMessageId(messageId);
      window.setTimeout(() => {
        setCopiedMessageId((current) => (current === messageId ? null : current));
      }, 1600);
    } catch {
      setCopiedMessageId(null);
    }
  }

  return (
    <section className="workspace-page chat-page">
      <div className="chat-shell">
        <div className="chat-header">
          <div>
            <span className="eyebrow">Chat</span>
            <h1>{currentConversation?.title || "New conversation"}</h1>
            <p>{selectedDomain ? `Grounded in ${selectedDomain.name}.` : "Select a domain to begin chatting."}</p>
          </div>
          <div className="chat-header-actions">
            <select
              value={conversationId ?? ""}
              onChange={(event) => setConversationId(event.target.value ? Number(event.target.value) : null)}
              disabled={conversations.length === 0}
            >
              <option value="">Recent conversations</option>
              {conversations.map((conversation) => (
                <option key={conversation.id} value={conversation.id}>
                  {conversation.title}
                </option>
              ))}
            </select>
            <button type="button" className="secondary-button compact" onClick={startNewConversation}>
              <Plus size={15} /> New chat
            </button>
            <button
              type="button"
              className="secondary-button compact"
              disabled={!conversationId}
              onClick={() => renameConversation(conversationId)}
            >
              <Edit3 size={15} /> Rename
            </button>
            <button type="button" className="secondary-button compact" onClick={() => setMemoryDrawerOpen(true)}>
              <Brain size={15} /> Memories <span className="button-count">{activeMemoryCount}</span>
            </button>
          </div>
        </div>

        <div className="message-list" ref={messageListRef}>
          <div className="message-stack">
            {messages.length === 0 && starterPrompts.length > 0 ? (
              <div className="starter-prompt-grid">
                {starterPrompts.map((item) => (
                  <button key={item.label} type="button" className="starter-prompt" onClick={() => usePrompt(item.prompt)}>
                    <strong>{item.label}</strong>
                    <span>{item.prompt}</span>
                  </button>
                ))}
              </div>
            ) : null}
            {messages.length === 0 && insights.length > 0 ? (
              <div className="insight-grid">
                {insights.slice(0, 4).map((insight) => (
                  <div key={`${insight.kind}-${insight.title}`} className="insight-card">
                    <span className="insight-kind">{insight.kind}</span>
                    <strong>{insight.title}</strong>
                    <p>{insight.detail}</p>
                    {insight.citation_doc_ids?.length ? (
                      <small>{insight.citation_doc_ids.slice(0, 3).join(", ")}</small>
                    ) : null}
                  </div>
                ))}
              </div>
            ) : null}
            {messages.length > 0 ? (
              messages.map((message) => {
                const visibleCitations = uniqueCitationsFromMessage(message);
                return (
                  <div key={message.id} className={`bubble ${message.role} ${message.pending ? "pending" : ""} ${message.failed ? "failed" : ""} ${message.cancelled ? "cancelled" : ""}`}>
                    {!message.pending ? (
                      <button
                        type="button"
                        className="bubble-copy-button"
                        onClick={() => copyMessage(message.id, message.content)}
                        title="Copy message"
                        aria-label="Copy message"
                      >
                        {copiedMessageId === message.id ? <Check size={15} /> : <Copy size={15} />}
                      </button>
                    ) : null}
                    {message.pending ? (
                      <div className="typing-indicator" aria-label="Waiting for response">
                        <span />
                        <span />
                        <span />
                      </div>
                    ) : (
                      <MarkdownMessage content={message.content} />
                    )}
                    {visibleCitations.length ? (
                      <div className="bubble-citations">
                        {visibleCitations.map((citation) => (
                          <button
                            key={citation.document_id}
                            className="citation-pill-link"
                            title={`${citation.title} (${citation.filename})`}
                            onClick={() => window.open(api.documentDownloadUrl(citation.document_id), "_blank", "noopener,noreferrer")}
                          >
                            {citation.filename}
                          </button>
                        ))}
                      </div>
                    ) : null}
                    {message.failed ? (
                      <button type="button" className="secondary-button compact" onClick={() => retryMessage(message.retryContent)}>
                        <RotateCcw size={15} /> Retry
                      </button>
                    ) : null}
                  </div>
                );
              })
            ) : (
              <div className="empty-subsection">Start a new conversation to ask grounded questions about the selected domain.</div>
            )}
          </div>
        </div>

        <div className="chat-composer">
          <div className="composer-context">
            <span className="scope-pill">{selectedDomain?.name || "No domain selected"}</span>
            <button type="button" className="text-icon-button" onClick={() => setMemoryDrawerOpen(true)}>
              <Brain size={15} /> {activeMemoryCount} active memories
            </button>
            <span className="composer-shortcut-hint">
              {shortcutLabel} {pendingPrompt ? "to stop" : "to send"}
            </span>
          </div>
          <div className="composer-input-shell">
            <textarea
              rows={3}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={handleComposerKeyDown}
              placeholder="Ask a question"
              className="composer-textarea"
              style={{ maxHeight: "180px" }}
            />
            <button
              type="button"
              className={`send-icon-button ${pendingPrompt ? "stop" : ""}`}
              onClick={pendingPrompt ? cancelMessage : sendMessage}
              disabled={!selectedDomainId || (!pendingPrompt && !draft.trim())}
              aria-label={pendingPrompt ? "Cancel message" : draft.trim() ? "Send message" : "Send disabled"}
            >
              {pendingPrompt ? <Square size={17} /> : <Send size={17} />}
            </button>
          </div>
        </div>
      </div>

      {memoryDrawerOpen ? (
        <div className="drawer-backdrop" role="presentation">
          <aside className="side-drawer memory-drawer" aria-label="Memory management">
            <div className="drawer-header">
              <div>
                <span className="eyebrow">Chat Control Panel</span>
                <h2>Memories</h2>
                <p>{activeMemoryCount} active in {selectedDomain?.name ?? "this domain"}</p>
              </div>
              <button type="button" className="icon-button" onClick={() => setMemoryDrawerOpen(false)} aria-label="Close memories">
                <X size={18} />
              </button>
            </div>
            <div className="memory-add-panel">
              <input
                value={memoryDraft}
                onChange={(event) => setMemoryDraft(event.target.value)}
                placeholder="Add a memory"
                disabled={!selectedDomainId}
              />
              <button type="button" className="primary-button compact" onClick={addMemory} disabled={!selectedDomainId || !memoryDraft.trim()}>
                <Plus size={15} /> Add
              </button>
            </div>
            <div className="memory-control-list">
              {memories.map((memory) => (
                <article key={memory.id} className={`memory-control-row ${memory.enabled ? "" : "disabled"}`}>
                  <button type="button" className="toggle-pill" onClick={() => toggleMemory(memory)}>
                    {memory.enabled ? "On" : "Off"}
                  </button>
                  <div>
                    <p>{memory.text}</p>
                    <small>Rank {memory.rank_score.toFixed(2)}</small>
                  </div>
                  <button type="button" className="danger-pill icon-only" onClick={() => removeMemory(memory.id)} aria-label="Delete memory">
                    <Trash2 size={15} />
                  </button>
                </article>
              ))}
              {!memories.length ? <div className="empty-subsection">No memories saved for this domain.</div> : null}
            </div>
          </aside>
        </div>
      ) : null}
    </section>
  );
}
