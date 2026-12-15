import { useUiLabels } from "../i18n/ui";
import { useCallback, useEffect, useState } from "react";
import {
  Bell,
  Check,
  Clock,
  Columns3,
  Copy,
  FileText,
  LayoutList,
  ListChecks,
  Loader2,
  Play,
  Plus,
  Repeat,
  Trash2,
  X,
} from "lucide-react";
import {
  api,
  type InboxItemInfo,
  type KanbanTaskInfo,
  type LoopInfo,
  type ReminderInfo,
} from "../api/client";
import { MarkdownText } from "./MarkdownText";

type WorkTab = "kanban" | "loops" | "reminders" | "inbox";

export function TasksView({ refreshTrigger = 0 }: { refreshTrigger?: number }) {
  const ui = useUiLabels();
  const [tab, setTab] = useState<WorkTab>("kanban");
  const [autoEnabled, setAutoEnabled] = useState(false);
  const [tasks, setTasks] = useState<KanbanTaskInfo[]>([]);
  const [loops, setLoops] = useState<LoopInfo[]>([]);
  const [reminders, setReminders] = useState<ReminderInfo[]>([]);
  const [inbox, setInbox] = useState<InboxItemInfo[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);

  const [taskTitle, setTaskTitle] = useState("");
  const [taskDesc, setTaskDesc] = useState("");
  const [answers, setAnswers] = useState<Record<string, string>>({});

  const [loopSlug, setLoopSlug] = useState("");
  const [loopName, setLoopName] = useState("");
  const [loopPrompt, setLoopPrompt] = useState("");
  const [loopInterval, setLoopInterval] = useState(60);

  const [remName, setRemName] = useState("");
  const [remCron, setRemCron] = useState("0 9 * * 1-5");
  const [remPrompt, setRemPrompt] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [kanbanLayout, setKanbanLayout] = useState<"board" | "list">("board");
  const [selectedTask, setSelectedTask] = useState<KanbanTaskInfo | null>(null);
  const [copiedTask, setCopiedTask] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const [tRes, lRes, rRes, iRes] = await Promise.all([
        api.listTasks(),
        api.listLoops(),
        api.listReminders(),
        api.listInbox(),
      ]);
      setAutoEnabled(tRes.auto_enabled);
      setTasks(tRes.tasks);
      setLoops(lRes.loops);
      setReminders(rRes.reminders);
      setInbox(iRes.items);
      setUnreadCount(iRes.unread_count);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load background work");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh, refreshTrigger]);

  const handleAddTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!taskTitle.trim()) return;
    await api.createTask({ title: taskTitle.trim(), description: taskDesc.trim(), mode: "auto" });
    setTaskTitle("");
    setTaskDesc("");
    await refresh();
  };

  const handleRunTask = async (id: string) => {
    setBusyId(id);
    try {
      await api.runTaskNow(id);
      await refresh();
    } finally {
      setBusyId(null);
    }
  };

  const handleAddLoop = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createLoop({
        slug: loopSlug.trim().toLowerCase(),
        name: loopName.trim(),
        prompt: loopPrompt.trim(),
        interval_min: loopInterval,
        enabled: false,
      });
      setLoopSlug("");
      setLoopName("");
      setLoopPrompt("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create loop");
    }
  };

  const handleAddReminder = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createReminder({
        name: remName.trim(),
        cron: remCron.trim(),
        prompt: remPrompt.trim(),
        allow_missing: true,
      });
      setRemName("");
      setRemPrompt("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create reminder");
    }
  };

  const handleRunReminder = async (id: string) => {
    setBusyId(id);
    setError(null);
    try {
      await api.runReminder(id);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to run reminder");
    } finally {
      setBusyId(null);
    }
  };

  const tabs: { id: WorkTab; label: string; count: number; icon: typeof ListChecks }[] = [
    { id: "kanban", label: "Kanban", count: tasks.length, icon: ListChecks },
    { id: "loops", label: "Loops", count: loops.length, icon: Repeat },
    { id: "reminders", label: "Reminders / Cron", count: reminders.length, icon: Clock },
    { id: "inbox", label: "Inbox", count: unreadCount, icon: Bell },
  ];

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-8">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-zinc-800 pb-4">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">{ui("Autonomous Work & Inbox")}</h2>
          <p className="text-sm text-zinc-400">
            {ui("Background Kanban queue, Multi-Loop runner, 5-field Cron reminders, and unified results Inbox.")}</p>
        </div>
        <button
          onClick={() => void api.toggleKanbanAuto(!autoEnabled).then(refresh)}
          className={`rounded-lg border px-3 py-1.5 text-xs font-medium ${
            autoEnabled
              ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-300"
              : "border-zinc-700 bg-zinc-900 text-zinc-300"
          }`}
        >
          {ui("Auto-Orchestration:")} {autoEnabled ? ui("ON") : ui("OFF")}
        </button>
      </header>

      <div className="flex flex-wrap gap-2">
        {tabs.map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              onClick={() => setTab(item.id)}
              className={`inline-flex items-center gap-2 rounded-lg border px-3.5 py-2 text-xs font-medium transition ${
                active
                  ? "border-amber-500/60 bg-amber-500/15 text-amber-300"
                  : "border-zinc-800 bg-zinc-900/50 text-zinc-400 hover:text-zinc-100"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{ui(item.label)}</span>
              <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                {item.count}
              </span>
            </button>
          );
        })}
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {tab === "kanban" && (
        <div className="space-y-5">
          <form onSubmit={handleAddTask} className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
            <div className="flex flex-wrap gap-2">
              <input
                value={taskTitle}
                onChange={(e) => setTaskTitle(e.target.value)}
                placeholder={ui("Assign a goal to Jarvis...")}
                required
                className="flex-1 min-w-[220px] rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-sm text-zinc-100"
              />
              <button
                type="submit"
                className="inline-flex items-center gap-1 rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-medium text-zinc-950 hover:bg-amber-400"
              >
                <Plus className="h-3.5 w-3.5" /> {ui("Add Task")}</button>
              <div className="flex items-center rounded-lg border border-zinc-800 bg-zinc-950 p-0.5">
                <button
                  type="button"
                  onClick={() => setKanbanLayout("board")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs transition ${
                    kanbanLayout === "board"
                      ? "bg-amber-500/20 text-amber-300 font-medium"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                  title={ui("Вид колонок Канбана")}
                >
                  <Columns3 className="h-3.5 w-3.5" />
                  <span>{ui("Колонки")}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setKanbanLayout("list")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs transition ${
                    kanbanLayout === "list"
                      ? "bg-amber-500/20 text-amber-300 font-medium"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                  title={ui("Вид списком")}
                >
                  <LayoutList className="h-3.5 w-3.5" />
                  <span>{ui("Список")}</span>
                </button>
              </div>
            </div>
            <input
              value={taskDesc}
              onChange={(e) => setTaskDesc(e.target.value)}
              placeholder={ui("Optional details / acceptance hints...")}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-300"
            />
          </form>

          {kanbanLayout === "board" ? (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
              {[
                {
                  key: "ready",
                  title: "В очереди",
                  dot: "bg-zinc-400",
                  items: tasks.filter((t) => t.status === "ready" || t.status === "triage"),
                },
                {
                  key: "running",
                  title: "В работе",
                  dot: "bg-amber-400 animate-pulse",
                  items: tasks.filter((t) => t.status === "running"),
                },
                {
                  key: "blocked",
                  title: "Ожидает / Проверка",
                  dot: "bg-rose-400",
                  items: tasks.filter((t) => t.status === "blocked" || t.status === "review"),
                },
                {
                  key: "done",
                  title: "Готово",
                  dot: "bg-emerald-400",
                  items: tasks.filter((t) => t.status === "done"),
                },
              ].map((col) => (
                <div
                  key={col.key}
                  className="flex min-h-[260px] flex-col rounded-2xl border border-zinc-800/80 bg-zinc-900/40 p-3"
                >
                  <div className="mb-3 flex items-center justify-between border-b border-zinc-800/80 pb-2">
                    <span className="flex items-center gap-2 text-xs font-semibold text-zinc-200">
                      <span className={`h-2 w-2 rounded-full ${col.dot}`} />
                      {ui(col.title)}
                    </span>
                    <span className="rounded-full bg-zinc-800 px-2 py-0.5 font-mono text-[10px] text-zinc-400">
                      {col.items.length}
                    </span>
                  </div>
                  <div className="flex-1 space-y-2.5 overflow-y-auto">
                    {col.items.length === 0 ? (
                      <div className="rounded-xl border border-dashed border-zinc-800/80 py-8 text-center text-[11px] text-zinc-600">
                        {ui("Пусто")}</div>
                    ) : (
                      col.items.map((task) => (
                        <div
                          key={task.id}
                          className="space-y-2 rounded-xl border border-zinc-800/90 bg-zinc-950/70 p-3 transition hover:border-zinc-700"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <h4 className="text-xs font-semibold leading-snug text-zinc-100">{task.title}</h4>
                            {task.status !== "done" && task.status !== "cancelled" && (
                              <button
                                onClick={() => void api.cancelTask(task.id).then(refresh)}
                                className="shrink-0 rounded p-0.5 text-zinc-500 hover:bg-zinc-800 hover:text-rose-400"
                                title={ui("Отменить задачу")}
                              >
                                <X className="h-3.5 w-3.5" />
                              </button>
                            )}
                          </div>
                          {task.route === "personal-manual" && task.description && (
                            <p className="whitespace-pre-wrap break-words text-[11px] text-zinc-300">{task.description}</p>
                          )}
                          <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px] text-zinc-500">
                            <span>{task.id}</span>
                            <span>·</span>
                            <span>{ui("попыток:")} {task.attempts}</span>
                          </div>
                          {task.block_reason && (
                            <p className="rounded-lg border border-amber-500/20 bg-amber-500/5 p-2 text-[11px] text-amber-300 line-clamp-3">
                              {task.block_reason}
                            </p>
                          )}
                          {task.status === "blocked" && (
                            <div className="space-y-1.5">
                              <input
                                value={answers[task.id] ?? ""}
                                onChange={(e) => setAnswers((p) => ({ ...p, [task.id]: e.target.value }))}
                                placeholder={ui("Ответьте для разблокировки...")}
                                className="w-full rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-100"
                              />
                              <div className="flex gap-1.5">
                                <button
                                  onClick={() =>
                                    void api.answerTask(task.id, answers[task.id] ?? "").then(() => {
                                      setAnswers((p) => ({ ...p, [task.id]: "" }));
                                      return refresh();
                                    })
                                  }
                                  className="flex-1 rounded bg-amber-500 px-2 py-1 text-[11px] font-medium text-zinc-950 hover:bg-amber-400"
                                >
                                  {ui("Answer")}</button>
                                <button
                                  onClick={() =>
                                    void api.answerTask(task.id, "Retry task execution").then(() => {
                                      setAnswers((p) => ({ ...p, [task.id]: "" }));
                                      return refresh();
                                    })
                                  }
                                  className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-[11px] text-amber-300 hover:bg-amber-500/20"
                                >
                                  {ui("Повторить")}</button>
                              </div>
                            </div>
                          )}
                          {task.result && (
                            <p className="line-clamp-3 rounded-lg bg-zinc-900/70 p-2 text-[11px] text-zinc-400">
                              {task.result}
                            </p>
                          )}
                          <div className="flex flex-wrap items-center gap-1.5 pt-1">
                            {task.status === "ready" && task.route !== "personal-manual" && (
                              <button
                                onClick={() => void handleRunTask(task.id)}
                                disabled={busyId === task.id}
                                className="inline-flex items-center gap-1 rounded-lg bg-amber-500 px-2.5 py-1 text-[11px] font-medium text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
                              >
                                {busyId === task.id ? (
                                  <Loader2 className="h-3 w-3 animate-spin" />
                                ) : (
                                  <Play className="h-3 w-3" />
                                )}
                                <span>{ui("Run")}</span>
                              </button>
                            )}
                            {task.status === "review" && (
                              <button
                                onClick={() => void api.acceptTask(task.id).then(refresh)}
                                className="inline-flex items-center gap-1 rounded-lg bg-emerald-500/20 px-2.5 py-1 text-[11px] text-emerald-300 hover:bg-emerald-500/30"
                              >
                                <Check className="h-3 w-3" /> {ui("Accept")}</button>
                            )}
                            {task.result && (
                              <button
                                type="button"
                                onClick={() => setSelectedTask(task)}
                                className="ml-auto inline-flex items-center gap-1 rounded-lg border border-zinc-700/80 bg-zinc-900 px-2.5 py-1 text-[11px] text-zinc-300 hover:border-amber-500/40 hover:text-amber-300 transition"
                              >
                                <FileText className="h-3 w-3" />
                                <span>{ui("Отчёт")}</span>
                              </button>
                            )}
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="space-y-2.5">
            {tasks.map((task) => (
              <div key={task.id} className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-zinc-100">{task.title}</h3>
                    <p className="font-mono text-[11px] text-zinc-500">
                      {task.id} · mode={task.mode} · attempts={task.attempts}
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="rounded-full bg-zinc-800 px-2.5 py-0.5 text-[11px] font-medium text-amber-300">
                      {task.status}
                    </span>
                    {task.status === "ready" && task.route !== "personal-manual" && (
                      <button
                        onClick={() => void handleRunTask(task.id)}
                        disabled={busyId === task.id}
                        className="inline-flex items-center gap-1 rounded bg-amber-500 px-2.5 py-1 text-xs font-medium text-zinc-950 hover:bg-amber-400"
                      >
                        <Play className="h-3 w-3" /> {ui("Run")}</button>
                    )}
                    {task.status === "review" && (
                      <button
                        onClick={() => void api.acceptTask(task.id).then(refresh)}
                        className="inline-flex items-center gap-1 rounded bg-emerald-500/20 px-2.5 py-1 text-xs text-emerald-300"
                      >
                        <Check className="h-3 w-3" /> {ui("Accept")}</button>
                    )}
                    {task.status !== "done" && task.status !== "cancelled" && (
                      <button
                        onClick={() => void api.cancelTask(task.id).then(refresh)}
                        className="rounded p-1 text-zinc-500 hover:bg-zinc-800 hover:text-rose-400"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>

                {task.route === "personal-manual" && task.description && (
                  <p className="whitespace-pre-wrap break-words text-xs text-zinc-300">{task.description}</p>
                )}
                {task.block_reason && (
                  <p className="text-xs text-amber-300">{ui("Note:")} {task.block_reason}</p>
                )}
                {task.status === "blocked" && (
                  <div className="flex gap-2">
                    <input
                      value={answers[task.id] ?? ""}
                      onChange={(e) => setAnswers((p) => ({ ...p, [task.id]: e.target.value }))}
                      placeholder={ui("Reply to unblock this task...")}
                      className="flex-1 rounded border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-100"
                    />
                    <button
                      onClick={() =>
                        void api.answerTask(task.id, answers[task.id] ?? "").then(() => {
                          setAnswers((p) => ({ ...p, [task.id]: "" }));
                          return refresh();
                        })
                      }
                      className="rounded bg-amber-500 px-3 py-1 text-xs font-medium text-zinc-950 hover:bg-amber-400"
                    >
                      {ui("Answer")}</button>
                    <button
                      onClick={() =>
                        void api.answerTask(task.id, "Retry task execution").then(() => {
                          setAnswers((p) => ({ ...p, [task.id]: "" }));
                          return refresh();
                        })
                      }
                      className="rounded border border-amber-500/50 bg-amber-500/10 px-3 py-1 text-xs font-medium text-amber-300 hover:bg-amber-500/20"
                      title={ui("Разблокировать и перезапустить задачу")}
                    >
                      {ui("Повторить")}</button>
                  </div>
                )}
                {task.result && (
                  <p className="whitespace-pre-wrap rounded-lg bg-zinc-950/70 p-2.5 text-xs text-zinc-300">
                    {task.result}
                  </p>
                )}
              </div>
            ))}
            </div>
          )}
        </div>
      )}

      {tab === "loops" && (
        <div className="space-y-5">
          <form onSubmit={handleAddLoop} className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
            <div className="grid gap-2 sm:grid-cols-3">
              <input
                value={loopSlug}
                onChange={(e) => setLoopSlug(e.target.value)}
                placeholder="slug (e.g. inbox-triage)"
                required
                className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 font-mono text-xs text-zinc-100"
              />
              <input
                value={loopName}
                onChange={(e) => setLoopName(e.target.value)}
                placeholder={ui("Loop name")}
                required
                className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
              />
              <input
                type="number"
                min={5}
                value={loopInterval}
                onChange={(e) => setLoopInterval(Number(e.target.value))}
                className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
              />
            </div>
            <textarea
              rows={2}
              value={loopPrompt}
              onChange={(e) => setLoopPrompt(e.target.value)}
              placeholder={ui("What one concrete unit of work should this loop perform?")}
              required
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
            />
            <button
              type="submit"
              className="rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-medium text-zinc-950 hover:bg-amber-400"
            >
              {ui("Create Loop (starts disabled)")}</button>
          </form>

          <div className="space-y-2.5">
            {loops.map((lp) => (
              <div key={lp.slug} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
                <div>
                  <h3 className="text-sm font-semibold text-zinc-100">{lp.name}</h3>
                  <p className="text-xs text-zinc-400">
                    {ui("Every")} {lp.interval_min}m · mode={lp.mode} · runs today: {lp.state.runs_today}
                  </p>
                  {lp.state.auto_paused_reason && (
                    <p className="mt-1 text-xs text-rose-300">{lp.state.auto_paused_reason}</p>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => void api.runLoopNow(lp.slug).then(refresh)}
                    className="inline-flex items-center gap-1 rounded border border-zinc-700 px-2.5 py-1 text-xs text-zinc-200 hover:border-amber-500"
                  >
                    <Play className="h-3 w-3" /> {ui("Run")}</button>
                  <button
                    onClick={() => void api.toggleLoop(lp.slug, !lp.enabled).then(refresh)}
                    className={`rounded px-2.5 py-1 text-xs font-medium ${
                      lp.enabled ? "bg-emerald-500/20 text-emerald-300" : "bg-zinc-800 text-zinc-400"
                    }`}
                  >
                    {lp.enabled ? ui("ON") : ui("OFF")}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "reminders" && (
        <div className="space-y-5">
          <form onSubmit={handleAddReminder} className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
            <div className="grid gap-2 sm:grid-cols-2">
              <input
                value={remName}
                onChange={(e) => setRemName(e.target.value)}
                placeholder={ui("Reminder name")}
                required
                className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
              />
              <input
                value={remCron}
                onChange={(e) => setRemCron(e.target.value)}
                placeholder="Cron (e.g. 0 9 * * 1-5)"
                required
                className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 font-mono text-xs text-zinc-100"
              />
            </div>
            <input
              value={remPrompt}
              onChange={(e) => setRemPrompt(e.target.value)}
              placeholder={ui("Instruction or reminder text...")}
              required
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
            />
            <button
              type="submit"
              className="rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-medium text-zinc-950 hover:bg-amber-400"
            >
              {ui("Add Reminder")}</button>
          </form>

          <div className="space-y-2">
            {reminders.map((r) => (
              <div key={r.id} className="flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-900/50 p-3.5">
                <div>
                  <p className="text-sm font-medium text-zinc-100">{r.name}</p>
                  <p className="font-mono text-xs text-zinc-400">
                    {r.cron} · {r.prompt}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleRunReminder(r.id)}
                    disabled={busyId === r.id}
                    title={ui("Запустить напоминание прямо сейчас (Тест)")}
                    className="inline-flex items-center gap-1 rounded border border-zinc-700 bg-zinc-800/80 px-2.5 py-1 text-xs text-zinc-200 hover:border-amber-500 hover:text-amber-300 disabled:opacity-50 transition"
                  >
                    <Play className="h-3 w-3" />
                    <span>{busyId === r.id ? ui("Запуск...") : ui("Тест")}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void api.deleteReminder(r.id).then(refresh)}
                    className="rounded p-1.5 text-zinc-500 hover:bg-zinc-800 hover:text-rose-400"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "inbox" && (
        <div className="space-y-3">
          {unreadCount > 0 && (
            <button
              onClick={() => void api.markInboxRead().then(refresh)}
              className="rounded-lg border border-zinc-700 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:border-amber-500"
            >
              {ui("Mark all read (")}{unreadCount})
            </button>
          )}
          {inbox.length === 0 ? (
            <p className="text-sm text-zinc-400">{ui("Inbox is empty.")}</p>
          ) : (
            inbox.map((item) => (
              <div
                key={item.id}
                className={`rounded-xl border p-4 ${
                  item.read ? "border-zinc-800 bg-zinc-900/40" : "border-amber-500/40 bg-amber-500/10"
                }`}
              >
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-zinc-100">{item.title}</span>
                  <span className="font-mono text-zinc-400">{item.source}</span>
                </div>
                <p className="mt-1.5 whitespace-pre-wrap text-xs text-zinc-300">{item.body}</p>
              </div>
            ))
          )}
        </div>
      )}

      {selectedTask && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 p-4 backdrop-blur-sm"
          onClick={() => setSelectedTask(null)}
        >
          <div
            className="flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-zinc-700/80 bg-zinc-900 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-3 border-b border-zinc-800 px-5 py-3.5">
              <div className="min-w-0">
                <h3 className="truncate text-sm font-semibold text-zinc-100">{selectedTask.title}</h3>
                <p className="mt-0.5 font-mono text-[11px] text-zinc-500">
                  {selectedTask.id} · status={selectedTask.status} · attempts={selectedTask.attempts}
                </p>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(selectedTask.result || "");
                      setCopiedTask(true);
                      window.setTimeout(() => setCopiedTask(false), 1800);
                    } catch {}
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 py-1 text-xs text-zinc-200 hover:bg-zinc-700"
                >
                  {copiedTask ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                  <span>{copiedTask ? ui("Скопировано") : ui("Копировать")}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setSelectedTask(null)}
                  className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
            <div className="flex-1 overflow-y-auto p-5">
              {selectedTask.description && (
                <div className="mb-4 rounded-xl border border-zinc-800 bg-zinc-950/60 p-3 text-xs text-zinc-400">
                  <span className="font-semibold text-zinc-300">{ui("Описание:")} </span>
                  {selectedTask.description}
                </div>
              )}
              <MarkdownText content={selectedTask.result || "(Пусто)"} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
