"use client";

import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { Shell } from "@/components/shell";
import { api, jsonInit } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { isFlagPrefix } from "@/lib/flag";
import { checkListen, previewHost, UNKNOWN_HOST } from "@/lib/network";
import { isWaitSeconds } from "@/lib/startup";

type Network = { listen: string; host_ip: string | null };
type Defaults = { flag_prefix: string };
type InstanceStart = { wait_seconds: number };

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
  const [flagPrefix, setFlagPrefix] = useState("");
  const [defaultsLoaded, setDefaultsLoaded] = useState(false);
  const [defaultsBusy, setDefaultsBusy] = useState(false);
  const [defaultsMsg, setDefaultsMsg] = useState("");
  const [defaultsMsgOk, setDefaultsMsgOk] = useState(false);
  const [waitSeconds, setWaitSeconds] = useState("");
  const [startLoaded, setStartLoaded] = useState(false);
  const [startBusy, setStartBusy] = useState(false);
  const [startMsg, setStartMsg] = useState("");
  const [startMsgOk, setStartMsgOk] = useState(false);

  useEffect(() => {
    api<Network>("/settings/network").then(
      (net) => {
        setListen(net.listen);
        setHostIp(net.host_ip);
        setLoaded(true);
      },
      (e) => setMsg(errorText(e)),
    );
    api<Defaults>("/settings/challenge-defaults").then(
      (defaults) => {
        setFlagPrefix(defaults.flag_prefix);
        setDefaultsLoaded(true);
      },
      (e) => setDefaultsMsg(errorText(e)),
    );
    api<InstanceStart>("/settings/instance-start").then(
      (start) => {
        setWaitSeconds(String(start.wait_seconds));
        setStartLoaded(true);
      },
      (e) => setStartMsg(errorText(e)),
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

  async function saveDefaults() {
    setDefaultsMsg("");
    setDefaultsMsgOk(false);
    setDefaultsBusy(true);
    try {
      const body = { flag_prefix: flagPrefix.trim() };
      const defaults = await api<Defaults>("/settings/challenge-defaults", jsonInit("PUT", body));
      setFlagPrefix(defaults.flag_prefix);
      setDefaultsMsg(t("defaultsSaved"));
      setDefaultsMsgOk(true);
    } catch (e) {
      setDefaultsMsg(errorText(e));
    } finally {
      setDefaultsBusy(false);
    }
  }

  async function saveStart() {
    setStartMsg("");
    setStartMsgOk(false);
    setStartBusy(true);
    try {
      const body = { wait_seconds: Number(waitSeconds.trim()) };
      const start = await api<InstanceStart>("/settings/instance-start", jsonInit("PUT", body));
      setWaitSeconds(String(start.wait_seconds));
      setStartMsg(t("startupSaved"));
      setStartMsgOk(true);
    } catch (e) {
      setStartMsg(errorText(e));
    } finally {
      setStartBusy(false);
    }
  }

  const host = previewHost(listen, hostIp);
  const flagPrefixValid = isFlagPrefix(flagPrefix);
  const waitSecondsValid = isWaitSeconds(waitSeconds);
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

        <section className="panel">
          <h2>{t("defaults")}</h2>
          {defaultsLoaded && (
            <>
              <label htmlFor="flag-prefix">{t("flagPrefix")}</label>
              <input id="flag-prefix" size={20} value={flagPrefix} onChange={(e) => setFlagPrefix(e.target.value)} />
              {!flagPrefixValid && <p className="error">{t("flagPrefixInvalid")}</p>}
              <p className="muted">{t("flagPrefixHint", { example: `${flagPrefix.trim()}{...}` })}</p>
              <div className="row">
                <button className="primary" onClick={saveDefaults} disabled={defaultsBusy || !flagPrefixValid}>
                  {t("save")}
                </button>
              </div>
            </>
          )}
          {defaultsMsg && <div className={defaultsMsgOk ? "note-ok" : "error"}>{defaultsMsg}</div>}
        </section>

        <section className="panel">
          <h2>{t("startup")}</h2>
          {startLoaded && (
            <>
              <label htmlFor="wait-seconds">{t("waitSeconds")}</label>
              <input
                id="wait-seconds"
                inputMode="numeric"
                size={6}
                value={waitSeconds}
                onChange={(e) => setWaitSeconds(e.target.value)}
              />
              {!waitSecondsValid && <p className="error">{t("waitSecondsInvalid")}</p>}
              <p className="muted">{t("waitSecondsHint")}</p>
              <div className="row">
                <button className="primary" onClick={saveStart} disabled={startBusy || !waitSecondsValid}>
                  {t("save")}
                </button>
              </div>
            </>
          )}
          {startMsg && <div className={startMsgOk ? "note-ok" : "error"}>{startMsg}</div>}
        </section>
      </div>
    </Shell>
  );
}
