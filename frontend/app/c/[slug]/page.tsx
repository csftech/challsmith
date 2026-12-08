"use client";

import { css } from "@codemirror/lang-css";
import { html } from "@codemirror/lang-html";
import { javascript } from "@codemirror/lang-javascript";
import { php } from "@codemirror/lang-php";
import { python } from "@codemirror/lang-python";
import { yaml } from "@codemirror/lang-yaml";
import { StreamLanguage } from "@codemirror/language";
import { dockerFile } from "@codemirror/legacy-modes/mode/dockerfile";
import { nginx } from "@codemirror/legacy-modes/mode/nginx";
import CodeMirror from "@uiw/react-codemirror";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  api,
  apiRaw,
  ApiError,
  fileUrl,
  jsonInit,
  type Detail,
  type Meta,
} from "@/lib/api";
import { FileTree } from "@/components/file-tree";
import { Shell } from "@/components/shell";
import { useErrorText } from "@/lib/errors";
import { isFlagPrefix } from "@/lib/flag";
import { joinMount, splitMount } from "@/lib/mount";
import { decode, encode, type Enc } from "@/lib/text";
import { baseName, buildTree, isUnder, moveTargets, parentDir, rootOf, targetsFor, topmost } from "@/lib/tree";

type SvcForm = { name: string; port: string; entry: boolean; useImage: boolean; shared: boolean; image: string; env: string; mountFrom: string; mountPath: string; mountRw: boolean };
type Form = { meta: Meta; tags: string; svcs: SvcForm[] };

function toForm(meta: Meta): Form {
  return {
    meta,
    tags: meta.tags.join(", "),
    svcs: meta.services.map((s) => ({
      name: s.name,
      port: s.port == null ? "" : String(s.port),
      entry: s.entry,
      useImage: s.image != null,
      shared: s.shared,
      image: s.image ?? "",
      mountFrom: splitMount(s.mount).from,
      mountPath: splitMount(s.mount).path,
      mountRw: splitMount(s.mount).rw,
      env: Object.entries(s.env).map(([k, v]) => `${k}=${v}`).join("\n"),
    })),
  };
}

function toMeta(f: Form): Meta {
  return {
    ...f.meta,
    flag_prefix: f.meta.flag_prefix.trim(),
    tags: f.tags.split(",").map((t) => t.trim()).filter(Boolean),
    services: f.svcs.map((s, i) => ({
      name: s.name,
      port: s.port.trim() === "" ? null : Number(s.port),
      entry: s.entry,
      image: s.useImage ? s.image.trim() : null,
      shared: !s.useImage && s.shared,
      mount: f.meta.scenario === "multi" ? joinMount(s.mountFrom, s.mountPath, s.mountRw, f.svcs.filter((x, j) => j !== i && x.name).map((x) => x.name)) : null,
      env: Object.fromEntries(
        s.env.split("\n").filter((l) => l.includes("=")).map((l) => {
          const i = l.indexOf("=");
          return [l.slice(0, i).trim(), l.slice(i + 1)];
        }),
      ),
    })),
  };
}

function langFor(path: string) {
  const base = path.split("/").pop()!.toLowerCase();
  if (base === "dockerfile" || base.startsWith("dockerfile.")) return [StreamLanguage.define(dockerFile)];
  if (base.endsWith(".conf") || base.startsWith("nginx")) return [StreamLanguage.define(nginx)];
  switch (base.split(".").pop()) {
    case "php": return [php()];
    case "py": return [python()];
    case "js": case "mjs": case "cjs": case "json": return [javascript()];
    case "jsx": return [javascript({ jsx: true })];
    case "ts": return [javascript({ typescript: true })];
    case "tsx": return [javascript({ typescript: true, jsx: true })];
    case "html": case "htm": return [html()];
    case "css": return [css()];
    case "yml": case "yaml": return [yaml()];
    default: return [];
  }
}

