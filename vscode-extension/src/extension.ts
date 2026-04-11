import * as vscode from "vscode";
import { registerGutterDecorator } from "./gutterDecorator";
import { registerHoverProvider } from "./hoverProvider";
import { registerStatusBar } from "./statusBar";

export function activate(context: vscode.ExtensionContext): void {
  registerGutterDecorator(context);
  registerStatusBar(context);
  registerHoverProvider(context);
}

export function deactivate(): void {
  // subscriptions disposed via context
}
