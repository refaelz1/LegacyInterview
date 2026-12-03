import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import Editor from "@monaco-editor/react";
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Copy,
  Download,
  Code2,
  FileCode2,
  FlaskConical,
  History,
  KeyRound,
  Link2,
  Lightbulb,
  LoaderCircle,
  LogOut,
  MessageSquareText,
  LogIn,
  ListChecks,
  Play,
  RefreshCw,
  RotateCcw,
  Redo2,
  Send,
  ShieldCheck,
  Share2,
  Sparkles,
  Timer,
  TerminalSquare,
  Upload,
  Undo2,
  UserPlus,
  XCircle,
} from "lucide-react";
import { api, waitForChallenge, waitForJob } from "./api";
import type { ChallengeData, ComprehensionResult, CourseAccessRequest, CourseAccessStatus, DevDiagnosis, HintResult, Identity, InstructorAttempt, InstructorAttemptsPage, InstructorDashboard, ReflectionAnswers, ScoreReviewRequest, SessionInfo, StudentHistory, SubmissionResult, TestResult } from "./api";

type ChatMessage = { role: "user" | "assistant"; content: string; gave_hint?: boolean };
type RoundSettingsDraft = { time_limit_enabled: boolean; timer_minutes: number; hints_per_student: number; visibility: "private" };
type EditorHandle = {
  trigger: (source: string, handlerId: string, payload: null) => void;
  revealLineInCenter: (lineNumber: number) => void;
  setPosition: (position: { lineNumber: number; column: number }) => void;
  focus: () => void;
};

const KEYLESS_ACCESS_STORAGE_PREFIX = "legacy-code-challenge:keyless:";

