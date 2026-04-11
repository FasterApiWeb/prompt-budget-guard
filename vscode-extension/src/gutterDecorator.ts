import * as vscode from "vscode";

const decorationType = vscode.window.createTextEditorDecorationType({
  after: {
    margin: "0 0 0 1em",
    contentText: "",
  },
});

export function registerGutterDecorator(context: vscode.ExtensionContext): void {
  const update = (editor: vscode.TextEditor | undefined): void => {
    if (!editor) {
      return;
    }
    const line = editor.selection.active.line;
    const range = new vscode.Range(line, 0, line, 0);
    const approx = Math.max(1, Math.floor(editor.document.lineAt(line).text.length / 4));
    editor.setDecorations(decorationType, [
      {
        range,
        renderOptions: {
          after: {
            contentText: `≈${approx} tok`,
          },
        },
      },
    ]);
  };

  context.subscriptions.push(
    vscode.window.onDidChangeActiveTextEditor((e) => update(e)),
    vscode.window.onDidChangeTextEditorSelection((e) => update(e.textEditor)),
  );
  update(vscode.window.activeTextEditor);
}
