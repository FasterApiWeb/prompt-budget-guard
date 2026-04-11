import * as vscode from "vscode";

export function registerHoverProvider(context: vscode.ExtensionContext): void {
  const sel: vscode.DocumentSelector = { scheme: "file" };
  const provider: vscode.HoverProvider = {
    provideHover(document, position) {
      const line = document.lineAt(position.line).text;
      const approx = Math.max(1, Math.floor(line.length / 4));
      return new vscode.Hover(`Approximate tokens (this line): **${approx}**`);
    },
  };
  context.subscriptions.push(vscode.languages.registerHoverProvider(sel, provider));
}