function FeedbackPanel({ submissionId, instructor = false }: { submissionId: string; instructor?: boolean }) {
  const [feedback, setFeedback] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [saved, setSaved] = useState(false);

  async function load() {
    setLoading(true);
    setError("");
    try {
      const result = await (instructor ? api.instructorFeedback(submissionId) : api.feedback(submissionId));
      setFeedback(result.feedback);
      setDraft(result.feedback ?? "");
      setLoaded(true);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Feedback unavailable"); }
    finally { setLoading(false); }
  }

  useEffect(() => { void load(); }, [submissionId, instructor]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError("");
    setSaved(false);
    try { const result = await api.saveInstructorFeedback(submissionId, draft); setFeedback(result.feedback); setDraft(result.feedback ?? ""); setSaved(true); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Could not save feedback"); }
    finally { setLoading(false); }
  }

  return <section className="feedback-panel" aria-label="Instructor feedback">
    <h3>Instructor feedback</h3>
    {loading && <p role="status">Loading...</p>}
    {error && <div role="alert"><p>{error}</p>{!loaded && <button type="button" className="button button-secondary" onClick={() => void load()}>Retry</button>}</div>}
    {!instructor && !loading && !error && <p style={{ whiteSpace: "pre-wrap" }}>{feedback || "No feedback yet."}</p>}
    {!instructor && loaded && <button type="button" className="button button-secondary" onClick={() => void load()} disabled={loading}><RefreshCw size={15} />Refresh feedback</button>}
    {instructor && loaded && <form onSubmit={save}><label>Feedback<textarea value={draft} onChange={(event) => { setDraft(event.target.value); setSaved(false); }} maxLength={10000} rows={4} required /></label><button type="submit" className="button button-primary" disabled={loading || !draft.trim()}><Check size={15} />Save feedback</button>{saved && <p role="status">Feedback saved.</p>}</form>}
  </section>;
}

function RoundExport({ roundId }: { roundId: string }) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  async function download() {
    setLoading(true);
    setError("");
    try {
      const response = await fetch(`/api/instructor/rounds/${encodeURIComponent(roundId)}/export.csv`, { credentials: "include" });
      if (!response.ok) throw new Error("Could not export round data. Please retry.");
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `round-${roundId}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not export round data"); }
    finally { setLoading(false); }
  }
  return <div><button type="button" className="button button-secondary" onClick={() => void download()} disabled={loading}><Download size={15} />Export CSV</button>{error && <p role="alert">{error}</p>}</div>;
}

function ComprehensionPanel({ submissionId }: { submissionId: string }) {
  const [result, setResult] = useState<ComprehensionResult | null>(null);
  const [answer, setAnswer] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    setError("");
    try {
      const current = await api.comprehension(submissionId);
      setResult(current);
      setAnswer(current.answer ?? "");
    }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Question unavailable. Retry."); }
    finally { setLoading(false); }
  }

  useEffect(() => { void load(); }, [submissionId]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try { setResult(await api.gradeComprehension(submissionId, answer)); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Grading unavailable. Retry."); }
    finally { setLoading(false); }
  }

  if (result?.status === "not_applicable") return null;
  return <section className="results-detail" aria-label="Comprehension question">
    <h2>Comprehension</h2>
    {loading && <p role="status">Loading...</p>}
    {error && <div role="alert"><p>{error}</p><button className="button button-secondary" onClick={() => void load()} disabled={loading}>{result ? "Reload saved answer" : "Retry"}</button></div>}
    {result?.status === "legacy" && <p>This older shared challenge has no comprehension question.</p>}
    {result?.question && <p>{result.question}</p>}
    {result?.status === "completed" && <><p>Grade: {result.grade}/2</p><p>{result.answer}</p></>}
    {result?.status === "pending" && <form onSubmit={submit}><label>Your answer<textarea value={answer} onChange={(event) => setAnswer(event.target.value)} maxLength={4000} rows={3} required /></label><button className="button button-primary" type="submit" disabled={loading || !answer.trim()}>Submit answer</button></form>}
  </section>;
}

function keylessAccessStorageKey(userIdentity: Identity | null | undefined): string | null {
  if (!userIdentity?.provider || !userIdentity.user_id) return null;
  return `${KEYLESS_ACCESS_STORAGE_PREFIX}${encodeURIComponent(userIdentity.provider)}:${encodeURIComponent(userIdentity.user_id)}`;
}

function readKeylessAccessChoice(userIdentity: Identity | null | undefined): boolean {
  const key = keylessAccessStorageKey(userIdentity);
  if (!key || typeof window === "undefined") return false;
  try {
    return window.sessionStorage.getItem(key) === "true";
  } catch {
    return false;
  }
}

function persistKeylessAccessChoice(userIdentity: Identity | null | undefined, allowed: boolean) {
  const key = keylessAccessStorageKey(userIdentity);
  if (!key || typeof window === "undefined") return;
  try {
    if (allowed) window.sessionStorage.setItem(key, "true");
    else window.sessionStorage.removeItem(key);
  } catch {
    // Keep the in-memory choice when browser storage is unavailable.
  }
}

type AppConfig = { hf_oauth: boolean; google_oauth: boolean; dev_login: boolean; dev_diagnostics: boolean; model_key_configured: boolean; course_mode: boolean; approved_repositories: string[] };

function displayDate(value: string | null): string {
  if (!value) return "Unavailable";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Unavailable" : date.toLocaleString();
}

function elapsedTime(attempt: InstructorAttempt): string {
  const start = attempt.started_at ? Date.parse(attempt.started_at) : NaN;
  const end = attempt.submitted_at ? Date.parse(attempt.submitted_at) : attempt.updated_at ? Date.parse(attempt.updated_at) : NaN;
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return "Unavailable";
  const seconds = Math.floor((end - start) / 1000);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return `${hours}h ${minutes}m ${seconds % 60}s`;
}

function testFraction(passed: number | null, total: number | null): string {
  return passed == null || total == null ? "Unavailable" : `${passed}/${total}`;
}

let bodyScrollLockCount = 0;
let previousBodyOverflow = "";
let previousRootOverflow = "";

function useBodyScrollLock(locked: boolean) {
  useEffect(() => {
    if (!locked) return;
    if (bodyScrollLockCount === 0) {
      previousBodyOverflow = document.body.style.overflow;
      previousRootOverflow = document.documentElement.style.overflow;
      document.body.style.overflow = "hidden";
      document.documentElement.style.overflow = "hidden";
    }
    bodyScrollLockCount += 1;

    return () => {
      bodyScrollLockCount = Math.max(0, bodyScrollLockCount - 1);
      if (bodyScrollLockCount === 0) {
        document.body.style.overflow = previousBodyOverflow;
        document.documentElement.style.overflow = previousRootOverflow;
      }
    };
  }, [locked]);
}

function RoundAttempts({ roundId, roundName }: { roundId: string; roundName: string }) {
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState<InstructorAttemptsPage | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const triggerRef = useRef<HTMLButtonElement>(null);
  const backRef = useRef<HTMLButtonElement>(null);
  const windowRef = useRef<HTMLDivElement>(null);

  useBodyScrollLock(open);

  useEffect(() => {
    if (!open) return;
    backRef.current?.focus();
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
      } else if (event.key === "Tab") {
        const focusable = Array.from(windowRef.current?.querySelectorAll<HTMLElement>(
          'button:not([disabled]), summary, [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ) ?? []).filter((element) => element.getClientRects().length > 0);
        if (!focusable.length) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      triggerRef.current?.focus();
    };
  }, [open]);

  async function load(offset: number) {
    setLoading(true);
    setError("");
    try {
      const result = await api.instructorRoundAttempts(roundId, offset);
      setPage((current) => ({ ...result, attempts: offset === 0 ? result.attempts : [...(current?.attempts ?? []), ...result.attempts] }));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load attempts");
    } finally {
      setLoading(false);
    }
  }

  return <div className="round-attempts">
    <button ref={triggerRef} type="button" className="button button-secondary" onClick={() => { setOpen(true); if (!page && !loading) void load(0); }}>
      <History size={15} />View attempts
    </button>
    {open && createPortal(<div ref={windowRef} className="attempt-window" role="dialog" aria-modal="true" aria-labelledby="attempt-window-title">
      <div className="attempt-window-inner">
      <div className="attempt-window-heading"><button ref={backRef} type="button" className="button button-secondary" onClick={() => setOpen(false)}><ArrowLeft size={15} />Back to rounds</button><div><p className="eyebrow">ROUND</p><h2 id="attempt-window-title">{roundName} · Attempts</h2></div></div>
      {page && page.attempts.length > 0 && <AttemptCharts attempts={page.attempts} hasMore={page.has_more} />}
      <div className="attempt-list">
      {page?.attempts.map((attempt) => <details className="attempt-detail" key={attempt.workspace_id}>
        <summary><strong>{attempt.student_name || "Student"}</strong><span>{attempt.status.replaceAll("_", " ")}</span><ChevronDown size={15} /></summary>
        <div className="attempt-content">
          <dl className="attempt-stats">
            <div><dt>Started</dt><dd>{displayDate(attempt.started_at)}</dd></div>
            <div><dt>Last activity</dt><dd>{displayDate(attempt.updated_at)}</dd></div>
            <div><dt>Submitted</dt><dd>{displayDate(attempt.submitted_at)}</dd></div>
            <div><dt>Elapsed from start to {attempt.submitted_at ? "submission" : "last activity"}</dt><dd>{elapsedTime(attempt)}</dd></div>
            <div><dt>Hints used</dt><dd>{attempt.hints_used}</dd></div>
          </dl>
          <section aria-label="Public test runs"><h4>Public test runs</h4>
            {attempt.public_test_runs === null ? <p>History unavailable</p> : <><p>{attempt.public_test_history_complete ? `${attempt.public_test_runs.length} ${attempt.public_test_runs.length === 1 ? "run" : "runs"}` : `Partial history: ${attempt.public_test_runs.length} recorded runs`}</p>{attempt.public_test_runs.map((run, index) => <p key={index}>{displayDate(run.ran_at)}: {run.passed}/{run.total} passed</p>)}</>}
          </section>
          <section aria-label="Attempt chat"><h4>Chat</h4>
            {attempt.chat_log === null ? <p>Chat history unavailable.</p> : attempt.chat_log.length ? attempt.chat_log.map((entry, index) => <div className="attempt-chat-entry" key={index}><p><strong>Student</strong><span>{entry.question}</span></p><p><strong>Code partner{entry.gave_hint ? " · Hint" : ""}</strong><span>{entry.response}</span></p>{entry.hint_summary && <p><strong>Hint summary</strong><span>{entry.hint_summary}</span></p>}</div>) : <p>No chat messages recorded.</p>}
          </section>
          <section aria-label="Attempt submissions"><h4>Submissions</h4>
            {attempt.submissions.length ? attempt.submissions.map((submission, index) => <div className="attempt-submission" key={index}>
              <strong>Submission {index + 1} · {displayDate(submission.submitted_at)}</strong>
              <dl className="attempt-stats">
                <div><dt>Timing</dt><dd>{submission.is_late == null ? "Unavailable" : submission.is_late ? "Late" : "On time"}</dd></div>
                <div><dt>Deadline</dt><dd>{submission.deadline ? displayDate(submission.deadline) : submission.is_late == null ? "Unavailable" : "No time limit"}</dd></div>
                <div><dt>Score</dt><dd>{submission.total_score == null ? "Unavailable" : `${submission.total_score}/100`}</dd></div>
                <div><dt>Comprehension</dt><dd>{submission.comprehension_grade == null ? "Not graded" : `${submission.comprehension_grade}/2`}</dd></div>
                <div><dt>All tests</dt><dd>{testFraction(submission.passed_tests, submission.total_tests)}</dd></div>
                <div><dt>Public tests</dt><dd>{testFraction(submission.public_passed, submission.public_total)}</dd></div>
                <div><dt>Secret tests</dt><dd>{testFraction(submission.secret_passed, submission.secret_total)}</dd></div>
                <div><dt>Outcome</dt><dd>{submission.submission_outcome?.replaceAll("_", " ") || "Unavailable"}</dd></div>
                <div><dt>Confidence</dt><dd>{submission.self_assessment?.confidence ?? "Unavailable"}</dd></div>
              </dl>
              <p><strong>Known limitations</strong><span>{submission.self_assessment?.known_limitations || "Not provided"}</span></p>
              {submission.comprehension_answer && <p><strong>Comprehension answer</strong><span>{submission.comprehension_answer}</span></p>}
              <details className="attempt-diff"><summary>Student diff (before / after)</summary><pre>{submission.student_diff || "No diff available."}</pre></details>
              {submission.submission_id && <FeedbackPanel submissionId={submission.submission_id} instructor />}
            </div>) : <p>No submissions yet.</p>}
          </section>
        </div>
      </details>)}
      {page && !page.attempts.length && !loading && <p>No attempts yet.</p>}
      {loading && <p role="status">Loading attempts...</p>}
      {error && <div className="attempt-error"><p className="notice notice-error" role="alert">{error}</p><button type="button" className="button button-secondary" onClick={() => void load(page?.next_offset ?? 0)} disabled={loading}><RefreshCw size={15} />Retry</button></div>}
      {!loading && !error && page?.has_more && page.next_offset !== null && <button type="button" className="button button-secondary" onClick={() => void load(page.next_offset!)}>Load more attempts</button>}
      </div>
      </div>
    </div>, document.body)}
  </div>;
}

function AttemptCharts({ attempts, hasMore }: { attempts: InstructorAttempt[]; hasMore: boolean }) {
  const scores = attempts.map((attempt) => attempt.submissions[0]?.total_score)
    .filter((score): score is number => typeof score === "number" && Number.isFinite(score) && score >= 0 && score <= 100);
  const ranges = [
    { label: "0–19", minimum: 0, maximum: 20 },
    { label: "20–39", minimum: 20, maximum: 40 },
    { label: "40–59", minimum: 40, maximum: 60 },
    { label: "60–79", minimum: 60, maximum: 80 },
    { label: "80–100", minimum: 80, maximum: 101 },
  ].map((range) => ({ ...range, count: scores.filter((score) => score >= range.minimum && score < range.maximum).length }));
  const maximumCount = Math.max(1, ...ranges.map((range) => range.count));
  const submitted = attempts.filter((attempt) => attempt.status === "submitted").length;
  const inProgress = attempts.filter((attempt) => attempt.status === "in_progress").length;
  const other = attempts.length - submitted - inProgress;

  return <section className="attempt-overview" aria-label="Attempt overview">
    <div className="attempt-overview-header"><div><p className="eyebrow">ROUND OVERVIEW</p><h3>Activity at a glance</h3></div><span>{attempts.length} loaded {attempts.length === 1 ? "attempt" : "attempts"}{hasMore ? " · Partial results" : ""}</span></div>
    <div className="attempt-overview-grid">
      <section className="attempt-chart" aria-label="Attempt status"><h4>Attempt status</h4><div className="attempt-status-bar" aria-hidden="true"><span className="status-submitted" style={{ width: `${submitted / attempts.length * 100}%` }} /><span className="status-progress" style={{ width: `${inProgress / attempts.length * 100}%` }} /><span className="status-other" style={{ width: `${other / attempts.length * 100}%` }} /></div><ul className="attempt-status-legend"><li><span className="status-dot status-submitted" />Submitted <strong>{submitted}</strong></li><li><span className="status-dot status-progress" />In progress <strong>{inProgress}</strong></li>{other > 0 && <li><span className="status-dot status-other" />Other <strong>{other}</strong></li>}</ul></section>
      <section className="attempt-chart" aria-label="Score distribution"><h4>Score distribution</h4>{scores.length ? <><p className="attempt-chart-caption">Latest score per attempt · {scores.length} scored</p><ul className="score-bars">{ranges.map((range) => <li key={range.label}><span>{range.label}</span><div className="score-bar-track" aria-hidden="true"><span style={{ width: `${range.count / maximumCount * 100}%` }} /></div><strong>{range.count}</strong></li>)}</ul></> : <p className="attempt-chart-caption">No scores available.</p>}</section>
    </div>
  </section>;
}

function App() {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [directRoundId, setDirectRoundId] = useState(() => new URLSearchParams(window.location.search).get("round_id")?.trim() || null);
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [page, setPage] = useState<"login" | "setup" | "challenge" | "results">("login");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [progress, setProgress] = useState(0);
  const [challenge, setChallenge] = useState<ChallengeData | null>(null);
  const [selectedFile, setSelectedFile] = useState("");
  const [code, setCode] = useState("");
  const [dirty, setDirty] = useState(false);
  const [testResult, setTestResult] = useState<TestResult | null>(null);
  const [publicTestsView, setPublicTestsView] = useState<Awaited<ReturnType<typeof api.publicTests>> | null>(null);
  const [pendingFunctionJump, setPendingFunctionJump] = useState<string | null>(null);
  const [diffResult, setDiffResult] = useState<{ diff: string; has_changes: boolean } | null>(null);
  const [diffOpen, setDiffOpen] = useState(false);
  const [timerRemaining, setTimerRemaining] = useState<number | null>(null);
  const [hintResult, setHintResult] = useState<HintResult | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [chatOpen, setChatOpen] = useState(false);
  const [submission, setSubmission] = useState<SubmissionResult | null>(null);
  const [studentHistory, setStudentHistory] = useState<StudentHistory | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [topbarSurface, setTopbarSurface] = useState<"history" | "requests" | "rounds" | null>(null);
  const [instructorDashboard, setInstructorDashboard] = useState<InstructorDashboard | null>(null);
  const [roundSettingsDrafts, setRoundSettingsDrafts] = useState<Record<string, RoundSettingsDraft>>({});
  const [editingRoundId, setEditingRoundId] = useState<string | null>(null);
  const [dashboardLoading, setDashboardLoading] = useState(false);
  const [copiedManagedRoundId, setCopiedManagedRoundId] = useState<string | null>(null);
  const [copiedChallengeLinkId, setCopiedChallengeLinkId] = useState<string | null>(null);
  const directRoundJoinStarted = useRef(false);
  const topbarRef = useRef<HTMLElement | null>(null);
  const keyEntryRef = useRef<HTMLFormElement | null>(null);
  const [courseAccess, setCourseAccess] = useState<CourseAccessStatus | null>(null);
  const [courseAccessRequests, setCourseAccessRequests] = useState<CourseAccessRequest[]>([]);
  const [courseAccessLoading, setCourseAccessLoading] = useState(false);
  const [courseAccessError, setCourseAccessError] = useState("");
  const [accessRequestReason, setAccessRequestReason] = useState("");
  const [diagnosis, setDiagnosis] = useState<DevDiagnosis | null>(null);
  const [name, setName] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [keyEntryOpen, setKeyEntryOpen] = useState(false);
  const [continueWithoutModelKey, setContinueWithoutModelKey] = useState(false);
  const [editorReady, setEditorReady] = useState(false);
  const editorRef = useRef<EditorHandle | null>(null);
  const [repoUrl, setRepoUrl] = useState("https://github.com/mahmoud/boltons");
  const [nestingLevel, setNestingLevel] = useState(3);
  const [numBugs, setNumBugs] = useState(1);
  const [refactoring, setRefactoring] = useState(false);
  const [message, setMessage] = useState("");
  const [roundCode, setRoundCode] = useState("");
  const [publishedRound, setPublishedRound] = useState<ChallengeData["published_round"]>(null);
  const [roundQuestion, setRoundQuestion] = useState("");
  const [roundModelAnswer, setRoundModelAnswer] = useState("");
  const [historyComprehension, setHistoryComprehension] = useState<string | null>(null);
  const [roundHintAllowance, setRoundHintAllowance] = useState(5);
  const [roundTimeLimitEnabled, setRoundTimeLimitEnabled] = useState(false);
  const [roundTimerMinutes, setRoundTimerMinutes] = useState(30);
  const [publishDialogOpen, setPublishDialogOpen] = useState(false);
  const [roundCopied, setRoundCopied] = useState(false);
  const [selfConfidence, setSelfConfidence] = useState(3);
  const [knownLimitations, setKnownLimitations] = useState("");
  const [reflectionUnderstanding, setReflectionUnderstanding] = useState(3);
  const [reflectionIndependent, setReflectionIndependent] = useState(3);
  const [reflectionExplanation, setReflectionExplanation] = useState("");
  const [reflectionSaved, setReflectionSaved] = useState(false);
  const hasModelAccess = Boolean(session?.has_model_key || config?.model_key_configured);

  const scoreColor = useMemo(() => {
    if (!submission) return "var(--accent)";
    if (submission.all_passed) return "var(--success)";
    return submission.score >= 50 ? "var(--warning)" : "var(--danger)";
  }, [submission]);
  const hintsUsed = session?.hints_used ?? challenge?.hints_used ?? 0;
  const hintAllowance = challenge?.hints_per_student ?? session?.hints_per_student ?? 5;
  const SetupContainer = page === "setup" ? "main" : "div";
  useBodyScrollLock(Boolean(topbarSurface || publishDialogOpen));

  function formatTestActual(actual: unknown): string {
    if (actual === undefined) return "—";
    if (typeof actual === "object") return JSON.stringify(actual);
    const text = String(actual);
    const diagnostic = text.match(/^(?:str|int|float|bool|list|dict|tuple|NoneType)\b.*?:\s*(.+)$/);
    if (diagnostic) {
      const value = diagnostic[1].trim();
      if (value.length >= 2 && ((value.startsWith("'") && value.endsWith("'")) || (value.startsWith('"') && value.endsWith('"')))) {
        return value.slice(1, -1);
      }
      return value;
    }
    if (text.length >= 2 && ((text.startsWith("'") && text.endsWith("'")) || (text.startsWith('"') && text.endsWith('"')))) {
      return text.slice(1, -1);
    }
    return text;
  }
  const joinedRoundIds = useMemo(
    () => new Set((studentHistory?.attempts ?? []).map((attempt) => attempt.round_id).filter((roundId): roundId is string => Boolean(roundId))),
    [studentHistory],
  );

  useEffect(() => {
    let mounted = true;
    const handleSessionExpired = () => {
      setSession({ authenticated: false });
      setIdentity(null);
      setPage("login");
      setError("Your session expired. Please sign in again; unsaved edits may need to be reapplied.");
    };
    window.addEventListener("app:session-expired", handleSessionExpired);
    const authError = new URLSearchParams(window.location.search).get("auth_error");
    if (authError) {
      const errorMessages: Record<string, string> = {
        cancelled: "Sign-in was cancelled.",
        invalid_state: "The sign-in session expired. Please try again.",
        oauth_failed: "Sign-in could not be completed. Please try again.",
        profile_missing: "The provider did not return a usable profile.",
      };
      setError(errorMessages[authError] || "Sign-in could not be completed. Please try again.");
      window.history.replaceState({}, "", window.location.pathname);
    }
    Promise.all([api.config(), api.session()])
      .then(([nextConfig, nextSession]) => {
        if (!mounted) return;
        setConfig(nextConfig);
        if (nextConfig.course_mode && nextConfig.approved_repositories.length) {
          setRepoUrl(nextConfig.approved_repositories[0]);
        }
        setSession(nextSession);
        const nextIdentity = nextSession.authenticated ? nextSession.identity ?? null : null;
        setIdentity(nextIdentity);
        setContinueWithoutModelKey(readKeylessAccessChoice(nextIdentity));
        preloadSessionLists(nextSession, nextConfig);
        if (nextSession.submission_locked && nextSession.last_submission_result) {
          setSubmission(nextSession.last_submission_result);
          setReflectionSaved(Boolean(nextSession.reflection_saved));
          setPage("results");
        } else {
          setPage(nextSession.authenticated ? (nextSession.workspace_id ? "challenge" : "setup") : "login");
        }
        if (nextSession.authenticated && nextSession.workspace_id && !nextSession.submission_locked) {
          void loadChallenge();
        }
      })
      .catch((cause: unknown) => {
        if (mounted) setError(cause instanceof Error ? cause.message : "Unable to connect to the server");
      });
    return () => {
      mounted = false;
      window.removeEventListener("app:session-expired", handleSessionExpired);
    };
    // Initial session restoration only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!session?.authenticated || !directRoundId || directRoundJoinStarted.current) return;
    directRoundJoinStarted.current = true;
    const url = new URL(window.location.href);
    url.searchParams.delete("round_id");
    window.history.replaceState({}, "", `${url.pathname}${url.search}${url.hash}`);
    setDirectRoundId(null);
    if (session.workspace_id) {
      void api.challenge().then((current) => {
        if (current.challenge_round_id !== directRoundId) {
          setError("You already have an active challenge. Return to challenges before opening another round link.");
        }
      }).catch((cause: unknown) => {
        setError(cause instanceof Error ? cause.message : "Could not check the active challenge before opening this link.");
      });
      return;
    }
    void handleOpenDirectRound(directRoundId);
  }, [directRoundId, session?.authenticated, session?.workspace_id]);

  useEffect(() => {
    if (!topbarSurface && !keyEntryOpen) return;
    const dismissOutside = (event: PointerEvent) => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (topbarRef.current?.contains(target) || keyEntryRef.current?.contains(target)) return;
      if (target instanceof Element && target.closest(".topbar-panel-host, .instructor-rounds-panel, .attempt-window")) return;
      setTopbarSurface(null);
      setKeyEntryOpen(false);
    };
    document.addEventListener("pointerdown", dismissOutside);
    return () => document.removeEventListener("pointerdown", dismissOutside);
  }, [keyEntryOpen, topbarSurface]);

  useEffect(() => {
    if (page !== "challenge" || timerRemaining === null) return;
    const timerId = window.setInterval(() => {
      setTimerRemaining((remaining) => {
        if (remaining === null || remaining <= 1) {
          window.clearInterval(timerId);
          return 0;
        }
        return remaining - 1;
      });
    }, 1000);
    return () => window.clearInterval(timerId);
  }, [page, challenge?.workspace_id, timerRemaining === null]);

  useEffect(() => {
    if (!pendingFunctionJump || !editorReady || selectedFile !== challenge?.target_file) return;
    const escaped = pendingFunctionJump.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const functionLine = code.split("\n").findIndex((line) =>
      new RegExp(`^\\s*(?:async\\s+)?def\\s+${escaped}\\s*\\(`).test(line),
    );
    if (functionLine < 0 || !editorRef.current) {
      setError(`Could not find function ${pendingFunctionJump} in ${selectedFile}.`);
    } else {
      const lineNumber = functionLine + 1;
      editorRef.current.revealLineInCenter(lineNumber);
      editorRef.current.setPosition({ lineNumber, column: 1 });
      editorRef.current.focus();
    }
    setPendingFunctionJump(null);
  }, [pendingFunctionJump, editorReady, selectedFile, challenge?.target_file, code]);

  useEffect(() => {
    if (page !== "challenge" || timerRemaining === null) return;
    let active = true;
    const syncTimer = async () => {
      if (document.visibilityState === "hidden") return;
      try {
        const current = await api.challenge();
        if (active && typeof current.timer_remaining === "number") {
          setTimerRemaining(current.timer_remaining);
        }
      } catch {
        // The operation handler will report authentication or network failures.
      }
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") void syncTimer();
    };
    const intervalId = window.setInterval(() => void syncTimer(), 10000);
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      active = false;
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [page, challenge?.workspace_id, timerRemaining === null]);

  useEffect(() => {
    if (!dirty) return;
    const warnBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warnBeforeUnload);
    return () => window.removeEventListener("beforeunload", warnBeforeUnload);
  }, [dirty]);

  async function loadChallenge() {
    try {
      const current = await api.challenge();
      setChallenge(current);
      setError(current.storage_warning || "");
      setDirty(false);
      setHintResult(null);
      setTestResult(null);
      setPublicTestsView(null);
      setDiffResult(null);
      setDiffOpen(false);
      setDiagnosis(null);
      setSubmission(null);
      setPublishedRound(current.published_round ?? null);
      setRoundCopied(false);
      if (current.storage_warning) setError(current.storage_warning);
      setSelectedFile(current.target_file);
      setCode(current.code);
      setTestResult(current.last_public_test_result ?? null);
      setTimerRemaining(typeof current.timer_remaining === "number" ? current.timer_remaining : null);
      setMessages((current.chat_history ?? []).map((item) => ({
        role: item.role,
        content: item.content,
        gave_hint: item.gave_hint,
      })));
      setChatOpen(false);
      setSession((existing) => existing ? {
        ...existing,
        workspace_id: current.workspace_id,
        hints_used: current.hints_used ?? existing.hints_used,
        hints_per_student: current.hints_per_student ?? (existing.workspace_id === current.workspace_id ? existing.hints_per_student : undefined) ?? 5,
        submission_count: current.submission_count ?? existing.submission_count,
        submission_locked: false,
        submitted_at: null,
        last_submission_result: null,
        reflection_saved: false,
      } : existing);
      setSelfConfidence(3);
      setKnownLimitations("");
      setReflectionUnderstanding(3);
      setReflectionIndependent(3);
      setReflectionExplanation("");
      setReflectionSaved(false);
      setPage("challenge");
    } catch (cause) {
      if (cause instanceof Error && !cause.message.includes("Start a challenge")) setError(cause.message);
    }
  }

  async function handleLogin(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      await api.login(name, apiKey);
      const nextSession = await api.session();
      setSession(nextSession);
      setIdentity(nextSession.identity ?? null);
      setPage("setup");
      if (config) preloadSessionLists(nextSession, config);
      setApiKey("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveModelKey(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      await api.saveModelKey(apiKey);
      const nextSession = await api.session();
      setSession(nextSession);
      setKeyEntryOpen(false);
      persistKeylessAccessChoice(identity, false);
      setContinueWithoutModelKey(false);
      setApiKey("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Key validation failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleLogout() {
    if (dirty && !window.confirm("You have unsaved edits. Sign out and discard them?")) return;
    setBusy(true);
    try {
      await api.logout();
      persistKeylessAccessChoice(identity, false);
      setSession({ authenticated: false });
      setIdentity(null);
      setContinueWithoutModelKey(false);
      setKeyEntryOpen(false);
      setChallenge(null);
      setSubmission(null);
      setDiagnosis(null);
      setMessages([]);
      setTestResult(null);
      setPage("login");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Sign out failed");
    } finally {
      setBusy(false);
    }
  }

  function activateChallenge(created: ChallengeData) {
    setTopbarSurface(null);
    setError(created.storage_warning || "");
    setChallenge(created);
    setSelectedFile(created.target_file);
    setCode(created.code);
    setTimerRemaining(typeof created.timer_remaining === "number" ? created.timer_remaining : null);
    setHintResult(null);
    setMessages([]);
    setChatOpen(false);
    setTestResult(null);
    setPublicTestsView(null);
    setDiffResult(null);
    setDiffOpen(false);
    setSubmission(null);
    setDiagnosis(null);
    setDirty(false);
    setPublishedRound(null);
    setRoundCopied(false);
    setSelfConfidence(3);
    setKnownLimitations("");
    setReflectionUnderstanding(3);
    setReflectionIndependent(3);
    setReflectionSaved(false);
    setReflectionExplanation("");
    setSession((current) => current ? {
      ...current,
      workspace_id: created.workspace_id,
      hints_used: created.hints_used ?? 0,
      hints_per_student: created.hints_per_student ?? 5,
      submission_locked: false,
      submitted_at: null,
      last_submission_result: null,
      reflection_saved: false,
      submission_count: 0,
    } : current);
    setPage("challenge");
  }

  async function handleStartChallenge(event: React.FormEvent) {
    event.preventDefault();
    if (session?.role !== "instructor") return;
    if (!hasModelAccess) {
      setError("A model API key is required to create a challenge. You can still join an existing round.");
      return;
    }
    setError("");
    setBusy(true);
    setProgress(1);
    setStatus("Preparing challenge");
    try {
      const { job_id: jobId } = await api.startChallenge({
        github_url: repoUrl,
        nesting_level: nestingLevel,
        num_bugs: numBugs,
        refactoring_enabled: refactoring,
        debug_mode: false,
        timer_minutes: 0,
      });
      const created = await waitForChallenge(jobId, (_jobStatus, nextProgress, message) => {
        if (typeof nextProgress === "number") setProgress(nextProgress);
        setStatus(message || "Preparing challenge");
      });
      await new Promise((resolve) => window.setTimeout(resolve, 400));
      activateChallenge(created);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Challenge generation failed");
    } finally {
      setBusy(false);
      setStatus("");
      setProgress(0);
    }
  }

  async function handleJoinRound(roundIdOverride?: string) {
    const roundId = (roundIdOverride ?? roundCode).trim();
    if (!roundId) return;
    setError("");
    setBusy(true);
    setProgress(1);
    setStatus("Loading shared challenge");
    try {
      const { job_id: jobId } = await api.startChallenge({ round_id: roundId });
      const created = await waitForChallenge(jobId, (_jobStatus, nextProgress, message) => {
        if (typeof nextProgress === "number") setProgress(nextProgress);
        setStatus(message || "Loading shared challenge");
      });
      await new Promise((resolve) => window.setTimeout(resolve, 400));
      activateChallenge(created);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not join this challenge round");
    } finally {
      setBusy(false);
      setStatus("");
      setProgress(0);
    }
  }

  async function handleOpenDirectRound(roundId: string) {
    try {
      const history = await api.history();
      const resumable = history.attempts.find((attempt) => attempt.round_id === roundId && attempt.resumable);
      if (resumable) {
        await handleResumeAttempt(resumable.workspace_id);
        return;
      }
    } catch {
      // Joining a round can still succeed when history is unavailable.
    }
    await handleJoinRound(roundId);
  }

  async function handlePublishRound() {
    if (session?.role !== "instructor") return;
    setError("");
    setBusy(true);
    try {
      const published = await api.publishChallengeRound({
        time_limit_enabled: roundTimeLimitEnabled,
        timer_minutes: roundTimeLimitEnabled ? roundTimerMinutes : 0,
        hints_per_student: roundHintAllowance,
        visibility: "private",
        comprehension_question: roundQuestion.trim(),
        comprehension_model_answer: roundModelAnswer.trim(),
      });
      setPublishedRound(published);
      if (published.hints_per_student === undefined) setError("The server did not confirm the hint allowance. Update the backend before relying on this setting.");
      setRoundCopied(false);
      setCopiedChallengeLinkId(null);
      setPublishDialogOpen(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not publish this challenge round");
    } finally {
      setBusy(false);
    }
  }

  async function handleCopyChallengeLink(roundId: string) {
    try {
      const url = new URL("/", window.location.origin);
      url.searchParams.set("round_id", roundId);
      await navigator.clipboard.writeText(url.toString());
      setCopiedChallengeLinkId(roundId);
    } catch {
      setError("Clipboard access is unavailable. Copy the challenge link from your browser address bar.");
    }
  }

  async function handleFileChange(filePath: string) {
    setError("");
    if (dirty && !window.confirm("Discard unsaved edits and switch files?")) return false;
    try {
      const file = await api.readFile(filePath);
      setSelectedFile(file.path);
      setCode(file.content);
      setDirty(false);
      setTestResult(null);
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not open file");
      return false;
    }
  }

  async function handleJumpToTestFunction(functionName: string) {
    if (!challenge) return;
    if (selectedFile !== challenge.target_file) {
      const loaded = await handleFileChange(challenge.target_file);
      if (!loaded) return;
    }
    setPendingFunctionJump(functionName);
  }

  async function handleSave() {
    if (!selectedFile) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.saveFile(selectedFile, code);
      if (result?.storage_warning) setError(result.storage_warning);
      setDirty(false);
      setStatus("Saved");
      window.setTimeout(() => setStatus(""), 1800);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save file");
    } finally {
      setBusy(false);
    }
  }

  async function handleBackToChallenges() {
    if (!challenge || !selectedFile) return;
    setBusy(true);
    setStatus("Saving your attempt");
    setError("");
    try {
      const saved = await api.saveFile(selectedFile, code);
      setDirty(false);
      const warning = saved?.storage_warning || "";
      let history = studentHistory ?? { attempts: [], limit: 50 };
      let historyWarning = "";
      try {
        history = await api.history();
      } catch {
        historyWarning = "Your attempt was saved locally, but its history could not be refreshed.";
      }
      const existingAttempt = history.attempts.some((attempt) => attempt.workspace_id === challenge.workspace_id);
      if (!existingAttempt) {
        history = {
          ...history,
          attempts: [{
            workspace_id: challenge.workspace_id,
            started_at: null,
            updated_at: null,
            status: "in_progress",
            hints_used: session?.hints_used ?? challenge.hints_used ?? 0,
            repo_url: challenge.repo_url,
            target_file: challenge.target_file,
            round_id: challenge.challenge_round_id ?? null,
            submission_count: session?.submission_count ?? challenge.submission_count ?? 0,
            reflection_saved: false,
            resumable: true,
            submissions: [],
          }, ...history.attempts],
        };
      }
      setStudentHistory(history);
      setError(warning || historyWarning);
      setTopbarSurface(null);
      setChatOpen(false);
      setPage("setup");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save your challenge before leaving");
    } finally {
      setBusy(false);
      setStatus("");
    }
  }

  async function handleRunAndViewPublicTests() {
    if (!selectedFile) return;
    setBusy(true);
    setError("");
    try {
      const [view, result] = await Promise.all([
        api.publicTests(),
        api.runTests(selectedFile, code),
      ]);
      setPublicTestsView(view);
      if (result.storage_warning) setError(result.storage_warning);
      setTestResult(result);
      setDirty(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not run public tests");
    } finally {
      setBusy(false);
    }
  }

  async function handleShowDiff() {
    if (!selectedFile) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.diff(selectedFile, code);
      setDiffResult(result);
      setDiffOpen(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not calculate diff");
    } finally {
      setBusy(false);
    }
  }

  async function handleShowDiagnosis() {
    setBusy(true);
    setError("");
    try {
      setDiagnosis(await api.diagnosis());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load the diagnosis");
    } finally {
      setBusy(false);
    }
  }

  async function handleReset() {
    if (!challenge || selectedFile !== challenge.target_file) return;
    if (!window.confirm("Reset the target file to the buggy version you received?")) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.reset();
      if (result.storage_warning) setError(result.storage_warning);
      setCode(result.code);
      setDirty(false);
      setTestResult(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not reset the file");
    } finally {
      setBusy(false);
    }
  }

  function handleHintKeyDown(event: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  async function handleSendHint(event: React.FormEvent) {
    event.preventDefault();
    const text = message.trim();
    if (!text || busy) return;
    setMessage("");
    setBusy(true);
    setError("");
    setMessages((current) => [...current, { role: "user", content: text }]);
    try {
      const result = await api.hint(text, selectedFile, code);
      if (result.storage_warning) setError(result.storage_warning);
      setHintResult(result);
      setChallenge((current) => current ? {
        ...current,
        confirmation_pending: result.confirmation_pending,
        hints_per_student: result.hints_per_student ?? current.hints_per_student,
      } : current);
      setMessages((current) => [...current, { role: "assistant", content: result.response, gave_hint: result.gave_hint }]);
      setSession((current) => current ? { ...current, hints_used: result.hints_used } : current);
    } catch (cause) {
      const errorText = cause instanceof Error ? cause.message : "Hint request failed";
      setError(errorText);
      setMessages((current) => [...current, { role: "assistant", content: errorText }]);
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmit() {
    if (!selectedFile) return;
    setBusy(true);
    setStatus("Running deterministic tests");
    setError("");
    try {
      const { job_id: jobId } = await api.submit(selectedFile, code, {
        confidence: selfConfidence,
        known_limitations: knownLimitations,
      });
      const result = await waitForJob<SubmissionResult>(jobId, setStatus);
      setSubmission(result);
      setSession((current) => current ? {
        ...current,
        submission_count: result.submission_count,
        submission_locked: true,
        last_submission_result: result,
        reflection_saved: false,
      } : current);
      setDirty(false);
      setReflectionSaved(false);
      setPage("results");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Submission failed");
    } finally {
      setBusy(false);
      setStatus("");
    }
  }

  async function handleRequestScoreReview() {
    if (!submission || busy) return;
    setBusy(true);
    setError("");
    setStatus("Requesting LLM grade");
    try {
      let result: ScoreReviewRequest = await api.requestScoreReview(submission.submission_id);
      if (result.job_id) result = await waitForJob<ScoreReviewRequest>(result.job_id, setStatus);
      const reviewStatus = result.status === "queued" ? "processing" : result.status;
      setSubmission((current) => current ? {
        ...current,
        score: result.total_score ?? current.score,
        llm_score: result.llm_score ?? current.llm_score,
        llm_review_status: reviewStatus,
        llm_explanation: result.explanation ?? current.llm_explanation,
      } : current);
      setSession((current) => current?.last_submission_result ? {
        ...current,
        last_submission_result: {
          ...current.last_submission_result,
          score: result.total_score ?? current.last_submission_result.score,
          llm_score: result.llm_score ?? current.last_submission_result.llm_score,
          llm_review_status: reviewStatus,
          llm_explanation: result.explanation ?? current.last_submission_result.llm_explanation,
        },
      } : current);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "LLM grading failed");
    } finally {
      setBusy(false);
      setStatus("");
    }
  }

  async function handleSaveReflection(event: React.FormEvent) {
    event.preventDefault();
    if (!submission || reflectionSaved) return;
    setBusy(true);
    setError("");
    try {
      const reflection: ReflectionAnswers = {
        understanding_rating: reflectionUnderstanding,
        independent_fix_rating: reflectionIndependent,
        core_bug_explanation: reflectionExplanation,
      };
      await api.saveReflection(submission.submission_id, reflection);
      setReflectionSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save your reflection");
    } finally {
      setBusy(false);
    }
  }

  async function loadStudentHistorySummary() {
    setHistoryLoading(true);
    try {
      setStudentHistory(await api.history());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load challenge history");
    } finally {
      setHistoryLoading(false);
    }
  }

  async function handleLoadHistory() {
    setTopbarSurface((current) => current === "history" ? null : "history");
  }

  function toggleTopbarSurface(surface: "history" | "requests" | "rounds") {
    setTopbarSurface((current) => current === surface ? null : surface);
  }

  async function handleResumeAttempt(workspaceId: string) {
    if (dirty && !window.confirm("You have unsaved edits. Resume another attempt and discard them?")) return;
    setBusy(true);
    setError("");
    try {
      await api.resume(workspaceId);
      setTopbarSurface(null);
      await loadChallenge();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not resume this attempt");
    } finally {
      setBusy(false);
    }
  }

  async function handleLoadInstructorDashboard() {
    setDashboardLoading(true);
    setError("");
    try {
      const dashboard = await api.instructorDashboard();
      setInstructorDashboard(dashboard);
      setRoundSettingsDrafts((current) => Object.fromEntries(dashboard.rounds.map((round) => [
        round.round_id,
        current[round.round_id] ?? {
          time_limit_enabled: round.timer_minutes > 0,
          timer_minutes: round.timer_minutes || 30,
          hints_per_student: round.hints_per_student ?? 5,
          visibility: "private",
        },
      ])));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load the instructor dashboard");
    } finally {
      setDashboardLoading(false);
    }
  }

  async function handleLoadCourseAccess() {
    setCourseAccessLoading(true);
    setCourseAccessError("");
    try {
      const [nextAccess, nextSession] = await Promise.all([api.courseAccess(), api.session()]);
      setCourseAccess(nextAccess);
      setSession(nextSession);
      if (nextAccess.is_course_admin) {
        setCourseAccessRequests((await api.courseAccessRequests()).requests);
      } else {
        setCourseAccessRequests([]);
      }
    } catch (cause) {
      setCourseAccessError(cause instanceof Error ? cause.message : "Could not load course access status");
    } finally {
      setCourseAccessLoading(false);
    }
  }

  function preloadSessionLists(
    nextSession: SessionInfo,
    nextConfig: Awaited<ReturnType<typeof api.config>>,
  ) {
    if (!nextSession.authenticated) return;
    void loadStudentHistorySummary();
    if (nextSession.role === "instructor") void handleLoadInstructorDashboard();
    if (nextConfig.course_mode || nextSession.is_course_admin) void handleLoadCourseAccess();
  }

  async function handleRequestInstructorAccess() {
    setCourseAccessLoading(true);
    setCourseAccessError("");
    try {
      await api.requestInstructorAccess(accessRequestReason);
      setAccessRequestReason("");
      await handleLoadCourseAccess();
    } catch (cause) {
      setCourseAccessError(cause instanceof Error ? cause.message : "Could not submit the access request");
    } finally {
      setCourseAccessLoading(false);
    }
  }

  async function handleReviewCourseAccessRequest(requestId: string, decision: "approved" | "rejected") {
    setCourseAccessLoading(true);
    setCourseAccessError("");
    try {
      await api.reviewCourseAccessRequest(requestId, decision);
      await handleLoadCourseAccess();
    } catch (cause) {
      setCourseAccessError(cause instanceof Error ? cause.message : "Could not review the access request");
    } finally {
      setCourseAccessLoading(false);
    }
  }

  async function handleRoundTransition(roundId: string, action: "open" | "close") {
    setBusy(true);
    setError("");
    try {
      if (action === "open") await api.openRound(roundId);
      else await api.closeRound(roundId);
      setPublishedRound((current) => current?.round_id === roundId
        ? { ...current, status: action === "open" ? "open" : "closed" }
        : current);
      await handleLoadInstructorDashboard();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not update the challenge round");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveRoundSettings(roundId: string) {
    const settings = roundSettingsDrafts[roundId];
    if (!settings) return;
    setBusy(true);
    setError("");
    try {
      const updated = await api.updateRoundSettings(roundId, settings);
      if (updated.hints_per_student === undefined) setError("The server did not confirm the hint allowance. Update the backend before relying on this setting.");
      setInstructorDashboard((current) => current ? {
        ...current,
        rounds: current.rounds.map((round) => round.round_id === roundId ? {
          ...round,
          timer_minutes: updated.timer_minutes,
          hints_per_student: updated.hints_per_student ?? 5,
          visibility: updated.visibility,
          status: updated.status,
        } : round),
      } : current);
      setRoundSettingsDrafts((current) => ({
        ...current,
        [roundId]: {
          ...settings,
          timer_minutes: updated.timer_minutes || settings.timer_minutes,
          time_limit_enabled: updated.timer_minutes > 0,
          hints_per_student: updated.hints_per_student ?? 5,
        },
      }));
      setPublishedRound((current) => current?.round_id === roundId ? {
        ...current,
        timer_minutes: updated.timer_minutes,
        hints_per_student: updated.hints_per_student,
        visibility: updated.visibility,
        status: updated.status,
      } : current);
      setEditingRoundId(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save challenge settings");
    } finally {
      setBusy(false);
    }
  }

  function renderInstructorRequestsPanel() {
    return (
      <section className="history-panel" aria-label="Instructor requests">
        <div className="panel-heading">
          <div><p className="eyebrow">ACCESS REVIEW</p><h2>Instructor requests</h2></div>
          <div className="managed-rounds-panel-actions">
            <button type="button" className="icon-button panel-refresh-button" onClick={() => void handleLoadCourseAccess()} disabled={courseAccessLoading} aria-label="Refresh instructor requests" title="Refresh instructor requests">
              {courseAccessLoading ? <LoaderCircle className="spin" size={15} /> : <RefreshCw size={15} />}
            </button>
            <button className="icon-button" onClick={() => setTopbarSurface(null)} aria-label="Close instructor requests"><XCircle size={16} /></button>
          </div>
        </div>
        {courseAccessLoading ? <p role="status">Loading instructor requests…</p> : courseAccessError ? <p className="notice notice-error" role="alert">{courseAccessError}</p> : courseAccessRequests.length ? (
          <div className="history-list">
            {courseAccessRequests.map((accessRequest) => (
              <article className="history-entry" key={accessRequest.request_id}>
                <div className="history-entry-heading"><div><strong>{accessRequest.display_name}</strong><span>{accessRequest.auth_provider} · {accessRequest.provider_user_id}</span></div><span className="history-status">Pending</span></div>
                {accessRequest.reason && <small>{accessRequest.reason}</small>}
                <div className="round-divider request-actions"><button className="button button-secondary" onClick={() => void handleReviewCourseAccessRequest(accessRequest.request_id, "approved")} disabled={courseAccessLoading}><Check size={15} />Approve</button><button className="button button-secondary" onClick={() => void handleReviewCourseAccessRequest(accessRequest.request_id, "rejected")} disabled={courseAccessLoading}><XCircle size={15} />Reject</button></div>
              </article>
            ))}
          </div>
        ) : <p>No pending instructor requests.</p>}
      </section>
    );
  }

  function renderHistoryPanel() {
    return (
      <section className="history-panel" aria-label="Challenge history">
        <div className="panel-heading">
          <div><p className="eyebrow">YOUR WORK</p><h2>Challenge history</h2></div>
          <div className="managed-rounds-panel-actions">
            <button type="button" className="icon-button panel-refresh-button" onClick={() => void loadStudentHistorySummary()} disabled={historyLoading} aria-label="Refresh challenge history" title="Refresh challenge history">
              {historyLoading ? <LoaderCircle className="spin" size={15} /> : <RefreshCw size={15} />}
            </button>
            <button className="icon-button" onClick={() => setTopbarSurface(null)} aria-label="Close history"><XCircle size={16} /></button>
          </div>
        </div>
        {historyLoading ? <p role="status">Loading history…</p> : studentHistory?.attempts.length ? (
          <div className="history-list">
            {studentHistory.attempts.map((attempt) => (
              <article className="history-entry" key={attempt.workspace_id}>
                <div className="history-entry-heading">
                  <div><strong>{attempt.repo_url?.split("/").slice(-1)[0] || "Challenge"}</strong><span>{attempt.target_file || "Target unavailable"}</span></div>
                  <span className="history-status">{attempt.status.replaceAll("_", " ")}</span>
                </div>
                <small>{attempt.updated_at ? new Date(attempt.updated_at).toLocaleString() : "Date unavailable"} · {attempt.hints_used} hints</small>
                {attempt.submissions.map((submission) => (
                  <div className="history-submission" key={submission.submission_id}>
                    <span>Submission {submission.attempt_number}</span>
                    <strong>{submission.total_score == null ? "Score unavailable" : `${submission.total_score}/100`}</strong>
                    <FeedbackPanel submissionId={submission.submission_id} />
                    {attempt.round_id && <button className="button button-secondary" onClick={() => setHistoryComprehension(historyComprehension === submission.submission_id ? null : submission.submission_id)}>Comprehension{submission.comprehension_grade != null ? ` ${submission.comprehension_grade}/2` : ""}</button>}
                    {historyComprehension === submission.submission_id && <ComprehensionPanel submissionId={submission.submission_id} />}
                    {submission.is_late != null && <small>{submission.is_late ? "Late" : "On time"}</small>}
                    <small>{submission.passed_tests ?? 0}/{submission.total_tests ?? 0} tests passed</small>
                  </div>
                ))}
                {attempt.resumable && <button className="button button-secondary" onClick={() => void handleResumeAttempt(attempt.workspace_id)} disabled={busy}><History size={15} />Resume attempt</button>}
              </article>
            ))}
          </div>
        ) : <p>No challenge attempts yet.</p>}
      </section>
    );
  }

  if (!config || !session) {
    return <main className="boot-screen"><div className="boot-mark"><Code2 size={22} /></div>{error ? <><div className="notice notice-error" role="alert"><AlertCircle size={17} />{error}</div><button className="button button-secondary" onClick={() => window.location.reload()}>Retry connection</button></> : <p>Loading challenge workspace…</p>}</main>;
  }

  if (!session.authenticated || !identity) {
    return (
      <main className="auth-shell">
        <section className="auth-visual" aria-label="Legacy Code Challenge">
          <div className="brand-lockup"><span className="brand-mark"><Code2 size={21} /></span><span>FIELDNOTES <i>/ CODE LAB</i></span></div>
          <div className="auth-hero-copy">
            <p className="eyebrow">A PRACTICE IN READING SYSTEMS</p>
            <h1>Find the fault.<br /><em>Understand</em> the code.</h1>
            <p className="hero-note">A debugging workshop built around real Python repositories.</p>
          </div>
          <div className="visual-footer"><span>01 — INSPECT</span><span>02 — REASON</span><span>03 — REPAIR</span></div>
          <div className="code-sample" aria-hidden="true"><span>def normalize(value):</span><span>    if value is None:</span><span>        return ""</span><span>    return value.strip()</span></div>
        </section>
        <section className="auth-panel">
          <div className="auth-panel-inner">
            <div className="mobile-brand"><span className="brand-mark"><Code2 size={20} /></span><span>FIELDNOTES / CODE LAB</span></div>
            <p className="eyebrow">STUDENT ACCESS</p>
            <h2>Enter the lab</h2>
            <p className="muted-copy">Sign in to save your challenge progress and submissions.</p>
            {error && <div className="notice notice-error" role="alert"><AlertCircle size={17} />{error}</div>}
            {(config.hf_oauth || config.google_oauth) && <div className="auth-provider-buttons">
              {config.hf_oauth && <a className="button button-primary auth-button" href={directRoundId ? `/auth/login?round_id=${encodeURIComponent(directRoundId)}` : "/auth/login"}><span className="hf-mark">hf</span>Continue with Hugging Face<ChevronRight size={17} /></a>}
              {config.google_oauth && <a className="button button-secondary auth-button google-auth-button" href={directRoundId ? `/auth/google/login?round_id=${encodeURIComponent(directRoundId)}` : "/auth/google/login"}><span className="google-mark" aria-hidden="true">G</span>Continue with Google<ChevronRight size={17} /></a>}
            </div>}
            {config.dev_login ? (
              <form className="stack-form" onSubmit={handleLogin}>
                <label>Display name<input value={name} onChange={(event) => setName(event.target.value)} autoComplete="name" required /></label>
                {!config.model_key_configured && <label>OpenAI or Groq API key<input value={apiKey} onChange={(event) => setApiKey(event.target.value)} type="password" autoComplete="off" required /></label>}
                <button className="button button-primary auth-button" disabled={busy}>{busy ? <LoaderCircle className="spin" size={17} /> : null}Continue<span><ChevronRight size={17} /></span></button>
              </form>
            ) : !config.hf_oauth && !config.google_oauth && <div className="notice"><ShieldCheck size={17} />Sign-in is not configured for this environment.</div>}
            <div className="privacy-note"><ShieldCheck size={16} /><span>Your API key is used for this session only. It is not stored with your submissions.</span></div>
          </div>
          <footer className="auth-footer">LEGACY CODE CHALLENGE <span>•</span> LEARNING BY REPAIR</footer>
        </section>
      </main>
    );
  }

  if (!hasModelAccess && !continueWithoutModelKey) {
    return (
      <main className="key-screen">
        <div className="key-card">
          <div className="brand-mark"><ShieldCheck size={20} /></div>
          <p className="eyebrow">ONE-TIME SESSION SETUP</p>
          <h1>Connect a model key</h1>
          <p className="muted-copy">Add an OpenAI API key for challenge creation, chat, hints, and AI review. It stays in this session and is cleared when you sign out.</p>
          <p className="muted-copy">Without a key, access is very limited: you can only join an existing challenge, run tests, and submit. Challenge creation and all AI features stay disabled. You can connect a key later.</p>
          {error && <div className="notice notice-error" role="alert"><AlertCircle size={17} />{error}</div>}
          <form className="stack-form" onSubmit={handleSaveModelKey}>
            <label>Model API key<input value={apiKey} onChange={(event) => setApiKey(event.target.value)} type="password" autoComplete="off" required /></label>
            <button className="button button-primary" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <ShieldCheck size={16} />}Validate for this session</button>
          </form>
          <button className="text-button" onClick={() => { persistKeylessAccessChoice(identity, true); setContinueWithoutModelKey(true); }}>Continue with limited access</button>
          <button className="text-button" onClick={() => void handleLogout()}>Sign out</button>
        </div>
      </main>
    );
  }

  return (
    <div className="app-shell">
      <header ref={topbarRef} className="topbar">
        <div className="brand-lockup"><span className="brand-mark"><Code2 size={18} /></span><span>FIELDNOTES <i>/ CODE LAB</i></span></div>
        <div className="topbar-context"><span>DEBUGGING WORKSHOP</span>{challenge && <><ChevronRight size={14} /><span className="context-repo">{challenge.repo_url.split("/").slice(-1)[0]}</span></>}</div>
        <div className="user-menu">{session.role === "instructor" && <button className="icon-button" onClick={() => toggleTopbarSurface("rounds")} aria-label="Managed rounds" title="Managed rounds" aria-expanded={topbarSurface === "rounds"}><ListChecks size={17} /></button>}{session.is_course_admin && <button className="icon-button topbar-badge-button" onClick={() => toggleTopbarSurface("requests")} aria-label="Instructor access requests" title="Instructor access requests"><UserPlus size={17} />{courseAccessRequests.length > 0 && <span className="topbar-badge">{courseAccessRequests.length}</span>}</button>}<span className="user-avatar">{(identity.display_name || identity.username).charAt(0).toUpperCase()}</span><span className="user-name">{identity.display_name || identity.username}</span><button className="icon-button" onClick={() => void handleLoadHistory()} aria-label="Challenge history" title="Challenge history"><History size={17} /></button><button className="icon-button" onClick={() => void handleLogout()} aria-label="Sign out" title="Sign out"><LogOut size={17} /></button></div>
      </header>

      {error && <div className="global-notice notice-error" role="alert"><AlertCircle size={17} />{error}<button className="notice-dismiss" onClick={() => setError("")} aria-label="Dismiss"><XCircle size={16} /></button></div>}
      {!hasModelAccess && <div className="keyless-notice notice notice-warning" role="status">
        <span className="keyless-notice-icon"><KeyRound size={18} /></span>
        <div className="keyless-notice-copy">
          <strong>Limited access without a model key</strong>
          <span>You can join existing challenges, run tests and submit. Challenge creation, AI chat, hints and AI review are disabled.</span>
        </div>
        <button className="button button-secondary keyless-connect-button" onClick={() => setKeyEntryOpen((open) => !open)}>
          <KeyRound size={15} />{keyEntryOpen ? "Close" : "Connect model key"}
        </button>
      </div>}
      {keyEntryOpen && !hasModelAccess && <form ref={keyEntryRef} className="key-entry-form stack-form" onSubmit={handleSaveModelKey}><label>OpenAI API key<input value={apiKey} onChange={(event) => setApiKey(event.target.value)} type="password" autoComplete="off" required /></label><div className="key-entry-actions"><button className="button button-primary" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <ShieldCheck size={16} />}Validate and connect</button><button type="button" className="button button-secondary" onClick={() => { setKeyEntryOpen(false); setApiKey(""); }}>Cancel</button></div></form>}

      {topbarSurface && <button type="button" className="topbar-surface-backdrop" aria-label="Close open panel" onClick={() => setTopbarSurface(null)} />}
      {topbarSurface && <div className="topbar-panel-host">
        {topbarSurface === "history" && renderHistoryPanel()}
        {topbarSurface === "requests" && session.is_course_admin && renderInstructorRequestsPanel()}
      </div>}

      {(page === "setup" || (session.role === "instructor" && topbarSurface === "rounds")) && (
        <SetupContainer className={page === "setup" ? "setup-layout" : "managed-rounds-host"}>
          {page === "setup" && <>
          <div className="setup-intro"><p className="eyebrow">NEW DEBUGGING SESSION</p><h1>Choose your challenge.</h1><p>Each run starts from a fresh repository copy. Your work and results stay attached to this session.</p></div>
          {(() => { const resumableAttempt = studentHistory?.attempts.find((attempt) => attempt.resumable && attempt.status === "in_progress"); return resumableAttempt ? <section className="continue-challenge-panel" aria-label="Continue started challenge"><div className="continue-challenge-copy"><p className="eyebrow">IN PROGRESS</p><h2>Continue your challenge</h2><p><strong>{resumableAttempt.target_file || "Challenge workspace"}</strong>{resumableAttempt.repo_url ? ` · ${resumableAttempt.repo_url.replace(/^https?:\/\//, "")}` : ""}</p>{resumableAttempt.hints_used > 0 && <small>{resumableAttempt.hints_used} hints used</small>}</div><button className="button button-primary" onClick={() => void handleResumeAttempt(resumableAttempt.workspace_id)} disabled={busy}><History size={16} />Continue challenge</button></section> : historyLoading ? <p className="continue-challenge-loading" role="status">Checking for an unfinished challenge…</p> : null; })()}
          {config.course_mode && session.role === "student" && <section className="instructor-dashboard course-access-panel"><div className="panel-heading"><div><p className="eyebrow">COURSE ACCESS</p><h2>Instructor access</h2></div><button className="button button-secondary" onClick={() => void handleLoadCourseAccess()} disabled={courseAccessLoading}>{courseAccessLoading ? <LoaderCircle className="spin" size={15} /> : <RefreshCw size={15} />}Refresh access</button></div>{courseAccessError && <p className="notice notice-error" role="alert">{courseAccessError}</p>}{courseAccess?.request?.status === "pending" ? <p role="status">Your instructor access request is pending review.</p> : courseAccess?.request?.status === "approved" ? <p role="status">Your request was approved. Refresh access to activate instructor tools.</p> : <><label>Why do you need instructor access?<textarea value={accessRequestReason} onChange={(event) => setAccessRequestReason(event.target.value)} maxLength={1000} rows={2} placeholder="Optional note for the course administrator." /></label><button className="button button-secondary" onClick={() => void handleRequestInstructorAccess()} disabled={courseAccessLoading}><UserPlus size={16} />Request instructor access</button></>}</section>}
          </>}
          {session.role === "instructor" && topbarSurface === "rounds" && createPortal(
            <section className="history-panel instructor-rounds-panel" aria-label="Managed rounds">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">COURSE ACTIVITY</p>
                  <h2>Managed rounds</h2>
                </div>
                <div className="managed-rounds-panel-actions">
                  <button type="button" className="icon-button panel-refresh-button" onClick={() => void handleLoadInstructorDashboard()} disabled={dashboardLoading} aria-label="Refresh managed rounds" title="Refresh managed rounds">
                    {dashboardLoading ? <LoaderCircle className="spin" size={15} /> : <RefreshCw size={15} />}
                  </button>
                  <button type="button" className="icon-button" onClick={() => setTopbarSurface(null)} aria-label="Close managed rounds" title="Close managed rounds"><XCircle size={17} /></button>
                </div>
              </div>
              {(
                <div id="managed-rounds-content">
                  {dashboardLoading ? <p role="status">Loading course activity…</p> : instructorDashboard?.rounds.length ? (
                    <div className="managed-round-list">
                      {instructorDashboard.rounds.map((round) => {
                        const draft = roundSettingsDrafts[round.round_id] ?? {
                          time_limit_enabled: round.timer_minutes > 0,
                          timer_minutes: round.timer_minutes || 30,
                          hints_per_student: round.hints_per_student ?? 5,
                          visibility: "private",
                        };
                        const isEditing = editingRoundId === round.round_id;
                        return (
                        <article className="managed-round" key={round.round_id}>
                          <div className="managed-round-heading">
                            <div>
                              <strong>{round.repo_url?.split("/").slice(-1)[0] || "Challenge round"}</strong>
                              <span>{round.target_file || "Target unavailable"}</span>
                            </div>
                            <span className={`history-status round-status-${round.status}`}>{round.status}</span>
                          </div>
                          <small>{round.participants.length} participants · {round.timer_minutes ? `${round.timer_minutes} min` : "No time limit"} · {round.hints_per_student ?? 5} hints/student</small>
                          <div className="managed-round-share">
                            <span>Share code</span>
                            <code>{round.round_id}</code>
                            <button
                              type="button"
                              className="icon-button"
                              aria-label={copiedManagedRoundId === round.round_id ? "Share code copied" : "Copy share code"}
                              title="Copy share code"
                              onClick={async () => {
                                try {
                                  await navigator.clipboard.writeText(round.round_id);
                                  setCopiedManagedRoundId(round.round_id);
                                } catch {
                                  setError("Clipboard access is unavailable. Select and copy the share code.");
                                }
                              }}
                            >
                              <Copy size={15} />
                            </button>
                            {round.status === "open" && <button
                              type="button"
                              className="icon-button"
                              aria-label={copiedChallengeLinkId === round.round_id ? "Challenge link copied" : "Copy challenge link"}
                              title="Copy direct challenge link"
                              onClick={() => void handleCopyChallengeLink(round.round_id)}
                            >
                              <Link2 size={15} />
                            </button>}
                          </div>
                          {round.participants.map((participant, index) => (
                            <div className="participant-row" key={`${participant.student_name}-${index}`}>
                              <span>{participant.student_name || "Student"}</span>
                              <span>{participant.status.replaceAll("_", " ")}</span>
                              <span>{participant.submission_count} submissions{participant.is_late != null ? ` · ${participant.is_late ? "Late" : "On time"}` : ""}</span>
                              {participant.comprehension_grade != null && <span>Comprehension {participant.comprehension_grade}/2</span>}
                              <strong>{participant.latest_score == null ? "—" : `${participant.latest_score}/100`}</strong>
                            </div>
                          ))}
                          {round.visibility === "private" && <RoundAttempts roundId={round.round_id} roundName={round.repo_url?.split("/").slice(-1)[0] || "Challenge round"} />}
                          <RoundExport roundId={round.round_id} />
                          <div className="managed-round-actions">
                            {round.can_manage !== false && round.status === "prepared" && <button className="button button-secondary" onClick={() => setEditingRoundId(isEditing ? null : round.round_id)} disabled={busy}>{isEditing ? "Cancel settings" : "Edit settings"}</button>}
                            {round.can_manage !== false && round.status === "prepared" && <button className="button button-secondary" onClick={() => void handleRoundTransition(round.round_id, "open")} disabled={busy}><Play size={15} />Open round</button>}
                            {round.can_manage !== false && round.status === "open" && <button className="button button-secondary" onClick={() => void handleRoundTransition(round.round_id, "close")} disabled={busy}><XCircle size={15} />Close round</button>}
                          </div>
                          {isEditing && <div className="round-settings-editor">
                            <div className="option-row"><div><strong>Timed challenge</strong><small>Turn off for an untimed round.</small></div><button type="button" className={`switch ${draft.time_limit_enabled ? "switch-on" : ""}`} role="switch" aria-label={`${round.round_id} timed challenge`} aria-checked={draft.time_limit_enabled} onClick={() => setRoundSettingsDrafts((current) => ({ ...current, [round.round_id]: { ...draft, time_limit_enabled: !draft.time_limit_enabled } }))}><span /></button></div>
                            {draft.time_limit_enabled && <label>Time limit in minutes<input type="number" min={1} max={120} step={5} value={draft.timer_minutes} onChange={(event) => setRoundSettingsDrafts((current) => ({ ...current, [round.round_id]: { ...draft, timer_minutes: Math.min(120, Math.max(1, Number(event.target.value))) } }))} /></label>}
                            <label>Hints per student<input type="number" min={0} max={5} step={1} value={draft.hints_per_student} onChange={(event) => setRoundSettingsDrafts((current) => ({ ...current, [round.round_id]: { ...draft, hints_per_student: Math.min(5, Math.max(0, Math.trunc(Number(event.target.value)))) } }))} /></label>
                            <button className="button button-primary" onClick={() => void handleSaveRoundSettings(round.round_id)} disabled={busy}><Check size={15} />Save settings</button>
                          </div>}
                        </article>
                      );})}
                    </div>
                  ) : <p>No rounds have been prepared yet.</p>}
                </div>
              )}
            </section>,
            document.body,
          )}
          {page === "setup" && <form className="setup-panel" onSubmit={handleStartChallenge}>
            <div className="round-join-row"><label>Join a shared class challenge<input value={roundCode} onChange={(event) => setRoundCode(event.target.value)} placeholder="Paste round code" /></label>{joinedRoundIds.has(roundCode.trim()) ? <button type="button" className="button button-secondary" disabled><Check size={16} />Already joined</button> : <button type="button" className="button button-secondary" onClick={() => void handleJoinRound()} disabled={busy || !roundCode.trim()}>{busy ? <LoaderCircle className="spin" size={16} /> : <LogIn size={16} />}Join round</button>}</div>
            <p className="muted-copy">For private rounds, the publisher and course admin may view your full chat.</p>
            {!hasModelAccess && <p className="muted-copy" role="status">Without a model key, you can join existing challenges, run tests, and submit. Challenge creation, AI chat/hints, and AI review are disabled.</p>}
            {session.role === "instructor" && hasModelAccess && <>
            <div className="round-divider">OR CREATE A NEW CHALLENGE</div>
            <label className="field-wide">Public GitHub repository<input value={repoUrl} onChange={(event) => setRepoUrl(event.target.value)} placeholder="https://github.com/owner/repository" required /><small>Use a public GitHub repository.</small></label>
            <div className="form-grid">
              <label>Call-chain depth<div className="range-line"><input type="range" min={1} max={6} value={nestingLevel} onChange={(event) => setNestingLevel(Number(event.target.value))} /><output>{nestingLevel}</output></div><small>1 = shallow · 6 = deeply nested</small></label>
              <label>Injected bugs<div className="range-line"><input type="range" min={1} max={3} value={numBugs} onChange={(event) => setNumBugs(Number(event.target.value))} /><output>{numBugs}</output></div><small>Independent faults to locate</small></label>
            </div>
            <div className="option-row"><div><strong>Refactoring camouflage</strong><small>Obfuscate names and inflate control flow</small></div><button type="button" className={`switch ${refactoring ? "switch-on" : ""}`} role="switch" aria-checked={refactoring} onClick={() => setRefactoring((value) => !value)}><span /></button></div>
            <button className="button button-primary start-button" disabled={busy}>{busy ? <LoaderCircle className="spin" size={17} /> : <Sparkles size={17} />}Start challenge<ChevronRight size={17} /></button>
            {busy && <div className="progress-copy" role="status"><div className="progress-label"><span>{status || "Preparing challenge"}</span><strong>{progress}%</strong></div><div className="progress-track" role="progressbar" aria-label="Challenge setup progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress}><span style={{ width: `${progress}%` }} /></div><small>Progress updates as each generation step starts.</small></div>}
            </>}
          </form>}
        </SetupContainer>
      )}

      {page === "challenge" && challenge && (
        <main className="challenge-layout">
          <section className="editor-column">
            <div className="challenge-heading"><div className="challenge-title-block"><button type="button" className="back-to-challenges" onClick={() => void handleBackToChallenges()} disabled={busy}><ArrowLeft size={15} />Back to challenges</button><div><p className="eyebrow">ACTIVE CHALLENGE</p><h1>{challenge.target_file}</h1></div></div><div className="heading-stats"><span><FlaskConical size={15} />{testResult ? `${testResult.passed}/${testResult.total}` : "Tests not run"}</span><span><Lightbulb size={15} />{hintsUsed}/{hintAllowance} hints</span>{timerRemaining !== null && <span className={timerRemaining === 0 ? "timer-expired" : "timer-chip"} aria-live="polite" aria-label={`${Math.floor(timerRemaining / 60)} minutes ${timerRemaining % 60} seconds remaining`}><Timer size={15} />{Math.floor(timerRemaining / 60).toString().padStart(2, "0")}:{(timerRemaining % 60).toString().padStart(2, "0")}</span>}</div></div>
            <div className="editor-frame">
              <div className="editor-toolbar"><div className="file-picker"><FileCode2 size={16} /><select value={selectedFile} onChange={(event) => void handleFileChange(event.target.value)} aria-label="Choose Python file">{challenge.files.map((file) => <option key={file} value={file}>{file}</option>)}</select><ChevronDown size={14} /></div><div className="editor-actions"><span className={`save-state ${dirty ? "save-dirty" : ""}`}>{dirty ? "Unsaved changes" : status || "Saved"}</span><div className="editor-history-actions"><button className="editor-history-button" onClick={() => editorRef.current?.trigger("toolbar", "undo", null)} disabled={busy || !editorReady} aria-label="Undo" title="Undo"><Undo2 size={15} /></button><button className="editor-history-button" onClick={() => editorRef.current?.trigger("toolbar", "redo", null)} disabled={busy || !editorReady} aria-label="Redo" title="Redo"><Redo2 size={15} /></button></div><button className="subtle-button" onClick={() => void handleSave()} disabled={busy || !dirty}>Save</button><button className="subtle-button" onClick={() => void handleReset()} disabled={busy || selectedFile !== challenge.target_file}><RotateCcw size={14} />Reset</button></div></div>
                <Editor onMount={(editor) => { editorRef.current = editor; setEditorReady(true); }} height="min(54vh, 590px)" language="python" theme="vs-dark" value={code} onChange={(value) => { setCode(value ?? ""); setDirty(true); }} options={{ minimap: { enabled: false }, fontSize: 14, lineNumbers: "on", scrollBeyondLastLine: false, wordWrap: "on", padding: { top: 16 } }} />
              <div className="editor-footer"><span><Code2 size={14} />Python</span><span>{code.split("\n").length} lines</span>{dirty && <span className="unsaved-indicator">Not saved</span>}</div>
            </div>
            <section className="self-assessment-panel"><div><p className="eyebrow">BEFORE SUBMITTING</p><h2>Self-assessment</h2></div><label>Confidence in your fix<div className="range-line"><input type="range" min={1} max={5} value={selfConfidence} onChange={(event) => setSelfConfidence(Number(event.target.value))} /><output>{selfConfidence}/5</output></div></label><label>Known limitations<textarea value={knownLimitations} onChange={(event) => setKnownLimitations(event.target.value)} maxLength={4000} rows={2} placeholder="Optional: note anything you could not verify." /></label></section>
            {timerRemaining === 0 && <p className="notice notice-warning" role="status">Time limit reached. You can still submit; the server determines whether your submission is late.</p>}
            <div className="editor-cta-row"><button className="button button-secondary" onClick={() => void handleRunAndViewPublicTests()} disabled={busy}><Play size={16} />Public tests</button><button className="button button-secondary" onClick={() => void handleShowDiff()} disabled={busy || selectedFile !== challenge.target_file} title={selectedFile !== challenge.target_file ? "Diff snapshot is available for the challenge target file" : "View changes"}><Code2 size={16} />View changes</button>{session.role === "instructor" && challenge.can_manage_round !== false && <button className="button button-secondary" onClick={() => void handleShowDiagnosis()} disabled={busy}><CircleHelp size={16} />What to fix and where</button>}{session.role === "instructor" && !challenge.challenge_round_id && challenge.can_manage_round !== false && <button className="button button-secondary" onClick={() => setPublishDialogOpen(true)} disabled={busy || Boolean(publishedRound)}><Share2 size={16} />Publish challenge</button>}<button className="button button-primary submit-button" onClick={() => void handleSubmit()} disabled={busy || selectedFile !== challenge.target_file} title={selectedFile !== challenge.target_file ? "Select the challenge target file before submitting" : "Submit fix"}><Upload size={16} />Submit fix</button></div>
            {publishDialogOpen && <div className="publish-dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setPublishDialogOpen(false); }}><section className="publish-dialog" role="dialog" aria-modal="true" aria-labelledby="publish-dialog-title"><div className="panel-heading"><div><p className="eyebrow">SHARED CHALLENGE</p><h2 id="publish-dialog-title">Publish challenge</h2></div><button className="icon-button" onClick={() => setPublishDialogOpen(false)} aria-label="Close publish dialog"><XCircle size={16} /></button></div><label className="publish-field">Comprehension question<textarea value={roundQuestion} onChange={(event) => setRoundQuestion(event.target.value)} maxLength={1000} rows={2} disabled={busy} required /></label><label className="publish-field">Private model answer<textarea value={roundModelAnswer} onChange={(event) => setRoundModelAnswer(event.target.value)} maxLength={2000} rows={2} disabled={busy} required /></label><label className="publish-field">Hints per student<input type="number" min={0} max={5} step={1} value={roundHintAllowance} onChange={(event) => setRoundHintAllowance(Math.min(5, Math.max(0, Math.trunc(Number(event.target.value)))))} disabled={busy} /></label><div className="option-row"><div><strong>Timed challenge</strong><small>Set a countdown for this published round.</small></div><button type="button" className={`switch ${roundTimeLimitEnabled ? "switch-on" : ""}`} role="switch" aria-label="Timed challenge" aria-checked={roundTimeLimitEnabled} onClick={() => setRoundTimeLimitEnabled((enabled) => !enabled)} disabled={busy}><span /></button></div>{roundTimeLimitEnabled && <label className="publish-field">Time limit in minutes<input type="number" min={1} max={120} step={5} value={roundTimerMinutes} onChange={(event) => setRoundTimerMinutes(Number(event.target.value))} onBlur={(event) => setRoundTimerMinutes(Math.min(120, Math.max(1, Number(event.target.value) || 30))) } disabled={busy} /></label>}<div className="publish-dialog-actions"><button className="button button-secondary" onClick={() => setPublishDialogOpen(false)} disabled={busy}>Cancel</button><button className="button button-primary" onClick={() => void handlePublishRound()} disabled={busy || !roundQuestion.trim() || !roundModelAnswer.trim()}>Publish challenge</button></div></section></div>}
            {session.role === "instructor" && publishedRound && (
              <section className="round-share-panel" aria-live="polite">
                <div>
                  <p className="eyebrow">SHARED ROUND · {publishedRound.status}</p>
                  <strong>{publishedRound.round_id}</strong>
                  <small>Challenge code · {publishedRound.timer_minutes > 0 ? `${publishedRound.timer_minutes} min time limit` : "No time limit"} · {publishedRound.hints_per_student ?? 5} hints/student · Artifact {publishedRound.artifact_hash.slice(0, 12)} · Tests {publishedRound.tests_hash.slice(0, 12)}</small>
                </div>
                {challenge.can_manage_round !== false && publishedRound.visibility === "private" && publishedRound.status === "prepared" && <button className="button button-secondary" onClick={() => void handleRoundTransition(publishedRound.round_id, "open")} disabled={busy}><Play size={15} />Open round</button>}
                {challenge.can_manage_round !== false && publishedRound.visibility === "private" && publishedRound.status === "open" && <button className="button button-secondary" onClick={() => void handleRoundTransition(publishedRound.round_id, "close")} disabled={busy}><XCircle size={15} />Close round</button>}
                {publishedRound.status === "open" && <button className="button button-secondary" onClick={() => void handleCopyChallengeLink(publishedRound.round_id)} aria-label={copiedChallengeLinkId === publishedRound.round_id ? "Challenge link copied" : "Copy challenge link"}><Link2 size={15} />{copiedChallengeLinkId === publishedRound.round_id ? "Link copied" : "Copy challenge link"}</button>}
                {publishedRound.visibility === "private" && publishedRound.status === "prepared" && <small className="round-link-hint">Open the round before sharing its direct link.</small>}
                <button className="icon-button" onClick={async () => { try { await navigator.clipboard.writeText(publishedRound.round_id); setRoundCopied(true); } catch { setError("Clipboard access is unavailable. Select and copy the round code."); } }} aria-label="Copy round code" title="Copy round code"><Copy size={16} /></button>
                {roundCopied && <span className="round-copied">Copied</span>}
              </section>
            )}
            {publicTestsView && (
              <section className="test-panel public-tests-panel" role="region" aria-label="Public tests source">
                <div className="test-terminal-bar">
                  <div className="test-terminal-title">
                    <span className="test-terminal-dots" aria-hidden="true"><i /><i /><i /></span>
                    <span>public-tests</span>
                  </div>
                  <button className="icon-button" onClick={() => { setPublicTestsView(null); setTestResult(null); }} aria-label="Close public tests"><XCircle size={16} /></button>
                </div>
                <div className="test-terminal-summary">
                  <div>
                    <p className="test-terminal-command"><span>$</span> pytest {selectedFile}</p>
                    <p className="test-terminal-caption">{publicTestsView.file_path} · {testResult ? `${testResult.passed} of ${testResult.total} passed` : `Showing ${publicTestsView.total} tests`}</p>
                  </div>
                  {testResult && (
                    <span className={`test-terminal-result ${testResult.all_passed ? "test-terminal-result-pass" : "test-terminal-result-fail"}`}>
                      {testResult.all_passed ? <CheckCircle2 size={16} /> : <XCircle size={16} />}
                      {testResult.all_passed ? "PASSED" : "FAILED"}
                    </span>
                  )}
                </div>
                <div className="test-terminal-list">
                  {((publicTestsView.tests && publicTestsView.tests.length
                    ? publicTestsView.tests
                    : (testResult?.per_test ?? []).map((item) => ({
                        num: item.num,
                        function_name: item.function_name ?? "target",
                        args: item.args ?? "Not provided",
                        expected: item.expected ?? "Not provided",
                      }))
                  )).map((test) => {
                    const result = (testResult?.per_test ?? []).find((item) => item.num === test.num);
                    const actual = result?.actual_raw ?? result?.actual;
                    const status = result?.status === "PASS" ? "PASS" : result?.status ? "FAIL" : "PENDING";
                    return (
                      <article className={`test-terminal-row test-terminal-row-${status.toLowerCase()}`} key={test.num}>
                        <div className="test-terminal-status">
                          {status === "PASS" ? <Check size={14} /> : status === "FAIL" ? <XCircle size={14} /> : <TerminalSquare size={14} />}
                          <strong>{status}</strong>
                        </div>
                        <div className="test-terminal-case">
                          <div className="test-terminal-case-head">
                            <span>Test {test.num}</span>
                            <button className="test-function-link" type="button" onClick={() => void handleJumpToTestFunction(test.function_name)} aria-label={`Jump to ${test.function_name}`} title={`Jump to ${test.function_name}`}>
                              {test.function_name} <span aria-hidden="true">↗</span>
                            </button>
                          </div>
                          <dl className="test-terminal-values">
                            <div><dt>INPUT</dt><dd><code>{test.args}</code></dd></div>
                            <div><dt>EXPECTED</dt><dd><code>{test.expected}</code></dd></div>
                            <div><dt>ACTUAL</dt><dd><code>{actual === undefined ? (result ? "Not returned" : "—") : formatTestActual(actual)}</code></dd></div>
                          </dl>
                        </div>
                      </article>
                    );
                  })}
                </div>
                <p className="test-terminal-footer">Showing {publicTestsView.total} public tests. Secret tests are not shown.</p>
              </section>
            )}
            {diagnosis && <section className="test-panel diagnosis-panel"><div className="panel-heading"><div><p className="eyebrow">LOCAL TEST DIAGNOSIS</p><h2>{diagnosis.file_path}</h2></div><button className="icon-button" onClick={() => setDiagnosis(null)} aria-label="Close diagnosis"><XCircle size={16} /></button></div><p><strong>Function:</strong> {diagnosis.functions.join(", ") || "Target logic"}</p><p>{diagnosis.bug_description}</p><pre className="expected-diff">{diagnosis.diff || "No focused diff is available."}</pre></section>}
            {diffOpen && diffResult && <section className="test-panel diff-panel"><div className="panel-heading"><div><p className="eyebrow">WORKSPACE DIFF</p><h2>{diffResult.has_changes ? "Your changes" : "No changes yet"}</h2></div><button className="icon-button" onClick={() => setDiffOpen(false)} aria-label="Close diff"><XCircle size={16} /></button></div><pre className="diff-content">{diffResult.diff || "The file is unchanged from the buggy version."}</pre></section>}
          </section>

          <aside className="side-column">
            <section className="brief-panel"><div className="panel-heading"><div><p className="eyebrow">CHALLENGE BRIEF</p><h2>Mission notes</h2></div><CircleHelp size={17} /></div><div className="brief-content">{(challenge.readme.trim() || challenge.challenge_summary || `# Fix ${challenge.target_file}\nFind and fix the hidden bug without changing unrelated code.`).split("\n").map((line, index) => line.startsWith("#") ? <h3 key={index}>{line.replace(/^#+\s*/, "")}</h3> : line.startsWith("-") ? <p className="brief-bullet" key={index}>{line.replace(/^-\s*/, "")}</p> : line ? <p key={index}>{line}</p> : null)}</div><details className="summary-details"><summary>Generation summary</summary><pre>{challenge.challenge_summary || "No summary available."}</pre></details></section>
          </aside>
        </main>
      )}

      {page === "challenge" && challenge && <>
        <button className={`chat-launcher ${chatOpen ? "chat-launcher-open" : ""}`} type="button" aria-label={chatOpen ? "Close AI chat" : "Open AI chat"} aria-expanded={chatOpen} onClick={() => setChatOpen((open) => !open)}>
          {chatOpen ? <XCircle size={19} /> : <MessageSquareText size={19} />}
          <span>{chatOpen ? "Close chat" : "AI chat"}</span>
          <strong>{hintsUsed}/{hintAllowance}</strong>
        </button>
        {chatOpen && <section className="hint-panel chat-floating-panel" role="dialog" aria-modal="false" aria-label="AI debugging chat">
          <div className="hint-heading"><div className="hint-icon"><Lightbulb size={17} /></div><div><p className="eyebrow">AI DEBUGGING PARTNER</p><h2>Hints & questions</h2>{challenge.confirmation_pending && <span className="hint-confirmation-status" role="status">Confirmation needed: reply yes or no</span>}</div><span className="hint-count">{hintsUsed}/{hintAllowance} hints</span></div>
          {hintsUsed >= hintAllowance && <div className="chat-usage-line"><span>Hint allowance exhausted. You can still chat.</span></div>}
          <p className="private-chat-notice">For private rounds, the publisher and course admin may view your full chat.</p>
          <div className="hint-messages" aria-live="polite">{messages.length === 0 ? <div className="empty-chat"><MessageSquareText size={23} /><p>Describe what you tried or ask a question about the code.</p><span>Hints count toward your final score.</span></div> : messages.map((item, index) => <div className={`chat-message ${item.role === "user" ? "chat-user" : "chat-assistant"}`} key={`${index}-${item.role}`}><span className="chat-role">{item.role === "user" ? identity.display_name : "CODE PARTNER"}{item.gave_hint && <em>HINT</em>}</span><p>{item.content}</p></div>)}</div>
          {hintResult && <div className="penalty-note">Cumulative hint penalty: <strong>−{hintResult.penalty} points</strong></div>}
          {!hasModelAccess && <p className="muted-copy" role="status">AI chat and hints are unavailable without a model API key.</p>}
          <form className="chat-form" onSubmit={handleSendHint}><textarea value={message} onChange={(event) => setMessage(event.target.value)} onKeyDown={handleHintKeyDown} placeholder="Ask about an unexpected result…" rows={2} disabled={busy || !hasModelAccess} /><button className="send-button" type="submit" disabled={busy || !hasModelAccess || !message.trim()} aria-label="Send question">{busy ? <LoaderCircle className="spin" size={17} /> : <Send size={17} />}</button></form>
        </section>}
      </>}

      {page === "results" && submission && (
        <main className="results-layout">
          <section className="results-hero">
            <div className="results-kicker"><CheckCircle2 size={16} />SUBMISSION REVIEW</div>
            <div className="results-score" style={{ color: scoreColor }}>{submission.score}<span>/100</span></div>
            <p className="results-outcome">{submission.all_passed ? "All tests passed" : submission.submission_outcome.replaceAll("_", " ")}</p>
            {submission.is_late != null && <p className="results-copy">{submission.is_late ? "Late submission" : "Submitted on time"}{submission.submitted_at ? ` · Received ${displayDate(submission.submitted_at)}` : ""}{submission.deadline ? ` · Deadline ${displayDate(submission.deadline)}` : " · No time limit"}</p>}
            <p className="results-copy">{submission.explanation}</p>
            <div className="score-breakdown">
              <div><span>Test score</span><strong>{submission.test_score}/100</strong></div>
              <div><span>LLM score</span><strong>{submission.llm_score == null ? "Not run" : `${submission.llm_score}/100`}</strong></div>
              <div><span>Hint penalty</span><strong>−{submission.hint_penalty}</strong></div>
              {(submission.scope_penalty ?? 0) > 0 && <div><span>Unrelated code changes{submission.unrelated_functions?.length ? ` · ${submission.unrelated_functions.join(", ")}` : ""}</span><strong>−{submission.scope_penalty}</strong></div>}
            </div>
                        {submission.llm_review_status === "not_requested" && hasModelAccess && <div className="score-review-action"><button className="button button-secondary" onClick={() => void handleRequestScoreReview()} disabled={busy}><Sparkles size={16} />Request LLM grade</button></div>}
                        {submission.llm_review_status === "not_requested" && !hasModelAccess && <p className="muted-copy" role="status">LLM grading is unavailable without a model API key. The displayed score uses deterministic tests only.</p>}
            {submission.llm_review_status === "processing" && <p className="muted-copy" role="status">LLM grading is processing.</p>}
            {submission.llm_review_status === "failed" && <p className="muted-copy" role="status">LLM grading failed. The deterministic score remains.</p>}
            {submission.llm_review_status === "not_applicable" && <p className="muted-copy">No injected bug function was changed, so the LLM grade is zero.</p>}
            {submission.llm_explanation && <p className="review-explanation">{submission.llm_explanation}</p>}
            {submission.storage_warning && <div className="notice notice-warning"><AlertCircle size={16} />{submission.storage_warning}</div>}
          </section>
          <ComprehensionPanel submissionId={submission.submission_id} />
          <FeedbackPanel submissionId={submission.submission_id} />
          <section className="results-detail">
            <div className="panel-heading"><div><p className="eyebrow">PUBLIC TEST REVIEW</p><h2>{submission.public_passed} of {submission.public_total} public tests passed</h2></div></div>
            {submission.tests.map((test) => <div className="test-row" key={test.num}><span className={test.status === "PASS" ? "test-pass" : "test-fail"}>{test.status === "PASS" ? <Check size={15} /> : <XCircle size={15} />}</span><span>Test {test.num}</span><code>{test.status}</code></div>)}
            <details className="output-details"><summary><TerminalSquare size={15} />Public test output</summary><pre>{submission.public_output}</pre></details>
            <div className="secret-summary"><ShieldCheck size={16} /><span>Secret tests</span><strong>{submission.secret_passed}/{submission.secret_total}</strong><small>Individual results are hidden</small></div>
          </section>
          <section className="results-detail">
            <div className="panel-heading"><h2>Hints used</h2><span>{submission.hint_history?.length ?? 0}</span></div>
            {submission.hint_history?.length ? submission.hint_history.map((hint, index) => (
              <article className="chat-message chat-assistant" key={index}>
                <h3>Hint {index + 1}</h3>
                {hint.hint_summary && <strong>{hint.hint_summary}</strong>}
                <p>{hint.response}</p>
              </article>
            )) : <p>{submission.hint_penalty > 0 ? "Hint details are unavailable for this submission." : "No hints were used."}</p>}
          </section>
          <details className="expected-fix-panel">
            <summary><Code2 size={16} />Expected changes</summary>
            <pre className="expected-diff">{submission.expected_diff || "No focused diff is available."}</pre>
          </details>
          <section className="reflection-panel"><div><p className="eyebrow">POST-SUBMISSION REFLECTION</p><h2>{reflectionSaved ? "Reflection saved" : "What did you learn?"}</h2></div>{reflectionSaved ? <p>Thanks. Your responses were attached to this submission.</p> : <form onSubmit={handleSaveReflection}><label>How well can you explain the bug?<div className="range-line"><input type="range" min={1} max={5} value={reflectionUnderstanding} onChange={(event) => setReflectionUnderstanding(Number(event.target.value))} /><output>{reflectionUnderstanding}/5</output></div></label><label>Could you fix a similar issue independently?<div className="range-line"><input type="range" min={1} max={5} value={reflectionIndependent} onChange={(event) => setReflectionIndependent(Number(event.target.value))} /><output>{reflectionIndependent}/5</output></div></label><label>What was the core bug?<textarea value={reflectionExplanation} onChange={(event) => setReflectionExplanation(event.target.value)} required maxLength={4000} rows={3} /></label><button className="button button-secondary" type="submit" disabled={busy || !reflectionExplanation.trim()}>{busy ? <LoaderCircle className="spin" size={16} /> : null}Save reflection</button></form>}</section>
          <button className="button button-primary new-challenge-button" onClick={() => { setPage("setup"); setChallenge(null); setSubmission(null); }}>Start another challenge<ChevronRight size={17} /></button>
        </main>
      )}

      <footer className="app-footer"><span>FIELDNOTES / CODE LAB</span><span>CHALLENGE {session.workspace_id ? session.workspace_id.slice(0, 8).toUpperCase() : "SETUP"}</span></footer>
      {busy && page !== "setup" && <div className="busy-indicator" role="status"><LoaderCircle className="spin" size={16} />Working…</div>}
    </div>
  );
}

export default App;
