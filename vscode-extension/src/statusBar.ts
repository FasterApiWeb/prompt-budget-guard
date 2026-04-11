import * as vscode from "vscode";

export function registerStatusBar(context: vscode.ExtensionContext): void {
  const item = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
  item.text = "$(pulse) PBG";
  item.tooltip = "Prompt Budget Guard";
  item.command = "promptBudgetGuard.showTokenHint";
  item.show();
  context.subscriptions.push(item);

  context.subscriptions.push(
    vscode.commands.registerCommand("promptBudgetGuard.showTokenHint", () => {
      const editor = vscode.window.activeTextEditor;
      if (!editor) {
        void vscode.window.showInformationMessage("No active editor.");
        return;
      }
      const chars = editor.document.getText().length;
      const approx = Math.max(1, Math.floor(chars / 4));
      void vscode.window.showInformationMessage(`Approximate tokens in file: ${approx}`);
    }),
  );
}
