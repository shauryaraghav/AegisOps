import React from "react";
import { FileCode2 } from "lucide-react";

interface DiffViewerProps {
  diffText: string;
}

interface DiffRow {
  leftNum: number | null;
  leftText: string;
  leftType: "context" | "removed" | "empty";
  rightNum: number | null;
  rightText: string;
  rightType: "context" | "added" | "empty";
}

interface DiffFileBlock {
  fileName: string;
  rows: DiffRow[];
}

function parseUnifiedDiff(diffText: string): DiffFileBlock[] {
  if (!diffText.trim()) {
    return [];
  }

  const lines = diffText.split("\n");
  const blocks: DiffFileBlock[] = [];
  let currentFile: DiffFileBlock | null = null;
  let oldLine = 0;
  let newLine = 0;

  let pendingRemoved: Array<{ num: number; text: string }> = [];
  let pendingAdded: Array<{ num: number; text: string }> = [];

  const flushPending = () => {
    if (currentFile === null) {
      pendingRemoved = [];
      pendingAdded = [];
      return;
    }
    const maxLen = Math.max(pendingRemoved.length, pendingAdded.length);
    for (let i = 0; i < maxLen; i += 1) {
      const rem = pendingRemoved[i];
      const add = pendingAdded[i];

      let leftNum: number | null = null;
      let leftText = "";
      let leftType: "removed" | "empty" = "empty";
      if (rem !== undefined) {
        leftNum = rem.num;
        leftText = rem.text;
        leftType = "removed";
      }

      let rightNum: number | null = null;
      let rightText = "";
      let rightType: "added" | "empty" = "empty";
      if (add !== undefined) {
        rightNum = add.num;
        rightText = add.text;
        rightType = "added";
      }

      currentFile.rows.push({
        leftNum,
        leftText,
        leftType,
        rightNum,
        rightText,
        rightType,
      });
    }
    pendingRemoved = [];
    pendingAdded = [];
  };

  for (const rawLine of lines) {
    if (rawLine.startsWith("diff --git ")) {
      flushPending();
      const parts = rawLine.split(" ");
      let fileName = "patch.py";
      if (parts.length >= 4) {
        fileName = parts[3].replace(/^b\//, "");
      }
      currentFile = { fileName, rows: [] };
      blocks.push(currentFile);
      continue;
    }

    if (
      rawLine.startsWith("index ") ||
      rawLine.startsWith("--- ") ||
      rawLine.startsWith("+++ ")
    ) {
      if (rawLine.startsWith("+++ b/") && currentFile !== null) {
        currentFile.fileName = rawLine.slice(6);
      }
      continue;
    }

    if (rawLine.startsWith("@@")) {
      flushPending();
      const hunkMatch = /@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(rawLine);
      if (hunkMatch !== null) {
        oldLine = Number(hunkMatch[1]);
        newLine = Number(hunkMatch[2]);
      }
      continue;
    }

    if (currentFile === null) {
      currentFile = { fileName: "patch", rows: [] };
      blocks.push(currentFile);
    }

    if (rawLine.startsWith("-")) {
      pendingRemoved.push({ num: oldLine, text: rawLine.slice(1) });
      oldLine += 1;
    } else if (rawLine.startsWith("+")) {
      pendingAdded.push({ num: newLine, text: rawLine.slice(1) });
      newLine += 1;
    } else {
      flushPending();
      let cleanText = rawLine;
      if (rawLine.startsWith(" ")) {
        cleanText = rawLine.slice(1);
      }
      currentFile.rows.push({
        leftNum: oldLine,
        leftText: cleanText,
        leftType: "context",
        rightNum: newLine,
        rightText: cleanText,
        rightType: "context",
      });
      oldLine += 1;
      newLine += 1;
    }
  }

  flushPending();
  return blocks;
}

const PYTHON_KEYWORDS = new Set([
  "def",
  "class",
  "if",
  "elif",
  "else",
  "return",
  "raise",
  "try",
  "except",
  "finally",
  "import",
  "from",
  "as",
  "in",
  "not",
  "and",
  "or",
  "for",
  "while",
  "with",
  "None",
  "True",
  "False",
]);

function renderHighlightedCode(codeLine: string): React.ReactNode {
  const trimmed = codeLine.trimStart();
  if (trimmed.startsWith("#")) {
    return <span className="italic text-slate-500">{codeLine}</span>;
  }

  const tokens = codeLine.split(/(\s+|[()[\]{}:.,=+-/*]|"[^"]*"|'[^']*')/);
  return tokens.map((token, idx) => {
    if (!token) {
      return null;
    }
    if (
      (token.startsWith('"') && token.endsWith('"')) ||
      (token.startsWith("'") && token.endsWith("'"))
    ) {
      return (
        <span key={idx} className="text-amber-300">
          {token}
        </span>
      );
    }
    if (PYTHON_KEYWORDS.has(token)) {
      return (
        <span key={idx} className="font-semibold text-violet-300">
          {token}
        </span>
      );
    }
    if (/^\d+(?:\.\d+)?$/.test(token)) {
      return (
        <span key={idx} className="text-cyan-300">
          {token}
        </span>
      );
    }
    return <span key={idx}>{token}</span>;
  });
}

function getLeftCellClass(cellType: DiffRow["leftType"]): string {
  if (cellType === "removed") {
    return "bg-rose-500/15 text-rose-100";
  }
  if (cellType === "empty") {
    return "bg-slate-950/60 text-slate-600";
  }
  return "text-slate-300";
}

function getRightCellClass(cellType: DiffRow["rightType"]): string {
  if (cellType === "added") {
    return "bg-emerald-500/15 text-emerald-100";
  }
  if (cellType === "empty") {
    return "bg-slate-950/60 text-slate-600";
  }
  return "text-slate-300";
}

export const DiffViewer: React.FC<DiffViewerProps> = ({ diffText }) => {
  const fileBlocks = parseUnifiedDiff(diffText);

  if (fileBlocks.length === 0) {
    return (
      <div className="flex h-48 items-center justify-center rounded-lg border border-dashed border-slate-800 bg-slate-950/50 text-xs text-slate-500">
        No git diff generated yet. Waiting for Patch Writer Agent...
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {fileBlocks.map((block) => (
        <div
          key={block.fileName}
          className="overflow-hidden rounded-lg border border-slate-800 bg-slate-950"
        >
          <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900/90 px-3 py-2">
            <div className="flex items-center gap-2 font-mono text-xs font-medium text-cyan-300">
              <FileCode2 className="h-3.5 w-3.5" />
              {block.fileName}
            </div>
            <div className="flex items-center gap-3 text-[11px] text-slate-400">
              <span className="text-rose-400">Before</span>
              <span className="text-emerald-400">After (Patched)</span>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full border-collapse font-mono text-[12px] leading-5">
              <tbody>
                {block.rows.map((row, rowIdx) => {
                  const leftClass = getLeftCellClass(row.leftType);
                  const rightClass = getRightCellClass(row.rightType);

                  let leftPrefix = " ";
                  if (row.leftType === "removed") {
                    leftPrefix = "-";
                  }

                  let rightPrefix = " ";
                  if (row.rightType === "added") {
                    rightPrefix = "+";
                  }

                  let leftNumDisplay = "";
                  if (row.leftNum !== null) {
                    leftNumDisplay = String(row.leftNum);
                  }

                  let rightNumDisplay = "";
                  if (row.rightNum !== null) {
                    rightNumDisplay = String(row.rightNum);
                  }

                  return (
                    <tr key={rowIdx} className="border-b border-slate-900/70">
                      <td className="w-10 select-none border-r border-slate-800/80 px-2 py-0.5 text-right text-[11px] text-slate-600">
                        {leftNumDisplay}
                      </td>
                      <td
                        className={`w-1/2 whitespace-pre border-r border-slate-800 px-2.5 py-0.5 ${leftClass}`}
                      >
                        <span className="mr-2 select-none opacity-60">{leftPrefix}</span>
                        {renderHighlightedCode(row.leftText)}
                      </td>
                      <td className="w-10 select-none border-r border-slate-800/80 px-2 py-0.5 text-right text-[11px] text-slate-600">
                        {rightNumDisplay}
                      </td>
                      <td className={`w-1/2 whitespace-pre px-2.5 py-0.5 ${rightClass}`}>
                        <span className="mr-2 select-none opacity-60">{rightPrefix}</span>
                        {renderHighlightedCode(row.rightText)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  );
};
