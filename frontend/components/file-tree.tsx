"use client";

import { useTranslations } from "next-intl";

import { baseName } from "@/lib/tree";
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
};

export function FileTree(p: Props) {
  const t = useTranslations("editor");
  const render = (n: TreeNode, depth: number) => {
    const isFile = n.kind === "file";
    const open = !p.collapsed.has(n.path);
    const cls = n.path === p.openPath && isFile ? "sel" : n.path === p.selected ? "pick" : "";
    return (
      <div key={n.path}>
        <div className={`node ${cls}`} style={{ paddingLeft: 6 + 14 * depth }}>
          {isFile ? <span className="twisty" /> : (
            <button type="button" className="twisty" aria-expanded={open}
              aria-label={t("toggleFolder", { name: n.name })}
              onClick={() => p.onToggleCollapse(n.path)}>{open ? "▾" : "▸"}</button>
          )}
          {n.kind !== "group" && (
            <input type="checkbox" checked={p.checked.has(n.path)} aria-label={t("selectItem", { name: n.name })}
              onChange={() => p.onToggleCheck(n.path)} />
          )}
          <button type="button" className="label" title={n.path}
            onClick={() => {
              if (isFile) return p.onOpen(n.path);
              if (n.kind !== "group") p.onSelect(n.path);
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
  return <div className="tree">{p.nodes.map((n) => render(n, 0))}</div>;
}
