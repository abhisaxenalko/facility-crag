import { Component, type ErrorInfo, type ReactNode } from 'react';
import { MessageBar, MessageBarBody, MessageBarTitle } from '@fluentui/react-components';

interface State {
  error?: Error;
}

export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = {};

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    // TODO(Phase 6): send to Application Insights with tenant and correlation IDs.
    console.error(error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <MessageBar intent="error" style={{ margin: 24 }}>
          <MessageBarBody>
            <MessageBarTitle>Something went wrong</MessageBarTitle>
            {this.state.error.message}
          </MessageBarBody>
        </MessageBar>
      );
    }
    return this.props.children;
  }
}
