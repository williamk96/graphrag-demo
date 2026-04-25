import { createContext, useContext, useEffect, useMemo, useState } from "react";

import { api } from "../api";

const AppStateContext = createContext(null);

export function AppProvider({ children }) {
  const [domains, setDomains] = useState([]);
  const [selectedDomainId, setSelectedDomainId] = useState(null);
  const [jobs, setJobs] = useState([]);

  async function refreshDomains(preferredDomainId = null) {
    const items = await api.domains();
    setDomains(items);
    if (preferredDomainId) {
      setSelectedDomainId(preferredDomainId);
    } else if (!selectedDomainId && items.length > 0) {
      setSelectedDomainId(items[0].id);
    } else if (selectedDomainId && !items.some((item) => item.id === selectedDomainId) && items.length > 0) {
      setSelectedDomainId(items[0].id);
    }
    return items;
  }

  async function createDomain(slug) {
    const domain = await api.createDomain(slug);
    await refreshDomains(domain.id);
    return domain;
  }

  useEffect(() => {
    refreshDomains().catch(() => undefined);
  }, []);

  async function refreshJobs(domainId = selectedDomainId) {
    if (!domainId) {
      setJobs([]);
      return [];
    }
    const nextJobs = await api.jobs(domainId);
    setJobs(nextJobs);
    return nextJobs;
  }

  useEffect(() => {
    refreshJobs().catch(() => setJobs([]));
  }, [selectedDomainId]);

  useEffect(() => {
    if (!selectedDomainId) {
      return undefined;
    }
    const hasActiveJobs = jobs.some((job) => job.status === "queued" || job.status === "running");
    if (!hasActiveJobs) {
      return undefined;
    }
    const timer = window.setInterval(() => {
      refreshJobs(selectedDomainId).catch(() => undefined);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [jobs, selectedDomainId]);

  const value = useMemo(
    () => ({
      domains,
      refreshDomains,
      createDomain,
      selectedDomainId,
      setSelectedDomainId,
      jobs,
      refreshJobs
    }),
    [domains, selectedDomainId, jobs]
  );

  return <AppStateContext.Provider value={value}>{children}</AppStateContext.Provider>;
}

export function useAppState() {
  return useContext(AppStateContext);
}
