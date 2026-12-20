import { BrowserRouter as Router, Routes, Route, Navigate } from "react-router-dom";
import { MotionConfig } from "framer-motion";
import AppShell from "./components/AppShell";
import ConfigGateProvider from "./components/ConfigGateProvider";
import SettingsPage from "./components/SettingsPage";
import GuidePage from "./components/GuidePage";
import LinkProcess from "./components/LinkProcess";
import MainApp from "./components/MainApp";
import LibraryPage from "./components/LibraryPage";
import LibraryArticlePage from "./components/LibraryArticlePage";
import LibraryVideoPage from "./components/LibraryVideoPage";
import EditorPage from "./components/EditorPage";

function App() {
  return (
    <Router>
      <MotionConfig reducedMotion="user"><ConfigGateProvider><AppShell><Routes>
        <Route path="/" element={<Navigate to="/guide" replace />} />
        <Route path="/guide" element={<GuidePage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/link" element={<LinkProcess />} />
        <Route path="/upload" element={<MainApp />} />
        <Route path="/processing" element={<MainApp initialView="processing" />} />
        <Route path="/processing/:taskId" element={<MainApp initialView="processing" />} />
        <Route path="/report" element={<MainApp initialView="report" />} />
        <Route path="/report/:taskId" element={<MainApp initialView="report" />} />
        <Route path="/history" element={<MainApp initialView="history" />} />
        <Route path="/library" element={<LibraryPage />} />
        <Route path="/library/video/:videoKey" element={<LibraryVideoPage />} />
        <Route path="/library/article/:docId/:scope" element={<LibraryArticlePage />} />
        <Route path="/editor/:taskId" element={<EditorPage />} />
        <Route path="*" element={<Navigate to="/guide" replace />} />
      </Routes>
      </AppShell></ConfigGateProvider></MotionConfig>
    </Router>
  );
}

export default App;
