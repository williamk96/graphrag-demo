const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE_URL}${path}`, options);
  if (!response.ok) {
    throw new Error(`Request failed: ${response.status}`);
  }
  return response.json();
}

export const api = {
  health: () => request("/healthz"),
  domains: () => request("/domains"),
  createDomain: (slug) =>
    request("/domains", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slug })
    }),
  updateDomain: (domainId, payload) =>
    request(`/domains/${domainId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }),
  domainOntology: (domainId) => request(`/domains/${domainId}/ontology`),
  updateDomainOntology: (domainId, ontology) =>
    request(`/domains/${domainId}/ontology`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(ontology)
    }),
  documents: (domainId, sort) => request(`/domains/${domainId}/documents?sort=${sort}`),
  domainStats: (domainId) => request(`/domains/${domainId}/stats`),
  starterPrompts: (domainId) => request(`/domains/${domainId}/starter-prompts`),
  domainInsights: (domainId) => request(`/domains/${domainId}/insights`),
  memories: (domainId) => request(`/domains/${domainId}/memories`),
  createMemory: (domainId, payload) =>
    request(`/domains/${domainId}/memories`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }),
  updateMemory: (memoryId, payload) =>
    request(`/memories/${memoryId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }),
  deleteMemory: async (memoryId) => {
    const response = await fetch(`${API_BASE_URL}/memories/${memoryId}`, { method: "DELETE" });
    if (!response.ok) {
      throw new Error(`Delete failed: ${response.status}`);
    }
  },
  jobs: (domainId) => request(`/pipeline/jobs${domainId ? `?domain_id=${domainId}` : ""}`),
  conversations: (domainId) => request(`/conversations${domainId ? `?domain_id=${domainId}` : ""}`),
  conversation: (conversationId, limit = 25) => request(`/conversations/${conversationId}?limit=${limit}`),
  renameConversation: (conversationId, title) =>
    request(`/conversations/${conversationId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title })
    }),
  deleteDocument: async (documentId) => {
    const response = await fetch(`${API_BASE_URL}/documents/${documentId}`, { method: "DELETE" });
    if (!response.ok) {
      throw new Error(`Delete failed: ${response.status}`);
    }
  },
  deleteJob: async (jobId) => {
    const response = await fetch(`${API_BASE_URL}/pipeline/jobs/${jobId}`, { method: "DELETE" });
    if (!response.ok) {
      throw new Error(`Delete failed: ${response.status}`);
    }
  },
  clearFailedJobs: async (domainId) => {
    const path = `/pipeline/jobs?status=failed${domainId ? `&domain_id=${domainId}` : ""}`;
    return request(path, { method: "DELETE" });
  },
  search: (query, domainIds = []) => {
    const params = new URLSearchParams({ q: query });
    domainIds.forEach((id) => params.append("domain_id", id));
    return request(`/search?${params.toString()}`);
  },
  sendMessage: (payload, options = {}) =>
    request("/chat/messages", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: options.signal
    }),
  uploadDocuments: async (domainSlug, files) => {
    const formData = new FormData();
    files.forEach((file) => formData.append("files", file));
    const response = await fetch(`${API_BASE_URL}/domains/${domainSlug}/documents/upload`, {
      method: "POST",
      body: formData
    });
    if (!response.ok) {
      throw new Error(`Upload failed: ${response.status}`);
    }
    return response.json();
  },
  documentDownloadUrl: (documentId) => `${API_BASE_URL}/documents/${documentId}/download`
};
