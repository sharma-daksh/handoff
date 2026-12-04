
import { useEffect, useRef, useState } from "react";
import "./App.css";

const API_URL = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

const STAGES = [
  { id: "planning", label: "Plan" },
  { id: "architecting", label: "Architecture" },
  { id: "building", label: "Build" },
  { id: "reviewing", label: "Review" },
  { id: "testing", label: "Test" },
  { id: "packaging", label: "Delivery" },
];

const suggestions = [
  {
    icon: "code",
    title: "Build a REST API",
    description: "Backend, database and authentication",
    prompt:
      "Build a REST API using FastAPI and SQLite. Include user authentication, database models, CRUD operations, input validation and API documentation.",
  },
  {
    icon: "layout",
    title: "Create a dashboard",
    description: "A clean interface with useful data views",
    prompt:
      "Build a responsive web dashboard with a FastAPI backend, React frontend, user authentication and a database. Include useful data views and CRUD functionality.",
  },
  {
    icon: "layers",
    title: "Build a full-stack application",
    description: "Frontend, backend and database together",
    prompt:
      "Build a full-stack web application with React, Vite, FastAPI and SQLite. Use a modular architecture, authentication, CRUD operations and clear setup instructions.",
  },
];

function Icon({ name, size = 20 }) {
  const paths = {
    arrow: <><path d="M12 19V5" /><path d="m5 12 7-7 7 7" /></>,
    arrowLeft: <><path d="m15 18-6-6 6-6" /><path d="M9 12h12" /></>,
    code: <><path d="m8 17-5-5 5-5" /><path d="m16 7 5 5-5 5" /><path d="m14 4-4 16" /></>,
    layout: <><rect x="3" y="3" width="18" height="18" rx="2" /><path d="M9 3v18M9 9h12" /></>,
    layers: <><path d="m12 3 9 5-9 5-9-5 9-5Z" /><path d="m3 12 9 5 9-5M3 16l9 5 9-5" /></>,
    plus: <><path d="M12 5v14M5 12h14" /></>,
    check: <><path d="m5 12 4 4L19 6" /></>,
    folder: <><path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z" /></>,
    file: <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" /><path d="M14 2v6h6M8 13h8M8 17h8" /></>,
    terminal: <><path d="m4 17 6-5-6-5" /><path d="M12 19h8" /></>,
    download: <><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><path d="m7 10 5 5 5-5M12 15V3" /></>,
    clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>,
    refresh: <><path d="M20 7v5h-5" /><path d="M4 17v-5h5" /><path d="M5.6 9a7 7 0 0 1 11.6-2L20 12M4 12l2.8 5a7 7 0 0 0 11.6-2" /></>,
    shield: <><path d="M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11Z" /><path d="m9 12 2 2 4-4" /></>,
    alert: <><path d="M12 3 2.8 19a1.5 1.5 0 0 0 1.3 2.2h15.8a1.5 1.5 0 0 0 1.3-2.2L12 3Z" /><path d="M12 9v4M12 17h.01" /></>,
    close: <><path d="m18 6-12 12M6 6l12 12" /></>,
    chevron: <path d="m9 18 6-6-6-6" />,
    external: <><path d="M14 3h7v7" /><path d="M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" /></>,
  };

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[name]}
    </svg>
  );
}

