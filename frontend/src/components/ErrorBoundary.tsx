import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error.message || "Unexpected UI error." };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Avoid logging sensitive state or tokens to console in production
  }

  render() {
    if (this.state.hasError) {
      return (
        <div role="alert" className="m-8 rounded-xl border border-rose-200 bg-rose-50 p-6">
          <h2 className="text-base font-semibold text-rose-900">
            Something went wrong rendering this view
          </h2>
          <p className="mt-1 text-sm text-rose-800">{this.state.message}</p>
          <button
            type="button"
            onClick={() => this.setState({ hasError: false, message: "" })}
            className="mt-4 rounded-lg bg-rose-900 px-3 py-1.5 text-xs font-medium text-white"
          >
            Try Again
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
