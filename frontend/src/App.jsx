import { Navigate, Route, Routes } from "react-router-dom";

import { AppShell } from "./components/AppShell";
import { ChatPage } from "./pages/ChatPage";
import { LibraryPage } from "./pages/LibraryPage";
import { AppProvider } from "./state/AppState";

export default function App() {
  return (
    <AppProvider>
      <AppShell>
        <Routes>
          <Route path="/" element={<Navigate to="/library" replace />} />
          <Route path="/documents" element={<Navigate to="/library" replace />} />
          <Route path="/pipeline" element={<Navigate to="/library" replace />} />
          <Route path="/library" element={<LibraryPage />} />
          <Route path="/chat" element={<ChatPage />} />
        </Routes>
      </AppShell>
    </AppProvider>
  );
}