function BrandMark() {
  return (
    <svg
      viewBox="0 0 40 40"
      className="brand-mark"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-label="HANDOFF"
      role="img"
    >
      <path
        d="M7 11H24L31 18M31 18V11M31 18H24"
        stroke="currentColor"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M33 29H16L9 22M9 22V29M9 22H16"
        stroke="currentColor"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function getStageLabel(stage) {
  const labels = {
    queued: "Queued",
    planning: "Planning",
    architecting: "Designing architecture",
    building: "Building project",
    reviewing: "Reviewing code",
    testing: "Running tests",
    packaging: "Preparing delivery",
    completed: "Completed",
    failed: "Stopped",
  };

  return labels[stage] || "Working";
}

function StatusMark({ status }) {
  if (status === "completed") {
    return <span className="status-mark status-done"><Icon name="check" size={13} /></span>;
  }

  if (status === "failed") {
    return <span className="status-mark status-failed"><Icon name="close" size={13} /></span>;
  }

  if (status === "running" || status === "queued") {
    return <span className="status-mark status-running" />;
  }

  return <span className="status-mark status-idle" />;
}

function App() {
  const [requirement, setRequirement] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [notice, setNotice] = useState(null);
  const [screen, setScreen] = useState("home");

  const [activeJobId, setActiveJobId] = useState(null);
  const [job, setJob] = useState(null);
  const [workspaceError, setWorkspaceError] = useState("");

  const [files, setFiles] = useState([]);
  const [selectedFile, setSelectedFile] = useState("");
  const [fileContent, setFileContent] = useState(null);
  const [fileLoading, setFileLoading] = useState(false);
  const [activeTab, setActiveTab] = useState("files");

  const textareaRef = useRef(null);
  const logRef = useRef(null);

  function selectSuggestion(prompt) {
    setRequirement(prompt);
    setNotice(null);
    textareaRef.current?.focus();
  }

  async function handleSubmit(event) {
    event.preventDefault();

    const trimmed = requirement.trim();
    if (!trimmed || submitting) return;

    setSubmitting(true);
    setNotice(null);
    setWorkspaceError("");

    try {
      const response = await fetch(`${API_URL}/api/projects`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ requirement: trimmed }),
      });

      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        throw new Error(data.detail || `Request failed (${response.status})`);
      }

      setActiveJobId(data.job_id);
      setJob({
        job_id: data.job_id,
        status: data.status || "queued",
        stage: "queued",
        progress: 0,
        requirement: trimmed,
        logs: [],
        result: null,
      });
      setFiles([]);
      setSelectedFile("");
      setFileContent(null);
      setActiveTab("files");
      setRequirement("");
      setScreen("workspace");
    } catch (error) {
      setNotice({
        type: "error",
        text:
          error.message === "Failed to fetch"
            ? "HANDOFF server is not reachable. Start the backend and try again."
            : error.message,
      });
    } finally {
      setSubmitting(false);
    }
  }

  function handleKeyDown(event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  // Poll the current job while it is running.
  useEffect(() => {
    if (!activeJobId) return undefined;

    let cancelled = false;
    let timeoutId;

    async function pollJob() {
      try {
        const response = await fetch(`${API_URL}/api/jobs/${activeJobId}`);

        if (!response.ok) {
          throw new Error(`Could not retrieve job (${response.status}).`);
        }

        const data = await response.json();

        if (cancelled) return;

        setJob(data);
        setWorkspaceError("");

        if (!["completed", "failed"].includes(data.status)) {
          timeoutId = setTimeout(pollJob, 1600);
        }
      } catch (error) {
        if (!cancelled) {
          setWorkspaceError(error.message);
          timeoutId = setTimeout(pollJob, 3000);
        }
      }
    }

    pollJob();

    return () => {
      cancelled = true;
      clearTimeout(timeoutId);
    };
  }, [activeJobId]);

  // Load project files when the backend makes the project directory available.
  useEffect(() => {
    if (!activeJobId || !job?.project_path) return undefined;

    let cancelled = false;

    async function loadFiles() {
      try {
        const response = await fetch(
          `${API_URL}/api/jobs/${activeJobId}/files`
        );

        if (!response.ok) {
          throw new Error("Could not load project files.");
        }

        const data = await response.json();

        if (cancelled) return;

        setFiles(data.files || []);

        setSelectedFile((current) => {
          if (current && (data.files || []).some((file) => file.path === current)) {
            return current;
          }

          return data.files?.[0]?.path || "";
        });
      } catch (error) {
        if (!cancelled) setWorkspaceError(error.message);
      }
    }

    loadFiles();

    return () => {
      cancelled = true;
    };
  }, [activeJobId, job?.project_path]);

  // Load the selected source file.
  useEffect(() => {
    if (!activeJobId || !selectedFile) {
      setFileContent(null);
      return undefined;
    }

    let cancelled = false;

    async function loadFile() {
      setFileLoading(true);

      try {
        const encodedPath = selectedFile
          .split("/")
          .map(encodeURIComponent)
          .join("/");

        const response = await fetch(
          `${API_URL}/api/jobs/${activeJobId}/files/${encodedPath}`
        );

        const data = await response.json();

        if (!response.ok) {
          throw new Error(data.detail || "Could not read file.");
        }

        if (!cancelled) setFileContent(data);
      } catch (error) {
        if (!cancelled) {
          setFileContent({
            path: selectedFile,
            content: `Unable to load file: ${error.message}`,
          });
        }
      } finally {
        if (!cancelled) setFileLoading(false);
      }
    }

    loadFile();

    return () => {
      cancelled = true;
    };
  }, [activeJobId, selectedFile]);

  // Keep the newest execution messages visible.
  useEffect(() => {
    if (logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight;
    }
  }, [job?.logs?.length]);

  function startNewProject() {
    setScreen("home");
    setNotice(null);
    setRequirement("");
  }

  const isRunning = job && ["queued", "running"].includes(job.status);
  const isCompleted = job?.status === "completed";
  const isFailed = job?.status === "failed";

  const result = job?.result || {};
  const review = result.review || null;
  const tests = result.tests || null;

  const projectName = job?.project_path
    ? job.project_path.split(/[\\/]/).filter(Boolean).pop()
    : "Project workspace";

  const currentStageIndex = STAGES.findIndex(
    (stage) => stage.id === job?.stage
  );

  const logs = job?.logs || [];

  const latestReviewIssues = review?.issues || [];
  const testResults = tests?.results || [];

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" onClick={(event) => {
          event.preventDefault();
          startNewProject();
        }} aria-label="HANDOFF home">
          <BrandMark />
          <span>HANDOFF</span>
        </a>

        {screen === "home" ? (
          <div className="topbar-right">
            <span className="workspace-label">DESKTOP WORKSPACE</span>
            <span className="topbar-divider" />
            <span className="workspace-caption">Local</span>
          </div>
        ) : (
          <div className="workspace-top-actions">
            <span className="workspace-project-name">{projectName}</span>
            <span className="topbar-divider" />
            <button className="text-button" onClick={startNewProject}>
              <Icon name="plus" size={16} />
              New project
            </button>
          </div>
        )}
      </header>

      {screen === "home" ? (
        <>
          <main className="home-main">
            <section className="hero">
              <div className="hero-heading">
                <h1>
                  What's on the agenda <span>today?</span>
                </h1>
                <p>Start with an idea. Shape it into something real.</p>
              </div>

              <form className="composer" onSubmit={handleSubmit}>
                <textarea
                  ref={textareaRef}
                  value={requirement}
                  onChange={(event) => setRequirement(event.target.value)}
                  onKeyDown={handleKeyDown}
                  placeholder="Describe what you want to build..."
                  rows={3}
                  maxLength={20000}
                  aria-label="Project requirements"
                />

                <div className="composer-footer">
                  <span className="composer-hint">
                    <kbd>Enter</kbd> to submit
                    <span className="hint-separator">·</span>
                    <kbd>Shift + Enter</kbd> for a new line
                  </span>

                  <div className="composer-actions">
                    <span className="character-count">
                      {requirement.length.toLocaleString()} / 20,000
                    </span>

                    <button
                      className="submit-button"
                      type="submit"
                      disabled={!requirement.trim() || submitting}
                      aria-label="Start project"
                      title="Start project"
                    >
                      {submitting ? (
                        <span className="button-spinner" />
                      ) : (
                        <Icon name="arrow" size={21} />
                      )}
                    </button>
                  </div>
                </div>
              </form>

              {notice && (
                <div className={`notice notice-${notice.type}`} role="status">
                  {notice.type === "success" && <Icon name="check" size={17} />}
                  <span>{notice.text}</span>
                </div>
              )}

              <div className="suggestions">
                <div className="suggestions-label">A PLACE TO START</div>

                {suggestions.map((item) => (
                  <button
                    className="suggestion-row"
                    type="button"
                    key={item.title}
                    onClick={() => selectSuggestion(item.prompt)}
                  >
                    <span className="suggestion-icon">
                      <Icon name={item.icon} size={19} />
                    </span>

                    <span className="suggestion-copy">
                      <span className="suggestion-title">{item.title}</span>
                      <span className="suggestion-description">
                        {item.description}
                      </span>
                    </span>

                    <span className="suggestion-arrow">↗</span>
                  </button>
                ))}
              </div>
            </section>
          </main>

          <footer className="page-footer">
            <span>HANDOFF</span>
            <span className="footer-dot" />
            <span>Your workspace, your projects.</span>
          </footer>
        </>
      ) : (
        <main className="workspace-main">
          <section className="workspace-heading">
            <div>
              <button className="back-link" onClick={startNewProject}>
                <Icon name="arrowLeft" size={16} />
                Back to workspace
              </button>

              <h1>{projectName}</h1>
              <p>{job?.requirement}</p>
            </div>

            <div className="workspace-heading-status">
              <span className={`run-status-dot ${isRunning ? "is-running" : isCompleted ? "is-completed" : "is-failed"}`} />
              <span>{isRunning ? "In progress" : isCompleted ? "Completed" : isFailed ? "Needs attention" : "Preparing"}</span>
            </div>
          </section>

          <section className="execution-overview">
            <div className="execution-overview-top">
              <div>
                <span className="eyebrow">PROJECT EXECUTION</span>
                <h2>{getStageLabel(job?.stage)}</h2>
              </div>

              <div className="progress-number">
                {job?.progress ?? 0}<span>%</span>
              </div>
            </div>

            <div
              className="progress-track"
              role="progressbar"
              aria-valuenow={job?.progress ?? 0}
              aria-valuemin="0"
              aria-valuemax="100"
            >
              <div
                className="progress-fill"
                style={{ width: `${job?.progress ?? 0}%` }}
              />
            </div>

            <div className="pipeline-stages">
              {STAGES.map((stage, index) => {
                const done = isCompleted || (
                  currentStageIndex >= 0 && index < currentStageIndex
                );
                const current = !isCompleted && !isFailed && index === currentStageIndex;

                return (
                  <div
                    className={`pipeline-stage ${done ? "stage-done" : ""} ${current ? "stage-current" : ""}`}
                    key={stage.id}
                  >
                    <span className="pipeline-stage-icon">
                      {done ? <Icon name="check" size={13} /> : String(index + 1).padStart(2, "0")}
                    </span>
                    <span>{stage.label}</span>
                  </div>
                );
              })}
            </div>
          </section>

          {workspaceError && (
            <div className="workspace-error" role="status">
              <Icon name="alert" size={16} />
              <span>{workspaceError}</span>
            </div>
          )}

          <section className="workspace-grid">
            <aside className="workspace-panel file-panel">
              <div className="panel-heading">
                <div>
                  <span className="eyebrow">PROJECT</span>
                  <h3>Files</h3>
                </div>
                <span className="panel-count">{files.length}</span>
              </div>

              {files.length > 0 ? (
                <div className="file-list">
                  {files.map((file) => {
                    const fileName = file.path.split("/").pop();

                    return (
                      <button
                        key={file.path}
                        className={`file-row ${selectedFile === file.path ? "file-selected" : ""}`}
                        onClick={() => {
                          setSelectedFile(file.path);
                          setActiveTab("files");
                        }}
                      >
                        <Icon name="file" size={15} />
                        <span className="file-name">{fileName}</span>
                        <span className="file-size">{formatSize(file.size)}</span>
                      </button>
                    );
                  })}
                </div>
              ) : (
                <div className="empty-panel">
                  <Icon name="folder" size={23} />
                  <p>{isRunning ? "Files will appear as the project is prepared." : "No project files available."}</p>
                </div>
              )}

              {job?.project_path && (
                <div className="project-location">
                  <Icon name="folder" size={14} />
                  <span>{projectName}</span>
                </div>
              )}
            </aside>

            <section className="workspace-panel editor-panel">
              <div className="editor-tabs">
                <button
                  className={activeTab === "files" ? "editor-tab active" : "editor-tab"}
                  onClick={() => setActiveTab("files")}
                >
                  <Icon name="code" size={15} /> Source
                </button>
                <button
                  className={activeTab === "review" ? "editor-tab active" : "editor-tab"}
                  onClick={() => setActiveTab("review")}
                >
                  <Icon name="shield" size={15} /> Review
                  {review && (
                    <span className={`tab-count ${review.issues?.length ? "has-issues" : ""}`}>
                      {review.issues?.length ?? 0}
                    </span>
                  )}
                </button>
                <button
                  className={activeTab === "tests" ? "editor-tab active" : "editor-tab"}
                  onClick={() => setActiveTab("tests")}
                >
                  <Icon name="check" size={15} /> Tests
                  {tests && <span className="tab-count">{tests.passed ?? 0}</span>}
                </button>
              </div>

              {activeTab === "files" && (
                <div className="editor-content">
                  {fileLoading ? (
                    <div className="editor-empty">
                      <span className="button-spinner" />
                      <p>Opening file…</p>
                    </div>
                  ) : fileContent ? (
                    <>
                      <div className="file-preview-heading">
                        <div>
                          <Icon name="file" size={16} />
                          <span>{fileContent.path}</span>
                        </div>
                        <span>READ ONLY</span>
                      </div>
                      <pre className="code-preview">
                        <code>{fileContent.content}</code>
                      </pre>
                    </>
                  ) : (
                    <div className="editor-empty">
                      <Icon name={isRunning ? "layers" : "file"} size={28} />
                      <h3>{isRunning ? "Your project is taking shape" : "Select a file to inspect"}</h3>
                      <p>
                        {isRunning
                          ? "Generated source files will be available here when the project is ready."
                          : "Choose a file from the project explorer."}
                      </p>
                    </div>
                  )}
                </div>
              )}

              {activeTab === "review" && (
                <div className="report-content">
                  {review ? (
                    <>
                      <div className="report-summary">
                        <span className={`report-icon ${review.status === "APPROVED" ? "report-good" : "report-bad"}`}>
                          <Icon name={review.status === "APPROVED" ? "check" : "alert"} size={21} />
                        </span>
                        <div>
                          <span className="eyebrow">CODE REVIEW</span>
                          <h3>{review.status || "Review completed"}</h3>
                          <p>{review.summary}</p>
                        </div>
                      </div>

                      {latestReviewIssues.length > 0 ? (
                        <div className="issue-list">
                          {latestReviewIssues.map((issue, index) => (
                            <article className="issue-item" key={`${issue.file}-${index}`}>
                              <div className="issue-title">
                                <span className="issue-severity">{issue.severity}</span>
                                <span>{issue.file}</span>
                              </div>
                              <p>{issue.issue}</p>
                              <span className="issue-fix">{issue.recommendation}</span>
                            </article>
                          ))}
                        </div>
                      ) : (
                        <div className="report-empty">
                          No remaining review issues were reported.
                        </div>
                      )}
                    </>
                  ) : (
                    <div className="editor-empty">
                      <Icon name="shield" size={28} />
                      <h3>Review pending</h3>
                      <p>The review report will appear here after code generation.</p>
                    </div>
                  )}
                </div>
              )}

              {activeTab === "tests" && (
                <div className="report-content">
                  {tests ? (
                    <>
                      <div className="test-stats">
                        <div><strong>{tests.passed ?? 0}</strong><span>Passed</span></div>
                        <div><strong>{tests.failed ?? 0}</strong><span>Failed</span></div>
                        <div><strong>{tests.skipped ?? 0}</strong><span>Skipped</span></div>
                      </div>

                      <div className="test-results-list">
                        {(tests.results || []).map((test, index) => (
                          <article className="test-result-row" key={`${test.name}-${index}`}>
                            <StatusMark status={test.status === "PASSED" ? "completed" : test.status === "FAILED" ? "failed" : "idle"} />
                            <div>
                              <strong>{test.name}</strong>
                              <p>{test.details}</p>
                            </div>
                          </article>
                        ))}
                      </div>

                      {tests.unverified_criteria?.length > 0 && (
                        <div className="unverified-note">
                          {tests.unverified_criteria.length} Planner acceptance criteria have not yet been individually verified.
                        </div>
                      )}
                    </>
                  ) : (
                    <div className="editor-empty">
                      <Icon name="check" size={28} />
                      <h3>Tests pending</h3>
                      <p>Test results will appear here after the review stage.</p>
                    </div>
                  )}
                </div>
              )}
            </section>

            <aside className="workspace-panel activity-panel">
              <div className="panel-heading">
                <div>
                  <span className="eyebrow">EXECUTION</span>
                  <h3>Activity</h3>
                </div>
                <span className={`activity-indicator ${isRunning ? "activity-live" : ""}`} />
              </div>

              <div className="activity-stage-list">
                {STAGES.map((stage, index) => {
                  const done = isCompleted || (
                    currentStageIndex >= 0 && index < currentStageIndex
                  );
                  const current = !isCompleted && !isFailed && index === currentStageIndex;

                  return (
                    <div className="activity-stage" key={stage.id}>
                      <StatusMark status={done ? "completed" : current ? "running" : isFailed && stage.id === job?.stage ? "failed" : "idle"} />
                      <span className={current ? "activity-current" : ""}>{stage.label}</span>
                    </div>
                  );
                })}
              </div>

              <div className="activity-divider" />

              <div className="activity-log-heading">
                <span className="eyebrow">EXECUTION LOG</span>
                <span>{logs.length}</span>
              </div>

              <div className="activity-log" ref={logRef}>
                {logs.length > 0 ? (
                  logs.map((log, index) => (
                    <div className="log-entry" key={`${log.time || "log"}-${index}`}>
                      <span className="log-time">
                        {log.time
                          ? new Date(log.time).toLocaleTimeString([], {
                              hour: "2-digit",
                              minute: "2-digit",
                              second: "2-digit",
                            })
                          : "--:--:--"}
                      </span>
                      <p>{log.message}</p>
                    </div>
                  ))
                ) : (
                  <p className="log-empty">Waiting for execution updates…</p>
                )}
              </div>

              {isCompleted && job?.archive_path && (
                <a
                  className="download-button"
                  href={`${API_URL}/api/jobs/${activeJobId}/download`}
                >
                  <Icon name="download" size={17} />
                  Download project
                </a>
              )}

              {isFailed && (
                <div className="run-failed-note">
                  <Icon name="alert" size={16} />
                  <span>Execution stopped. Check the log for details.</span>
                </div>
              )}
            </aside>
          </section>
        </main>
      )}
    </div>
  );
}

export default App;
