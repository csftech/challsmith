"use client";

import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { Shell } from "@/components/shell";
import { api, jsonInit } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { checkListen, previewHost, UNKNOWN_HOST } from "@/lib/network";

type Network = { listen: string; host_ip: string | null };

export default function Settings() {
  const t = useTranslations("settings");
  const nav = useTranslations("nav");
  const errorText = useErrorText();
  const [listen, setListen] = useState("");
  const [hostIp, setHostIp] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [msgOk, setMsgOk] = useState(false);

  useEffect(() => {
    api<Network>("/settings/network").then(
      (net) => {
        setListen(net.listen);
        setHostIp(net.host_ip);
        setLoaded(true);
      },
      (e) => setMsg(errorText(e)),
    );
  }, []);

  async function save() {
    setMsg("");
    setMsgOk(false);
    setBusy(true);
    try {
      const net = await api<Network>("/settings/network", jsonInit("PUT", { listen }));
      setListen(net.listen);
      setHostIp(net.host_ip);
      setMsg(t("saved"));
      setMsgOk(true);
    } catch (e) {
      setMsg(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const host = previewHost(listen, hostIp);
  const listenProblem = checkListen(listen, hostIp);

  return (
    <Shell title={nav("settings")}>
      <div className="stack">
        <section className="panel">
          <h2>{t("network")}</h2>
          {loaded && (
            <>
              <label htmlFor="listen">{t("listen")}</label>
              <input id="listen" size={40} value={listen} onChange={(e) => setListen(e.target.value)} />
              {listenProblem === "invalid" && <p className="error">{t("invalid")}</p>}
              {listenProblem === "otherIp" && <p className="error">{t("ipWarning")}</p>}
              <p className="muted">{t("hintAll")}</p>
              <p className="muted">{t("hintLocal")}</p>
              <p className="muted">{t("hintIp")}</p>
              <p>{hostIp ? t("hostIp", { ip: hostIp }) : t("hostIpNone", { unknown: UNKNOWN_HOST })}</p>
              {host !== null && <p>{t("preview", { url: `http://${host}:<port>` })}</p>}
              <div className="row">
                <button className="primary" onClick={save} disabled={busy}>
                  {t("save")}
                </button>
              </div>
            </>
          )}
          {msg && <div className={msgOk ? "note-ok" : "error"}>{msg}</div>}
        </section>
      </div>
    </Shell>
  );
}
