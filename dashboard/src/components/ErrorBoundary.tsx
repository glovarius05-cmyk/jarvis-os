import { localizeUiLabel, UiLocale } from "../i18n/ui";
import { Component, type ContextType, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";

interface Props {
  children: ReactNode;
  fallbackTitle?: string;
}

interface State {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  public static contextType = UiLocale;
  declare context: ContextType<typeof UiLocale>;
  public state: State = {
    hasError: false,
    error: null,
  };

  public static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  public componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error("ErrorBoundary caught an unhandled error:", error, errorInfo);
  }

  private handleRetry = () => {
    this.setState({ hasError: false, error: null });
  };

  public render() {
    if (this.state.hasError) {
      const ui = localizeUiLabel(this.context);
      return (
        <div className="mx-auto my-8 max-w-xl rounded-2xl border border-rose-500/30 bg-rose-950/20 p-6 text-zinc-200 shadow-lg">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-400">
              <AlertTriangle className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-rose-300">
                {ui(this.props.fallbackTitle || "Произошла ошибка при отображении раздела")}
              </h3>
              <p className="text-xs text-zinc-400 mt-0.5">
                {ui("Интерфейс был изолирован во избежание сбоя всего приложения.")}
              </p>
            </div>
          </div>

          {this.state.error && (
            <div className="mt-4 rounded-lg border border-zinc-800 bg-zinc-950 p-3">
              <p className="font-mono text-xs text-rose-400 break-words">
                {this.state.error.message || String(this.state.error)}
              </p>
            </div>
          )}

          <div className="mt-4 flex items-center justify-end">
            <button
              type="button"
              onClick={this.handleRetry}
              className="inline-flex items-center gap-2 rounded-lg border border-zinc-700 bg-zinc-800 px-3.5 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-zinc-700 hover:text-white"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>{ui("Повторить")}</span>
            </button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