// CodeMirror is dark only in the midnight theme; the theme switcher changes this attribute
function useCmTheme(): "light" | "dark" {
  const [theme, setTheme] = useState<"light" | "dark">("light");
  useEffect(() => {
    const el = document.documentElement;
    const read = () => setTheme(el.dataset.theme === "midnight" ? "dark" : "light");
    read();
    const mo = new MutationObserver(read);
    mo.observe(el, { attributes: true, attributeFilter: ["data-theme"] });
    return () => mo.disconnect();
  }, []);
  return theme;
}

const isFilesDrag = (e: React.DragEvent) => Array.from(e.dataTransfer.types).includes("Files");

export default function Editor() {
  const t = useTranslations("editor");
  const common = useTranslations("common");
  const settingsText = useTranslations("settings");
  const errorText = useErrorText();
  const cmTheme = useCmTheme();
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const [form, setForm] = useState<Form | null>(null);
  const [files, setFiles] = useState<Detail["files"]>([]);
  const [metaMsg, setMetaMsg] = useState("");
  const [metaOk, setMetaOk] = useState(false); // metaMsg is a success note, not an error
  const [fileMsg, setFileMsg] = useState("");
  const [fileOk, setFileOk] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [picked, setPicked] = useState<string | null>(null); // selected row, file or folder
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [text, setText] = useState<string | null>(null); // null = binary / not loaded
  const [dirty, setDirty] = useState(false);
  const [saved, setSaved] = useState(""); // last loaded/saved meta, to detect unsaved form changes
  const [uploadSvc, setUploadSvc] = useState(""); // services/<name> or shared
  const [uploadSub, setUploadSub] = useState("");
  const want = useRef<string | null>(null); // path of the latest open() request
  const enc = useRef<Enc>({ bom: false, crlf: false });

  const load = useCallback(async () => {
    const d = await api<Detail>(`/challenges/${encodeURIComponent(slug)}`);
    setFiles(d.files);
    return d;
  }, [slug]);

  useEffect(() => {
    load().then((d) => { setForm(toForm(d.meta)); setSaved(JSON.stringify(toMeta(toForm(d.meta)))); }, (e) => setMetaMsg(errorText(e)));
  }, [load]);

  const unsaved = dirty || (form != null && JSON.stringify(toMeta(form)) !== saved);
  useEffect(() => {
    if (!unsaved) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    // capture phase: runs before Next's Link handler, so cancelling here stops the navigation
    const click = (e: MouseEvent) => {
      const a = (e.target as Element).closest("a[href]");
      if (!a || a.getAttribute("target") === "_blank") return;
      const publish = a.getAttribute("href")?.endsWith("/publish");
      if (publish ? (alert(t("unsavedPublish")), true) : !confirm(t("unsavedLeave"))) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", warn);
    document.addEventListener("click", click, true);
    return () => {
      window.removeEventListener("beforeunload", warn);
      document.removeEventListener("click", click, true);
    };
  }, [unsaved]);

  if (!form) {
    return (
      <Shell title={slug}>
        <div className={metaMsg ? "error" : "muted"}>{metaMsg || common("loading")}</div>
      </Shell>
    );
  }
  const { meta, svcs } = form;
  const setMeta = (p: Partial<Meta>) => setForm({ ...form, meta: { ...meta, ...p } });
  const setSvc = (i: number, p: Partial<SvcForm>) =>
    setForm({ ...form, svcs: svcs.map((s, j) => (j === i ? { ...s, ...p } : s)) });
  const folders = svcs.filter((s) => !s.useImage && s.name).map((s) => s.name);
  const roots = ["shared", ...folders.map((n) => `services/${n}`)];
  const editable = (p: string) => rootOf(p, roots) !== undefined; // a file at a root's own path is read-only too
  const tree = buildTree(files, roots, filter, t("otherFiles"));
  const flip = (set: Set<string>, path: string) => {
    const next = new Set(set);
    if (!next.delete(path)) next.add(path);
    return next;
  };
  const dirs = [...folders.map((n) => `services/${n}`), "shared"];

  async function saveMeta(prune = false) {
    setMetaMsg("");
    setMetaOk(false);
    const next = toMeta(form!).slug;
    // a rename leaves this page, so ask about unsaved file edits first; the prune retry already asked
    if (!prune && next !== slug && dirty && !confirm(t("discardFile"))) {
      setMetaMsg(t("saveCanceled"));
      return;
    }
    try {
      await api(`/challenges/${slug}${prune ? "?prune=true" : ""}`, jsonInit("PUT", toMeta(form!)));
      if (next !== slug) {
        router.replace(`/c/${next}`);
        return;
      }
      const d = await load();
      setForm(toForm(d.meta));
      setSaved(JSON.stringify(toMeta(toForm(d.meta))));
      setMetaMsg(t("saved"));
      setMetaOk(true);
    } catch (e) {
      const orphans = e instanceof ApiError && e.status === 409 ? (e.detail as { orphans?: string[] })?.orphans : null;
      if (orphans) {
        if (confirm(t("orphanConfirm", { list: orphans.join("\n") }))) {
          return saveMeta(true);
        }
        setMetaMsg(t("saveCanceled"));
      } else {
        setMetaMsg(errorText(e));
      }
    }
  }

  async function open(path: string, force = false) {
    if (!force && dirty && !confirm(t("discardFile"))) return;
    setFileMsg("");
    setFileOk(false);
    want.current = path;
    setSel(path);
    // read-only files get no toolbar target, like the other group: one at a root's own path would act on the root
    if (editable(path)) pick(path, true);
    else setPicked(null);
    setDirty(false);
    setText(null); // editor stays hidden until this file has loaded
    try {
      const buf = new Uint8Array(await (await apiRaw(fileUrl(slug, path))).arrayBuffer());
      if (want.current !== path) return; // a newer open() superseded this one
      const d = decode(buf);
      if (!d) {
        setFileMsg(t("notText"));
        return;
      }
      enc.current = d.enc;
      setText(d.text);
    } catch (e) {
      if (want.current === path) setFileMsg(errorText(e));
    }
  }

  async function saveFile() {
    if (sel == null || text == null) return;
    try {
      await apiRaw(fileUrl(slug, sel), {
        method: "PUT",
        headers: { "Content-Type": "application/octet-stream" },
        body: encode(text, enc.current) as BodyInit,
      });
      setDirty(false);
      setFileMsg(t("saved"));
      setFileOk(true);
      await load();
    } catch (e) {
      setFileMsg(errorText(e));
      setFileOk(false);
    }
  }

  async function addFile() {
    const path = prompt(t("newPath"));
    if (!path) return;
    if (files.some((f) => f.path === path)) return open(path); // never truncate an existing file
    try {
      await apiRaw(fileUrl(slug, path), { method: "PUT", body: "" });
      await load();
      await open(path);
    } catch (e) {
      setFileMsg(errorText(e));
      setFileOk(false);
    }
  }

  // selecting a row also points the upload target at it (a file: its folder)
  function pick(path: string, isFile = files.some((f) => f.path === path)) {
    setPicked(path);
    const dir = isFile ? parentDir(path) : path;
    const root = dirs.find((d) => isUnder(dir, d));
    if (!root) return;
    setUploadSvc(root);
    setUploadSub(dir.slice(root.length + 1));
  }

  // checked items win; otherwise the selected row. Nested picks collapse into their ancestor.
  const inRoots = (p: string) => roots.some((r) => isUnder(p, r)); // toolbar targets: roots and what lies under them
  const acting = topmost(checked.size ? [...checked] : picked ? [picked] : []).filter(inRoots);
  const hasRoot = acting.some((p) => roots.includes(p));
  const isDir = (p: string) => roots.includes(p) || (!files.some((f) => f.path === p) && files.some((f) => isUnder(f.path, p)));

  async function afterChange(map: (p: string) => string) {
    const d = await load();
    const alive = (p: string) => roots.includes(p) || d.files.some((f) => isUnder(f.path, p));
    setChecked(new Set());
    // picked as of before the operation; pick() also moves the upload target
    const n = picked && map(picked);
    if (n && alive(n)) pick(n, d.files.some((f) => f.path === n));
    else setPicked(null);
  }

  function remap(items: { src: string; dst: string }[]) {
    return (p: string) => {
      const m = items.find((i) => isUnder(p, i.src));
      return m ? m.dst + p.slice(m.src.length) : p;
    };
  }

  async function runMove(items: { src: string; dst: string }[], copy: boolean, overwrite = false, asked = false) {
    setFileMsg("");
    const to = remap(items);
    // exact paths the operation writes, so an edit to an untouched file is not discarded
    const written = new Set(files.flatMap((f) => items.filter((i) => isUnder(f.path, i.src)).map((i) => i.dst + f.path.slice(i.src.length))));
    const hit = (p: string) => (!copy && items.some((i) => isUnder(p, i.src))) || written.has(p);
    if (!asked && dirty && sel && hit(sel) && !confirm(t("discardFile"))) return;
    try {
      await api(`/challenges/${encodeURIComponent(slug)}/files-move`, jsonInit("POST", { items, mode: copy ? "copy" : "move", overwrite }));
    } catch (e) {
      const conflicts = e instanceof ApiError && e.code === "file_conflict" ? (e.detail as { conflicts?: string[] })?.conflicts : null;
      if (conflicts) {
        if (confirm(t("overwriteConfirm", { list: conflicts.join("\n") }))) return runMove(items, copy, true, true);
        return;
      }
      setFileMsg(errorText(e));
      setFileOk(false);
      return;
    }
    try {
      if (sel && hit(sel)) {
        const next = copy ? sel : to(sel);
        setDirty(false);
        await open(next, true);
      }
      await afterChange(copy ? (p) => p : to);
    } catch (e) {
      setFileMsg(errorText(e));
      setFileOk(false);
    }
  }

  function rename() {
    if (acting.length !== 1) return;
    const dst = prompt(t("renamePrompt"), acting[0])?.trim();
    if (dst && dst !== acting[0]) runMove([{ src: acting[0], dst }], false);
  }

  function moveTo(copy: boolean) {
    const answer = prompt(t(copy ? "copyToPrompt" : "moveToPrompt"), picked ? (isDir(picked) ? picked : parentDir(picked)) : "")?.trim();
    if (!answer) return;
    const dir = answer.replace(/\/+$/, "");
    // a single item may be copied to a full new path, unless the answer names a folder
    if (copy && acting.length === 1 && !answer.endsWith("/") && !isDir(dir)) return runMove([{ src: acting[0], dst: dir }], true);
    const items = copy ? targetsFor(acting, dir) : moveTargets(acting, dir);
    if (items.length) runMove(items, copy);
  }

  async function deleteItems() {
    if (!acting.length || !confirm(t("deleteItems", { list: acting.join("\n") }))) return;
    if (dirty && sel && acting.some((p) => isUnder(sel, p)) && !confirm(t("discardFile"))) return;
    try {
      await api(`/challenges/${encodeURIComponent(slug)}/files-delete`, jsonInit("POST", { paths: acting }));
      if (sel && acting.some((p) => isUnder(sel, p))) {
        want.current = null;
        setSel(null);
        setText(null);
        setDirty(false);
      }
      setFileMsg("");
      await afterChange((p) => p);
    } catch (e) {
      setFileMsg(errorText(e));
      setFileOk(false);
    }
  }

  async function download() {
    if (!acting.length) return;
    try {
      const single = acting.length === 1 ? acting[0] : null;
      const isFile = single != null && !isDir(single);
      const res = isFile
        ? await apiRaw(fileUrl(slug, single))
        : await apiRaw(`/challenges/${encodeURIComponent(slug)}/files-archive`, jsonInit("POST", { paths: acting }));
      const a = document.createElement("a");
      a.href = URL.createObjectURL(await res.blob());
      a.download = isFile ? baseName(single) : `${single ? baseName(single) : slug}.zip`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    } catch (e) {
      setFileMsg(errorText(e));
      setFileOk(false);
    }
  }

  // uploads one after another into dir, stops at the first failure
  async function uploadTo(files: File[], dir: string) {
    setFileMsg("");
    try {
      for (const file of files) {
        const body = new FormData();
        body.append("file", file);
        await apiRaw(`/challenges/${encodeURIComponent(slug)}/upload?dir=${encodeURIComponent(dir)}`, { method: "POST", body });
        setFileMsg(t("uploaded", { name: file.name }));
        setFileOk(true);
      }
    } catch (err) {
      setFileMsg(errorText(err));
      setFileOk(false);
    }
    try {
      await load();
    } catch (err) {
      setFileMsg(errorText(err));
      setFileOk(false);
    }
  }

  async function upload(e: React.ChangeEvent<HTMLInputElement>) {
    const input = e.target;
    const file = input.files?.[0];
    if (!file) return;
    const base = dirs.includes(uploadSvc) ? uploadSvc : dirs[0];
    const sub = uploadSub.trim().replace(/^\/+|\/+$/g, "");
    await uploadTo([file], `${base}${sub ? `/${sub}` : ""}`);
    input.value = "";
  }

  async function removeChallenge() {
    if (!confirm(t("deleteChallenge", { slug }))) return;
    try {
      await apiRaw(`/challenges/${slug}`, { method: "DELETE" });
      window.location.href = "/";
    } catch (e) {
      setMetaMsg(errorText(e));
      setMetaOk(false);
    }
  }

  return (
    <Shell title={`${meta.name} (${slug})`}>
      <div className="row">
        <Link className="btn primary" href={`/c/${slug}/publish`}>{t("publish")}</Link>
      </div>
      <div className="editor">
        <section className="panel form">
          <label htmlFor="slug">{t("slug")}</label>
          <input id="slug" value={meta.slug} onChange={(e) => setMeta({ slug: e.target.value })} />
          <label htmlFor="name">{t("name")}</label>
          <input id="name" value={meta.name} onChange={(e) => setMeta({ name: e.target.value })} />
          <label htmlFor="cat">{t("category")}</label>
          <input id="cat" value={meta.category} onChange={(e) => setMeta({ category: e.target.value })} />
          <label htmlFor="tags">{t("tags")}</label>
          <input id="tags" value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} />
          <label htmlFor="desc">{t("description")}</label>
          <textarea id="desc" rows={8} value={meta.description} onChange={(e) => setMeta({ description: e.target.value })} />
          <div className="row">
            <div>
              <label htmlFor="value">{t("value")}</label>
              <input id="value" type="number" min={1} value={meta.value} onChange={(e) => setMeta({ value: Number(e.target.value) })} />
            </div>
            <div>
              <label htmlFor="scenario">scenario</label>
              <select id="scenario" value={meta.scenario} onChange={(e) => setMeta({ scenario: e.target.value as Meta["scenario"] })}>
                <option value="single">single</option>
                <option value="multi">multi</option>
              </select>
            </div>
            <div>
              <label htmlFor="protocol">{t("protocol")}</label>
              <select id="protocol" value={meta.protocol} onChange={(e) => setMeta({ protocol: e.target.value as Meta["protocol"] })}>
                <option value="http">http</option>
                <option value="tcp">tcp</option>
              </select>
            </div>
          </div>
          <label>{t("template")}</label>
          <input value={meta.template ?? ""} readOnly />
          <div className="row">
            <div>
              <label htmlFor="flag">flag</label>
              <input id="flag" value={meta.flag} onChange={(e) => setMeta({ flag: e.target.value })} />
            </div>
            <div>
              <label htmlFor="fp">{t("flagPrefix")}</label>
              <input id="fp" value={meta.flag_prefix} onChange={(e) => setMeta({ flag_prefix: e.target.value })} size={8} />
              {!isFlagPrefix(meta.flag_prefix) && <p className="error">{settingsText("flagPrefixInvalid")}</p>}
            </div>
          </div>
          <label>{t("instance")}</label>
          <div className="row">
            <label className="inline">{t("timeout")}
              <input className="w90" type="number" min={1} value={meta.instance.timeout}
                onChange={(e) => setMeta({ instance: { ...meta.instance, timeout: Number(e.target.value) } })} />
            </label>
            <label className="inline">mana
              <input className="w60" type="number" min={0} value={meta.instance.mana}
                onChange={(e) => setMeta({ instance: { ...meta.instance, mana: Number(e.target.value) } })} />
            </label>
            <label className="inline">{t("memory")}
              <input className="w70" value={meta.instance.memory}
                onChange={(e) => setMeta({ instance: { ...meta.instance, memory: e.target.value } })} />
            </label>
            <label className="inline">CPU
              <input className="w60" value={meta.instance.cpus}
                onChange={(e) => setMeta({ instance: { ...meta.instance, cpus: e.target.value } })} />
            </label>
          </div>
          <p>
            <label className="inline">
              <input type="checkbox" checked={meta.visible} onChange={(e) => setMeta({ visible: e.target.checked })} />
              {t("visible")}
            </label>
          </p>

          <label>{t("services")}</label>
          {svcs.map((s, i) => {
            const hasMountSource = svcs.some((x, j) => j !== i && x.name && x.name === s.mountFrom);
            return (
              <div className="svc" key={i}>
                <div className="row">
                  <input placeholder={t("svcName")} value={s.name} size={12} onChange={(e) => setSvc(i, { name: e.target.value })} />
                  <input placeholder="port" type="number" className="w80" value={s.port} onChange={(e) => setSvc(i, { port: e.target.value })} />
                  <label className="inline">
                    <input type="radio" name="entry" checked={s.entry}
                      onChange={() => setForm({ ...form, svcs: svcs.map((x, j) => ({ ...x, entry: i === j })) })} />
                    {t("entry")}
                  </label>
                  <label className="inline">
                    <input type="checkbox" checked={s.useImage} onChange={(e) => setSvc(i, { useImage: e.target.checked, ...(e.target.checked ? { shared: false } : {}) })} />
                    {t("useImage")}
                  </label>
                  <label className="inline">
                    <input type="checkbox" checked={!s.useImage && s.shared} disabled={s.useImage}
                      onChange={(e) => setSvc(i, { shared: e.target.checked })} />
                    {t("useShared")}
                  </label>
                  {meta.scenario === "multi" && (
                    <label className="inline" title={t("mountHint")}>
                      {t("mount")}
                      <select value={hasMountSource ? s.mountFrom : ""}
                        onChange={(e) => setSvc(i, { mountFrom: e.target.value, mountPath: s.mountPath || "/app", mountRw: false })}>
                        <option value="">{t("mountNone")}</option>
                        {svcs.filter((x, j) => j !== i && x.name).map((x) => <option key={x.name} value={x.name}>{x.name}</option>)}
                      </select>
                      {hasMountSource && (
                        <input aria-label={t("mount")} value={s.mountPath} size={12} onChange={(e) => setSvc(i, { mountPath: e.target.value })} />
                      )}
                      {hasMountSource && (
                        <select aria-label={t("mountMode")} value={s.mountRw ? "rw" : "ro"} onChange={(e) => setSvc(i, { mountRw: e.target.value === "rw" })}>
                          <option value="ro">ro</option>
                          <option value="rw">rw</option>
                        </select>
                      )}
                    </label>
                  )}
                  <button className="danger" onClick={() => setForm({ ...form, svcs: svcs.filter((_, j) => j !== i) })}>{t("remove")}</button>
                </div>
                {s.useImage && (
                  <input placeholder={t("imagePlaceholder")} className="full" value={s.image}
                    onChange={(e) => setSvc(i, { image: e.target.value })} />
                )}
                <label>{t("env")}</label>
                <textarea rows={3} value={s.env} onChange={(e) => setSvc(i, { env: e.target.value })} />
              </div>
            );
          })}
          <button onClick={() => setForm({ ...form, svcs: [...svcs, { name: "", port: "", entry: false, useImage: false, shared: false, image: "", env: "", mountFrom: "", mountPath: "/app", mountRw: false }] })}>
            {t("addService")}
          </button>

          {metaMsg && <div className={metaOk ? "note-ok" : "error"}>{metaMsg}</div>}
          <p className="row">
            <button className="primary" onClick={() => saveMeta()}>{t("saveMeta")}</button>
            <button className="danger" onClick={removeChallenge}>{t("removeChallenge")}</button>
          </p>
        </section>

        <section className="panel"
          onDragOver={(e) => {
            // a row that accepts the drop has already called preventDefault; anywhere else keep the browser from opening the file
            if (isFilesDrag(e) && !e.defaultPrevented) { e.preventDefault(); e.dataTransfer.dropEffect = "none"; }
          }}
          onDrop={(e) => { if (isFilesDrag(e)) e.preventDefault(); }}>
          <div className="row">
            <button onClick={addFile}>{t("addFile")}</button>
          </div>
          <div className="row">
            <button disabled={acting.length !== 1 || hasRoot} onClick={rename}>{t("rename")}</button>
            <button disabled={!acting.length || hasRoot} onClick={() => moveTo(false)}>{t("moveTo")}</button>
            <button disabled={!acting.length || hasRoot} onClick={() => moveTo(true)}>{t("copyTo")}</button>
            <button disabled={!acting.length} onClick={download}>{t("download")}</button>
            <button className="danger" disabled={!acting.length} onClick={deleteItems}>{t("delete")}</button>
          </div>
          <input placeholder={t("filter")} aria-label={t("filter")} value={filter} onChange={(e) => setFilter(e.target.value)} />
          <FileTree nodes={tree} openPath={sel} selected={picked} checked={checked} collapsed={collapsed}
            onOpen={(p) => open(p)} onSelect={pick}
            onToggleCheck={(path) => setChecked((c) => flip(c, path))}
            onToggleCollapse={(path) => setCollapsed((c) => flip(c, path))}
            onDropItems={(items, dir) => { const m = moveTargets(items, dir); if (m.length) runMove(m, false); }}
            onDropFiles={uploadTo}
            onDropFolder={() => { setFileMsg(t("dropFolderHint")); setFileOk(false); }} />
          <div className="row">
            <span>{t("uploadTo")}</span>
            <select value={dirs.includes(uploadSvc) ? uploadSvc : dirs[0]} onChange={(e) => setUploadSvc(e.target.value)}>
              {folders.map((n) => <option key={n} value={`services/${n}`}>services/{n}</option>)}
              <option value="shared">{t("sharedOption")}</option>
            </select>
            <input placeholder={t("subfolder")} value={uploadSub} onChange={(e) => setUploadSub(e.target.value)} />
            <input type="file" onChange={upload} />
          </div>
          <p className="muted hint">{t("zipHint")}</p>
          {fileMsg && <div className={fileOk ? "note-ok" : "error"}>{fileMsg}</div>}
          {sel != null && text != null && (
            <>
              <div className="row filebar">
                <strong>{sel}</strong>
                <button className="primary" disabled={!dirty || !editable(sel)} onClick={saveFile}>{t("saveFile")}</button>
              </div>
              <CodeMirror key={sel} value={text} height="520px" theme={cmTheme} extensions={langFor(sel)}
                readOnly={!editable(sel)} onChange={(v) => { setText(v); setDirty(true); }} />
            </>
          )}
        </section>
      </div>
    </Shell>
  );
}
