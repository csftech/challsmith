"use client";

import { useRef, useState } from "react";
import { useTranslations } from "next-intl";

import { baseName, isUnder, parentDir, topmost } from "@/lib/tree";
import type { TreeNode } from "@/lib/tree";

type Props = {
  nodes: TreeNode[];
  openPath: string | null;
  selected: string | null;
  checked: Set<string>;
  collapsed: Set<string>;
  onOpen: (path: string) => void;
  onSelect: (path: string) => void;
  onToggleCheck: (path: string) => void;
  onToggleCollapse: (path: string) => void;
  onDropItems: (items: string[], destDir: string) => void;
  onDropFiles: (files: File[], destDir: string) => void;
  onDropFolder: () => void;
};

const MIME = "application/x-challsmith-paths";

export function FileTree(p: Props) {
  const t = useTranslations("editor");
  const dragged = useRef<string[]>([]);
  const [over, setOver] = useState<string | null>(null);
  const destOf = (n: TreeNode) => (n.kind === "file" ? parentDir(n.path) : n.path);
  // internal drags carry MIME; desktop drags carry "Files". Not allowed into itself/below, nothing to do if already there.
  const canDrop = (e: React.DragEvent, n: TreeNode) => {
    if (n.kind === "group" || n.readonly) return false;
    const types = Array.from(e.dataTransfer.types);
    if (types.includes(MIME)) {
      const dest = destOf(n);
      return !dragged.current.some((i) => isUnder(dest, i)) && !dragged.current.every((i) => parentDir(i) === dest);
    }
    return types.includes("Files");
  };
  const render = (n: TreeNode, depth: number) => {
    const isFile = n.kind === "file";
    const open = !p.collapsed.has(n.path);
    const cls = n.path === p.openPath && isFile ? "sel" : n.path === p.selected ? "pick" : "";
    return (
      <div key={`${n.kind}:${n.path}`}>
        <div className={`node ${cls}${over === destOf(n) ? " drop" : ""}`} style={{ paddingLeft: 6 + 14 * depth }}
          draggable={!n.readonly && (n.kind === "folder" || isFile)}
          onDragStart={(e) => {
            const items = p.checked.has(n.path) ? topmost([...p.checked]) : [n.path];
            dragged.current = items;
            // Non-empty so the type survives in dataTransfer.types (empty data can be dropped); never put paths here.
            e.dataTransfer.setData(MIME, "1");
            e.dataTransfer.effectAllowed = "move";
          }}
          onDragEnd={() => { dragged.current = []; setOver(null); }}
          onDragOver={(e) => {
            if (!canDrop(e, n)) return setOver(null);
            e.preventDefault();
            setOver(destOf(n));
          }}
          onDrop={(e) => {
            setOver(null);
            if (!canDrop(e, n)) return;
            e.preventDefault();
            const dest = destOf(n);
            if (e.dataTransfer.types.includes(MIME)) {
              const items = dragged.current;
              dragged.current = [];
              return p.onDropItems(items, dest);
            }
            const entries = Array.from(e.dataTransfer.items ?? []);
            if (entries.some((i) => i.webkitGetAsEntry?.()?.isDirectory)) return p.onDropFolder();
            if (e.dataTransfer.files.length) p.onDropFiles(Array.from(e.dataTransfer.files), dest);
          }}>
          {isFile ? <span className="twisty" /> : (
            <button type="button" className="twisty" aria-expanded={open}
              aria-label={t("toggleFolder", { name: n.name })}
              onClick={() => p.onToggleCollapse(n.path)}>{open ? "▾" : "▸"}</button>
          )}
          {n.kind !== "group" && !n.readonly && (
            <input type="checkbox" checked={p.checked.has(n.path)} aria-label={t("selectItem", { name: n.name })}
              onChange={() => p.onToggleCheck(n.path)} />
          )}
          <button type="button" className="label" title={n.path}
            onClick={() => {
              if (isFile) return p.onOpen(n.path);
              if (n.kind !== "group" && !n.readonly) p.onSelect(n.path);
              p.onToggleCollapse(n.path);
            }}>
            {isFile ? baseName(n.path) : `${n.name}/`}
          </button>
          {isFile && <span className="muted size">{n.size} B</span>}
        </div>
        {!isFile && open && n.children.map((c) => render(c, depth + 1))}
      </div>
    );
  };
  return <div className="tree" onDragLeave={(e) => {
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(null);
  }}>{p.nodes.map((n) => render(n, 0))}</div>;
}
